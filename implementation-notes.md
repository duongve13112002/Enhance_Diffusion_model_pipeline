# Implementation Notes

## OpenAI same-intent check merged with one open limit (T46 slice B, 1248, R-261, R-267)

The second review passed the two spend repairs and found one more P2: the check hold expires by wall time. Merged off by default under decision 1248. Impact measured by the reviewer's probe: after a 600 s forward clock step one job paid a rewrite without its check; no cap was exceeded. PM decision pending user review: the T46 Luna profile may enable the check for its single sequential run. Rejected for now: a monotonic deadline, which does not survive a host restart. [Note](docs/note/R3-rewrite-same-intent.md)

## Demo audit, mask prompt and placement diagnostics (R-261, R-267)

Source grounding follows the answer's observation type. Editor wording uses pixel coverage because a partial mask can have a full-canvas bounding box. Pre-review FLUX budgets include the possible native-mask line. Placement reports a skipped attempt separately and retains root-cause priority. Evidence from the two recorded jobs is offline. [Editor contract](prompts/editor/edit-instruction.md), [placement diagnostics](docs/note/R3-addrel-host-binding.md)

## Demo generation reference checks (1253, 1254, R-261, R-267)

The mixed-roster identity template carries provenance per row because separate origin batches would change call coverage at the profile limit. Keyword evidence keeps the specific refusal code so the cap producer can distinguish a judge's `not_plain` from an independent query refusal. [Prompt contract](prompts/vlm/reference-identity.md)

## Reference generation on OpenAI Images (T64 G11, R-261, R-267)

Decisions 1217 and 1223 share the hosted editor fitter and the candidate batch ledger. An evaluation uses a distinct operation and ordered grants for exact originals; a production profile also needs live qualification for the operation. The profile migration keeps layout 2. A revocation observed after the debit commits blocks the send and retains the debit under the existing ledger rule. Provider/model behavior, latency and quality are unmeasured. [Operation, consent and migration](docs/note/T64-G11-reference-generation.md)

## OpenAI image candidates reserved as one batch (T64 G12, decisions 1210, 1214, R-261, R-267)

The candidates of one job are reserved together before the first send, then sent with at most `openai_image.candidate_concurrency` at once (1 in the committed example). Offline evidence only, 0 live calls. [Ledger states, limits, sources](docs/note/T64-openai-candidate-batch.md)

Choices of the implementer:

1. Unused places become `cancelled` rows, which the shared window store already leaves out of the used count. The ledger layout number is 2 and the layout is forward-only: older code refuses such a ledger with a typed error and loses no debit.
2. A retry with no free place takes the last unsent candidate of its own job. Refusing it would have delivered fewer pictures than the serial code.
3. The reservation reaches the debit through a context variable, like `last_check`, so the backend and the editor path are unchanged.
4. The evidence of each candidate now names its `slot`.

Accepted residuals:

1. A process that dies, or a release that finds the ledger busy, leaves unused places charged. At most the job's unsent candidates are lost, and nothing is overspent.
2. An older copy of the ledger restored together with its witness brings back the older count (same before this change), and an upgrade while another handle runs a job leaves that job's unsent places charged: stop every process and back up before upgrading.
3. After a failure, a sibling that waits for its retry time is refused only when that wait ends, at most `max_retry_after_seconds` later.
4. Live profiles need the new key and a manifest that approves the new profile digest.

## Bounded rate-limit retry on the Gemini VLM lane (T64 slice F, decisions 1210, 1214, R-261, R-267)

`gemini_vlm.transport.max_retries` sends a call again after an explicit HTTP 429 only, inside the one job deadline. Every example overlay states 0, which keeps the former behaviour. Offline evidence only, 0 live calls. [Rules](docs/note/R3-gemini-vlm-provider.md#retry-of-a-rate-limit-reply-t64-slice-f-decisions-1210-1214), [settings](configs/README.md#gemini-vlm-provider-keys-r3-vlmn-r3)

- All attempts are reserved before the first send. Rejected: reserving each retry when it is due (the OpenAI way), because another job could take the room in between.
- With retries on, a rejected attempt stays charged at its worst case, because no provider document on record states that a 429 is free.
- A retry proves its admission again at its own send: spend period, job grant, job list and limit table. Rejected: moving a hold into a new month that has credit, because it was never weighed against that credit.
- The mark and the send are not one moment, so the grant and the pinned job list are read again under the ledger lock as the last step before the transport, also for a first attempt when the ledger holds retries (decision 1245). Rejected: holding the lock during the send, because one network call would block every other job.
- A row belongs to the caller that created it. A replayed call id no longer returns the row's token, with or without retries, so a crashed call stays charged and cannot be resumed.
- A scheduled stage and a role's cap are both counted in attempts in the forecast and in the manifest rule.
- A clock behind the latest date in the ledger refuses the reservation or the mark. Rejected: dating the row with the latest known date, because it hides a broken clock.

Residuals:

- At two of three window places a call that needs two stays blocked until the window grows. Holds are never split.
- Two live profiles with different job lists on one window stop each other's waiting retries, and a first attempt that is between its reservation and its send.
- A grant replaced after the handoff check does not recall the send: it leaves and stays charged.
- A clock that once ran ahead blocks the ledger until real time passes the latest date in it.
- The first attempt of an unguarded call that ends between its mark and the send stays charged although nothing was sent, unless the handoff check refused it.
- Unverified live: whether Google sends `Retry-After` or `RetryInfo` on this API. Without either one no retry happens.
- A running call holds all its attempts, so with retries on fewer calls run at once under a tight window or `max_api_errors`.
- The preview of `sam_concept` compares calls with a limit that counts attempts, so it can promise one call too many; the reservation still refuses it before a send.
- Evidence bound to hash scopes that contain the provider, ledger, settings or `config.py` is stale.

**F4 repaired and reviewed (decisions 1248, 1250).** The fourth review found that cancellation or deadline expiry during the final grant check left an unguarded first attempt charged with zero sends, one place and USD 0.002120. The repair keeps the owned mark releasable through this wait; its review passed on 2027-01-02 (184 lock probes: charged places equal the attempts that entered the transport). Every committed profile still sets `max_retries: 0`; a higher value is a profile choice.

## Edit planning on OpenAI and Claude (T64 slice B, decision 1214, R-261, R-267)

The edit catalogue and reference judgement roles use explicit edit grants. The
judge checks wire and reply digests against the selected lane's ledger and stores a
separate replay binding. The reference resume fingerprint includes the judge and
reply admission modules. Prior fingerprints require a fresh reference decision.
[Profile settings and evidence](docs/note/T64-edit-planning-lanes.md)

Integration with slice E: the hosted judge reply is stored as `auto-reference-reply-v4`, because v3 is the cloud placement reply with its picture proof. Replies of v1, v2 and v3 load as before.

## Gemini verifier of generated candidates (T64 slice D, decision 1214, R-261, R-267)

Stage `generation_verifier` of the `gemini_vlm` window checks each generated candidate under its own complete policy block. It admits generation jobs only and never falls back to another lane. Offline evidence only, 0 live calls. [Job behaviour](docs/generation-pipeline.md), [settings](configs/README.md)

Accepted residual: stages granted together share the window's aggregate allowance, so a typed edit can spend through another granted stage such as `concept_select`. This is existing behaviour and is not changed.

## Non-text marks on OpenAI, Claude and Gemini (T64 slice C, decision 1214, R-261, R-267)

`mark_inventory` runs on the profile's granted cloud lane in `block_only` pending a qualification rule. Cloud requests and readings bind job and call. A changed displayed frame is refused because existing source boxes would be wrong on the resized image. Offline evidence only, 0 live calls. [Rules and grants](docs/note/R3-text-check.md)

- Claude grants the role through the arm's `granted_roles`, as for every other arm role, so there is no separate switch under `claude.escalation.roles`.
- `claude.role_inference.mark_inventory` may be absent while the arm does not grant the role. Older profiles keep their bytes and digests.
- SAM translation requires the OpenAI reply echo. SAM and model memory start their separate call allowance in the HTTP request hook after the guarded debit. The job deadline still bounds admission and acceptance.
- A Claude mark timeout without a response keeps the possibly sent call in the durable role and USD accounting. Release stays limited to a reservation owned by the invocation that can prove it stopped before sending.

Integration with slices B and D: each lane has one release rule. On OpenAI the roles in `OWNED_HANDOFF_ROLES` (slice B's two edit planning roles included) share one handoff timer and one release. On Claude and Gemini any role whose caller passes a dispatch guard is covered, which closes slice D's unsent `generation_verifier` debit. Both slices had added a provider method `booked_calls` with different results; the judge's row reader is now `booked_judge_calls`.

Decision 1239 resolves the OpenAI example's small byte budget. Offline tests cover a noisy 1024×1024 PNG sent byte-for-byte and a 1280×1280 PNG refused before send and debit. [OpenAI profile limits](configs/README.md#vlm-image-transfer-keys-r3-vlm-image-transfer-run-439)

Decision 1242 sets both opt-in OpenAI reference checks to 16,777,216 decoded pixels per original image, a local budget assumption. The existing vision fit still bounds wire geometry. [OpenAI profile limits](configs/README.md#vlm-image-transfer-keys-r3-vlm-image-transfer-run-439)

Residuals:

- PM decision pending user review: cloud mark `attest` is refused until the owner decides a qualification rule.
- The owner accepted the Gemini example's 1024 px limit.
- The timer start of the OpenAI roles shipped before T64 slices B and C is unchanged.

## Rotated photos in the cloud picture checks and audits (T64 slice E, decisions 1215, 1221, R-261, R-267)

Claude, Gemini and OpenAI checks accept a rotated photo and send it upright. Receipts, SOURCE counts and replies bind the original and the sent hash; each cloud audit call stores its own picture record beside the reply. Offline evidence only, 0 live calls. [Transfer rules](docs/note/R3-vlm-image-transfer-limits.md), [Claude forms](docs/note/N070-claude-provider-implementation.md)

Integration with slice A: the OpenAI SOURCE counter now records both hashes too. Its ledger has no picture digest, so an earlier OpenAI count is never reused and costs one more call within the caps. Reuse needs a new ledger column and layout version, which refuses existing ledger files; that is not decided.

Deployment effects: cloud jobs stopped under older code hold historical receipts and must be run again; older SOURCE counts are asked again within the caps.

Rotated CMYK JPEG (decision 1237): every lane sends it upright by one shared conversion to sRGB, `upright_cmyk_to_srgb_v1`. Choices of the implementer:

1. An embedded ICC profile decides the colours. Gemini and OpenAI used to ignore it for the pixels and attach it to the RGB PNG, which gave wrong colours. A profile that cannot be read or applied is a typed refusal before the key, the call and the ledger row.
2. The sent PNG names no colour profile. The sRGB profile that lcms writes holds its creation time, so the sent hash could not be reproduced.
3. A cloud audit checks every picture record against the original file and the picture measured in the outgoing request, never against the record itself, and repeats the conversion at the sent size. The conversion costs one decode and one PNG encode per rotated CMYK picture and call. Another Pillow or lcms build may give other bytes, so stored receipts are compared by their hashes and never converted again.
4. A CMYK JPEG without an Adobe marker does not say whether its ink values are inverted. It is read as Adobe writes it, like the same file without a rotation.
5. The ICC profile is joined from all APP2 parts before the scan by part number. Pillow joins only the parts before the frame header and accepts a repeated number. The name `ICC_PROFILE` alone marks a part: one with a damaged header (no NUL, wrong number or count) is refused, never read as a missing profile.

Open: a CMYK JPEG with an ICC profile and without a rotation that Gemini or OpenAI must scale down still gets the wrong colours of item 1. An RGB JPEG, or a CMYK one without a rotation, whose profile stands after the frame header is still re-encoded without it.

Accepted residuals of the final review:

1. P2-4: two jobs submitted with the same `output_dir` that get the same reply. The second pays one call, then ends in `raw-response-persistence-failed`; the first stays valid. Needs its own task.
2. B1: a probe file left by a crash or a failed removal refuses every later audit in that directory before its call. A unique probe name fixes B1 and B2.
3. B2: of two processes that probe one directory together, the second is refused before its call.
4. B3: a probe cleanup can remove the empty folder just before another process stores its reply; that process pays one call without a receipt.
5. B4: a foreign file planted at a later reply refuses the audit, but the earlier reply stays stored without a picture record. No receipt is issued.

## OpenAI lane for SOURCE count, image numbers and merged planning (T64 slice A, decision 1214, R-261, R-267)

Decision 1214 wants every VLM role on all lanes. `count_source`, `image_reader` and `merged_vlm` now run on OpenAI when a profile binds and grants them; no lane falls back to another. Offline evidence only, 0 live calls. [Settings and examples](docs/note/OAIPLAN-1227.md)

Deployment effect: generation records with stored references from older code are refused on resume once, because the reference fingerprint names more modules (105 with slice A, 112 with slice B).

Accepted residuals of the final review:

1. A pause after the last check before the send gives 1 send, 1 debit and no count. No check can close that gap.
2. A crash, or a release that itself fails, leaves an unsent call charged. This is the safe direction.
3. A Gemini COUNT row left `reserved` by a crash is not taken over by the same call id on resume: no send, no count.
4. A Claude call cut off while waiting settles `no_response`, which counts toward no call cap; the USD caps still weigh it (decision 236).
5. An older process refuses an OpenAI ledger that holds a `cancelled` row, so do not mix versions on one ledger.
6. The fingerprint guard is part rule, part list: it misses a new deciding helper called from a function outside its seven listed callers. A rule needs its own task.

## Editor media transport (1216, 1217, R-261, R-267)

Transport keeps source orientation separate from canvas resizing and derives hosted
reference transfers from the admitted originals. The disabled hosted OpenAI example
demonstrates upright transfer. [Profile behavior and evidence](docs/note/T64-editor-media.md)

## Queue hand-over (decision 1228, R-055, R-219)

Drain and close share the final dispatch commit fence. Upload permits follow body holders.
Generation keeps the fresh claim clock in process. [Ordering and recovery](docs/note/T59-queue-core.md)

## Process inventories by symbol name (T65, decision 1230 D2)

The language-table, literal-table, numeric-bound and byte-cap inventories identify a row by file, scope and symbol (plus the ids of a literal table). Frozen statement, owner and source digests are gone, so a moved symbol or an unrelated edit fails no gate. A changed value under the same symbol and ids is no longer re-reviewed; an added, renamed or re-keyed table still is. [Task record](tasks/R3_PROCESS_T65_T68_TASK.md)

## Short brief form (T66, decision 1230 D3)

`Kind: short` with a goal, a finish line, a scope and the footer is a complete brief for a small task with no runtime effect. The lint refuses any scope path outside a fixed list of non-runtime areas, so a runtime change always takes the full form. [Contract](tools/agent-workflow/README.md#brief-contract)

## Closed records archived, WP8 kept (T67, T68; decision 1230 D4, D7)

497 closed task records moved to `tasks/archive/closed-20261231/` and every live reference follows them; four live files stay in `tasks/`. The `wp8_*` modules stay, because committed profiles and a runtime importer depend on them. [Scan and exceptions](tasks/R3_PROCESS_T65_T68_TASK.md)

## Batch 2 CI repair (R-055, R-219, R-261)

The [VLM role inventory](docs/note/R3-vlm-role-backends.md#active-role-inventory) records the store-description lanes. The v4 freeze test pins the original PNG inputs and keeps the existing record digest across PNG compressors.

## Unchanged pixels (T58, decisions 1202–1204)

Use one shared CPU transform and retain raw verification with the final bytes. The existing
canonical decoder and route limits govern input admission. [Algorithm and evidence](docs/note/T58-keep-unchanged.md)

The per-request choice (1211, 1212; R-261, R-267) has one owner, `edit_delivery`. Agent
decisions: a masked whole-picture edit on a composite route has no composite, so Off is
refused there and any other choice restores outside the mask; a chain in which no route sent
an edit and one refused Off ends by that code; the store refuses an older raw picture that
says Off for a masked edit of a composite route.
[Semantics](docs/note/T58-keep-unchanged.md#per-request-choice)

## Generation mask delivery (T6, decision 1200)

The generation gate checks exterior pixels independently of correction's verdict. Supplied-image resume stays refused. [Mask research and threshold selection](docs/note/T6-generation-mask.md)

## T17 knowledge head scans (decision 1201, R-206 and R-258)

Complete readers page one WAL snapshot with independent row, byte and time budgets. Authorization keeps its existing digest encoding, and index artifact reads use a separate file budget. [Research and Windows cache repair](docs/note/T17-store-pages.md)

## Route A selection batches (R-206, R-258, R-267)

The batch wire uses request-local IDs for every keyword and candidate. Invalid batches refuse atomically, and a configured single retry uses the pinned pc_r5 prompt through the same role. [Configuration, receipt and qualification](docs/note/R3-route-a.md#batching-route-a-selection)
## Generation first replies and count scope (1149, 1155, 1187, R-256, R-261)

Commit 71034755 updated the standalone v15 generation inventory to V04 and the affected merged template to `merged_vlm_v31`. The v16 generation inventory retains V03. The [first-reply comparison](docs/note/R3-r18-observations.md#first-replies-after-the-negative-target-fix) separates successful participant binding from cue completeness. Preserve the inline two-row count qualification boundary. The approved laptop experiment must measure the separate candidate-only check and retain the ordinary rich verdict.

## Knowledge text script admission (T22c, decision 1197, R-206, R-258, R-261)

Use the UTS #39 Highly Restrictive script criterion with each entry point's existing text syntax. Separate augmented sets preserve the writing-system boundaries that a merged East Asian family would erase. [Rule and property provenance](docs/knowledge-platform.md#script-admission-for-knowledge-text)

## T22b S1 declared-name imports (R-206, R-258, R-261)

The v3 manifest uses the picture's project-relative source tree and path to identify prior import records. It guards unchanged active records and holds changed or missing records for review. Legacy attachments and pre-screen assume one concept per picture, so the v3 profile refuses them. [Settings and operator workflow](docs/note/T22b-store-settings.md#declared-name-folder-import)

## T55b.2 OpenAI generation count (R-256, R-261, R-267)

The generation verifier measures and consumes the same V06 observation. Qualification uses a distinct synthetic original digest for each labelled trial so repeated claims can have separate exact candidate grants. The report pins the reviewed manifest and variant, and ordinary COUNT authority requires a settled initial attempt from them. Source hashes change for affected historical reports. [Qualification and setup](docs/note/GENCOUNT-1226.md#openai-generation-route-t55b2-r-256-r-261-r-267)

## OpenAI generation identity (T55c, R-256, R-261, R-267)

Generation acceptance binds the stage roster to the candidate and the parent job's original prompt digest. OpenAI identity and second look require proof from the generation record before booking a provider call. The manifest grants identity separately from screening. [Profile and evidence](docs/note/R3-identity-judge-route.md#openai-t55c-decisions-1151-and-1174).

## Route-A occurrence repair (R-206, R-258, R-261)

`pc_r5` uses the entity excerpt as its occurrence anchor when the pool query includes modifiers. The new prompt pin distinguishes the clarified instructions from the previous wording. [Occurrence contract and evidence](docs/note/R3-route-a.md#judging-one-use-of-a-repeated-word)

## Laptop r18 observations (1162, 1183–1184, R-242, R-261, R-267)

The [r18 comparison](docs/note/R3-r18-observations.md) reuses the original ledger and media to avoid confounding a new generation with a new observer. A fresh generation is still a separate test for the [mixed X01 arm](tasks/archive/closed-20261231/T55F_LUNA_PREFLIGHT.md). The Luna result on X03 supports a provider-dependent decision. It does not justify bypassing ambiguity checks. No default route change.

## EDITSCHEMA-1 (R-261)

The Claude wire budget uses the largest optional-property group in the previously accepted edit shape. Splitting the requirements row restores the previous group size and keeps the anchor role available. The edit wire uses null for absent coverage in dependent rows, as accepted by the existing validator. [Provider research and offline evidence](docs/note/R3-planner-v16-binding.md#haiku-edit-compiler-refusal).

## OpenAI verification transport (1151, R-261, R-267)

The shared provider applies Responses image framing before request binding and budgets the framed input. Profile validation and provider composition require attempt correlation for OpenAI attesters. Reference verification uses the provider's existing cancellation and dispatch receipts. [Wire and correlation evidence](docs/note/OAIPLAN-1227.md)

## Generation count instruction V05 and diagnostic records (1116, 1120; task accept1226, 2026-12-26; R-261, R-267)

CPU tests only; live runs are `not_run`.

- **V05 (decision 1120):** `GEN_OBSERVATION_VERIFY_V05` changes the generation count call only, by the approved sentence; the edit and SOURCE count texts are unchanged. Text: [prompt contracts](prompts/README.md).
- **Limit, attestation:** the edit-flow count qualification cannot attest a generation count; the generation flow has its own qualification (next section, decisions 1128, 1129, 1131).
- **Limit, row content:** a count row carries only the noun label, not the requirement text; effect unmeasured.
- **Diagnostic records:** the three records and their limits are in [deployment](docs/deployment.md) (Diagnostic records).

## Generation counts (1116, 1120, 1128–1129, R-261)

GEN V05 counts named subjects by default, with whole-scene intent unavailable on a blind noun alone. [Scoped qualification](docs/note/GENCOUNT-1226.md) binds an explicit planner decision to GEN V06. Live qualification awaits lead-labelled candidates and a new serving pin.

## Reference names and split repairs (1101–1103, R-261, R-267)

The [binding note](docs/note/R3-named-reference-1226.md) covers ledger-bound edit names, tag inheritance on edit splits and the sent-reference rewrite policy. Committed profiles select `enhance`. The six-job comparison needs fresh FLUX qualification.

## Safety re-ask, planner repair text, rewrite-check order (1083, 1078; R-206, R-242, R-261)

CPU tests with doubles only; live runs are `not_run`. Contracts: [planner](contracts/REQUIREMENT_PLANNER.md), [end states](docs/editors.md#unusable-planner-reply-1066), [check order](docs/generation-pipeline.md), [keys](configs/README.md).

- **1083:** a safety-blocked planner call is asked again up to `max_fresh_attempts_after_safety_block` times; without a usable plan the job ends `planner_safety_blocked` on both paths, for every planner provider and also at `0`.
- **Wider than the design:** an unusable reply, a rate limit or a spent budget after a block also ends `planner_safety_blocked`, because `planner_incomplete` opens the plan-less edit.
- **Values:** `1` only in the C11 generation overlay; `0` in the C11 edit overlay (named edit refuses a count) and in the measurement overlays (their harnesses refuse one).
- **Repair text:** the `binding_ambiguous` line states the code's real rule; no word list and no per-case rule.
- **Order key:** `rewrite_check_order: reader_first` everywhere, with record bytes as before; `same_intent_first` is unmeasured live.
- **Identity:** both keys leave the profile digest unchanged at `0` and `reader_first`. The two C11 overlay byte pins in `config.py` changed.
- **Effects:** ignored `*.local.yaml` profiles without the keys are refused at load; edited modules are in the FLUX HTTP evidence hash scope, so earlier GPU qualification is stale.

## Catalogue wait, fresh planner call, contained entity quotes (1076, 1077, 1078; R-206, R-242, R-261)

CPU tests with doubles only; live runs are `not_run`. Commits `3f2d41de`, `9b7bb041`, `52011572`; evidence `.tmp/mergerev/REVIEW.md`. Contracts: [catalogue state](docs/knowledge-platform.md#concept-pool-route-concept-pool-v1-and-auto-bundle-request-v5-route-a-experimental), [wait and planning limits](configs/README.md), [fresh-call end states](docs/editors.md#unusable-planner-reply-1066), [candidate quotes](contracts/REQUIREMENT_PLANNER.md), [keyword judge](docs/generation-pipeline.md#route-a-concept-selection-experimental-decisions-439-442). No word-edge rule (1078).

- **Open, needs the user:** an edit whose untrusted ledger kept rows still judges and retrieves (does 1077 cover it?).
- **Limit:** a fresh call cut off by the planner's overall deadline records no attempt, so the old stop stays.
- **Limit:** a safety-blocked second merged call ends `completed_unverified` with `edit_instruction_binding_mismatch`.
- **Limit (P3):** when both replies are emptied, the ledger is the first and the candidate quotes come from the fresh reply.
- **Observed:** concept selection gets the job's `allow_cloud` without the profile's cloud authorization.

## Restorer start-up priming and caller limits (KNOWPRIME, 1071; R-206, R-261)

CPU tests with doubles only; live runs are `not_run`. Commit `9b067915`; evidence `.tmp/worktrees/knowprime/.tmp/knowprime/RESULT.md` and `knowprimerev2/REVIEW.md`. Contract: [configs](configs/README.md).

- **Decided:** required key `knowledge.concept_pool.restorer_priming_timeout_seconds` (`null` = off, the committed value); a same-profile caller limit not above `pool_seconds` fails to load; committed route-A callers are 105 s against the host's 100 s.
- **Limit (P3, F3):** closing the backend of an abandoned load has no time limit; while it hangs the GPU lease stays held (fails closed).
- **Limit (P3, F4):** a failed close of that backend is not repeated; the lease stays held until the allocator proof reads zero.
- **Limit (P3, R1):** if the pool's own close fails while a caller holds the restorer, that release can raise a raw lifecycle error; the request still ends `restorer_failed`.
- **Unmeasured:** live VRAM after priming, and whether a primed first request fits 100 s.
- **Risk:** route-A overlays' `stage_seconds` 600 now holds 4 pool requests and 3 calls with no slack; a null call cap needs 660.

## Planner quote rule and untrusted model reading (T5C; R-090, R-206, R-261)

CPU tests with doubles only; live runs are `not_run`. Commit `0c839e4b`; evidence `.tmp/worktrees/t5c/.tmp/t5c/RESULT.md` and `t5crev/REVIEW.md`. Contract: [configs](configs/README.md).

- **Decided:** a repair with a quote not found states the copy-verbatim rule; the untrusted, non-merged route retrieves from the planner's own ENTITY quotes. No reply retrieves nothing.
- **Limit:** the hint acts only when the profile allows a repair attempt (measured in review on doubles).
- **Limit:** the untrusted reading covers ENTITY rows only, so an identity such as a named landmark is not requested.
- **Risk:** one quote not in the prompt withholds every row of that reply's ledger; whether the model obeys the hint is unmeasured.

## Enhancement on an untrusted ledger (1071; R-090, R-206, R-261)

CPU tests with doubles only; live runs are `not_run`. Commit `3e6cd297`; evidence `.tmp/worktrees/rewritechk/.tmp/rewritechk/RESULT.md` and `rewritechkrev/REVIEW.md`. Contract: [generation pipeline](docs/generation-pipeline.md#enhancement-deadline-and-scheduling-decision-250b-ruling-decision-254).

- **Decided:** required key `generation_pipeline.enhancement.untrusted_ledger`, `skip` in committed profiles; `same_intent_check` sends a rewrite only on the `same` verdict, and the job stays capped.
- **Risk:** the judge is the only check on such a rewrite and its accuracy is unmeasured (CPU doubles only).

## Source image only where a planning call has one (1069; R-090, R-206, R-261)

CPU tests with doubles only; live runs are `not_run`. Commit `c2c92c65`; evidence `.tmp/worktrees/planimg/.tmp/planimg/RESULT.md` and `planimgrev2/REVIEW.md`. Contract: [generation pipeline](docs/generation-pipeline.md#editing-a-supplied-canvas-with-samples-1038).

- **Decided:** `requirement_planner.include_source_image` applies only to a call that carries an image, so one deployment plans text-to-image and edits; an edit without its image is still refused.
- **Risk:** the touched modules are in FLUX and other qualification hash scopes, so earlier evidence is stale until requalified.

## Sample-miss counters stay out of older reports (R-260)

- The eight `missed_*_samples` report fields are dumped only when set (`exclude_if`), so a record written before they existed keeps its keys and digest; a counter of 0 is kept. CPU tests only.
- Limit: a report that embeds the `qualification` block without `max_consecutive_missed_samples` no longer validates (required setting); it needs re-qualification (reasoned from code, not tested).

## Direct editor text for plan-less edits and the mask picture line (1064; R-090, R-206, R-260)

CPU tests with doubles only; live runs are `not_run`. Contract: [editors](docs/editors.md#editor-text-1064).

- **Decided:** with `form: direct` and a route with a direct form, a plan-less edit also sends the user's sentence first; otherwise it sends what it sent before.
- **Mask picture:** the line is compiled and tested, but no route sends a mask picture yet. The project mask is white = change; the example in decision 1053 says "black region", to settle before the mask-in-contract task.
- **Accepted limit (1064):** pose and layout keep lines are not printed in the direct form; they stay obligations of the request.

## Live harness: failure cause and missed resource samples (HARNESS-1; R-206, R-260)

CPU tests with doubles only; live GPU runs are `not_run`. Contracts: [key](configs/README.md#explicit-settings-in-every-profile-r-255-r3-explicit-config), [`failure_cause` line](scripts/README.md).

- **Decided:** a failed live command names its cause (class, safe code, module:line), never message text.
- **Decided:** `qualification.max_consecutive_missed_samples` is required, `0` in committed profiles; a caller phase that missed and got no answer is refused at any value.
- **R1:** the FLUX base and FLUX reference smokes keep the per-child rule (one answer before model load passes). Acceptable from 0 to 3, not above 3; make base, service and HTTP reports with one value.
- **R2:** inside one HTTP phase, one answer from before the load still counts. Acceptable up to 3.
- **R3:** samplers the key does not govern accept any number of misses (SDXL in-run/after-run reads, background samplers of Qwen-Image base/service, Images Edit and SAM 3, Qwen VLM smokes, in-run process-memory reads of the FLUX smokes); a Qwen-Image base/service report can show GPU peak 0. Separate task.
- **R4:** the Qwen-Image service qualification names `resource_sampling` before a wrong counter.
- **Effects:** ignored `*.local.yaml` profiles without the key are refused at load; earlier live reports are stale because edited modules are part of their hashes. On the laptop use at most 3 and quote missed-sample counts next to peaks.

## Plan-less dispatch for unobserved targets, unsent inputs and unusable replies (1065, 1066; R-090, R-206, R-260, R-261)

CPU tests with doubles only; live runs are `not_run`. Contract: [editors](docs/editors.md#unusable-planner-reply-1066).

- **Decided:** three keys under `correction.planning_dispatch`, all `false` in committed profiles; each sends at most one unverified request, never a pass.
- **Fail closed:** only a planner reply received on every attempt and unusable counts. An outage, deadline, rate limit, launcher failure, cut-off call or a mixed chain keeps the planner's stop. Decision 1076 excepts a fresh call: after one that brings no plan or no reply the edit is still sent. A safety-blocked fresh call stops edits and generations (`planner_safety_blocked`); one that failed on this machine stops the edit ([rule](docs/editors.md#unusable-planner-reply-1066)).
- **Also:** admission counts source, references and encoded mask against the client's image limits for every job, keys on or off; it newly refuses only what the client would refuse. This closes the residual P3 under 1052/1061.
- **Risk:** a cloud reply cut off or malformed before its text is read has no digest and stops; frequency unmeasured.

## Correction editor text form (1064; R-260, R-261)

CPU tests with doubles only; live runs are `not_run`. Contract: [editors](docs/editors.md#editor-text-1064).

- **Decided:** `correction.editor_text` (`form`, `exclude_changed_from_keep`), committed `checklist` and `false`.
- **Behaviour change with keys off:** a FLUX edit prompt holding a reserved tokenizer string is refused (`prompt_reserved_token`).
- **Residual:** prompt preflight cannot foresee pass splits, edit rounds or dropped edits; the route's own check can still refuse late. Live reports of the changed path need a new recording.

## Plan-less dispatch for generation-API edits, slice 1 (1052, 1061; R-261)

Accepted after two review rounds; CPU doubles only, no live image. Contract: [editors](docs/editors.md#generation-api-edits-without-a-plan-1052-1061).

- **Configurable** (all `false` in committed profiles): `unplanned_from_generation`, `implied_whole_image_scope`, `after_unplanned_violation`, `deliver_unplanned_edit` in `correction.planning_dispatch`.
- **Rejected:** a second delivery predicate beside `_delivery_for`; delivery and the text-leak check read the same one decision.
- **Residual P3, closed by 1065/1066:** admission now counts the encoded mask.

## Dispatch after a failed planner (1050, 1048; R-090, R-206, R-260, R-261)

Both changes are offline, off in every committed profile and never produce a pass. Contract: [generation](docs/generation-pipeline.md#local-planner-rejection-and-planner-unavailable-1050), [edit](docs/editors.md#open-question-dispatch-1048), [keys](configs/README.md). Each passed two reviews with residuals only; the CPU evidence is in the integration report, and no live run exists.

- **1050 generation.** The standalone local planner (only) may send the original prompt once, behind `dispatch_original_on_local_planner_schema_rejection` (reply digest bound to the configured artifact) and `dispatch_original_on_planner_unavailable` (no reply, or an overrun that interrupted the planner's own call). A merged-route failure already sent the plain prompt and is only pinned by a test. Rejected alternatives: admitting any overrun (it hid reads after a returned reply), inferring "no reply" from a missing digest, and gating the merged fallback behind a key.
- **1050 declared change with both keys `false`.** A managed lease close that fails after a returned reply, or that replaces a reply-bearing failure, is now recorded `provider_failure` with `other_qwen_failure` instead of a deadline or a code-less failure. The job outcome is unchanged.
- **1050 residuals accepted.** (1) An overrun while the job waits in the planner service queue carries the in-flight mark and is admitted; the PM may want it stopped like `planner_busy`. (2) A work deadline that expires while a reply is normalized is recorded as a deadline and admitted; a full fix needs a "transport response received" signal from the client. (3) The decision-375 continuation does not apply the 1040 kept stops (caller enhancement, text, canvas, cloud, single dispatch); aligning it narrows existing behaviour and is a separate user-visible task. (4) VRAM after an admitted overrun is unmeasured. Items 1 and 2 must be decided before `dispatch_original_on_planner_unavailable` is turned on anywhere.
- **1048 edit.** Path A sends one editor request after a trusted plan stopped only on open questions, and ends G40 `completed_unverified`. Path B (plan-less, user-scoped; decisions 1049, 1058) is built behind `unplanned_with_user_scope` (off everywhere): one request inside the user's mask or grant, G40 `completed_unverified`, one independent review on CPU doubles, no live run. Decided: only a typed `edit-v1` job is sent, with its edit instruction (1060); a `native_only` raw image is delivered with outside-mask change unjudged (1059). Path B choices pending user review: `enhanced_prompt`, `user_selections` and mask-plus-grant are refused, not dropped; an open-question stop with an empty plan goes to path B ([details](docs/editors.md#open-question-dispatch-1048)). Choices: `planner_incomplete` stays out of path A (no trusted plan); a plan-less send needs a change-kind proof, so it fails closed; one request is a fixed safety bound, not a profile count; the generate-then-edit leg got path A only until decision 1052 (entry above).
- **1048 residuals accepted (review R2 to R8).** R2: `first_stop` is written to every stopped job's planning evidence, so those bytes change with the keys `false`. R3: an unreadable review bundle counts as a dispatch job. R4: the stored bundle binds digests but cannot re-prove the derivation (question text is not kept). R5: the record is not bound to the bundle's request at integrity time; the runtime request-digest check (G01 `planning_dispatch_request_unbound`) covers it. R6: a stricter exit that ends a dispatch job does not carry the dispatch reason, so a count of G40 undercounts dispatch jobs. R7: a dispatch candidate can spend verifier calls (placement verification, count route) that only choose between two unverified exits; they stay under their ledgers and the one-editor-call cap holds. R8: a one-pass chain caused by optional references over the cap is refused under dispatch.
- **Integration.** The two patches merged without a textual conflict. The combination moved one guard: the ceiling-compare review needed a `test-only` row for the new generation test's `MAX_EVIDENCE_ATTEMPTS` oracle. No source or behaviour changed.

## Media grants, source-text attribution and guard repairs (1041, 1043, 2026-12-21; R-090, R-242, R-261, R-262, R-267)

Evidence is synthetic CPU only: zero real images, live reads, GPU or provider calls.

- **Media grants (audit PA-1).** `generation_media_authority.py` decides which user and derived images an external reader may receive. A corrected candidate reaches a cloud reader only with a complete origin, prepared and sent proof from the stored edit reports. The pass-report schema name and phases are defined once in `reference_pass_execution.py`: `pass` and `edit_round` must prove their editor sends, `whole`, `identity` and `edit_round_whole` are verification only, any other phase gives no proof and the writer refuses it. Review round 1 found a protected derivative reaching a cloud reader (fixed); round 2 found edit-round phases missing from the reader (fixed, accepted by the PM without a third round, decision 130).
- **Join with direct edit admission (PA-3).** `StageContext` and `_Run` carry both `edit_request_max_image_pixels` and `media_authority`; the production comparison call uses the host pixel limit and the effective verifier provider.
- **Source-text attribution (PA-2).** For a typed `input_image` edit, `generation_acceptance.check_image_candidate_leak` keeps the reader proof of the same OCR response and excuses a reference-text match only when `source_text_attribution.attribute_reference_matches` proves it is the supplied source's own unchanged occurrence (same text, box, frame and decoded pixels). A new, extra, moved or changed occurrence stays a leak; unproven evidence is `unavailable` and never passes. No extra read, no persisted OCR text, no new setting or tolerance. Ordinary generation, reference-as-canvas and generate-then-edit keep the unchanged matcher. Accepted limits: [audit handoff](tasks/archive/closed-20261231/R3_AUDIT_1041.md#handoff). Rejected alternative: subtracting equal strings before matching (it would hide a second copy).
- **Guard repairs.** Real defects fixed in source instead of registered: seven platform waits in `vast_evidence_pull.py` and `vast_transfer_stage.py` now pass through `bounded_wait`; `vast_transfer_stage._bounded_file` reads through `read_at_most`; `ApprovedVlmGguf.quantization_bits` is a required artifact field; the Qwen4 overlay states `vision.deployment_mode` and `vision.backend`. Registry, review and witness rows cover the remaining protocol-bound, safety-bound and test-only literals.
- **Worker selection (1043).** Claude Code interactive CLI workers, Codex secondary; routing in [PM_POLICY](tasks/PM_POLICY.md).

## Report labels and readiness (1008 D, 1041, R-258, R-261)

[Report labels](tasks/archive/closed-20261231/R3_LABELS_1008D.md) are display-only. Changing locale preserves evidence identities. [L40S preparation](tasks/R3_L40S_READINESS.md) separates offline defects from missing user-approved sources and measurements. Prior live results stay frozen.

[Direct canvas edits](docs/generation-pipeline.md#editing-a-supplied-canvas-with-samples-1038) use the receiving editor and verifier limits. Keep explicit request syntax and record the actual source of any reference capacity loss. Ordinary generation still uses its selected generator.

Decision 924 applies at render and direct launch. Bind each selected listener to its effective resource source, including additions from comparison arms. Reject output ownership collisions before publication. [Checks and remaining measurement](tasks/R3_L40S_READINESS.md#configuration-audit-and-tests).

Decision 835 adds a measurement-only Qwen4 arm. Both shards, projector and native launcher must verify before launch. Historical single-file identity stays unchanged. [Storage and setup](docs/model-storage.md) explain the lock-time custody rechecks and Windows rehash cost. Offline service checks cannot compile a missing binary.

[Rental readiness](tasks/R3_L40S_READINESS.md) uses one boot-bound clock from provisioning through teardown. Endpoint proofs must finish before the original cutoff. An unresolved exit keeps runtime evidence protected. For L40S Images Edit the complete report pair becomes authoritative at a successful no-replace publication after cleanup. Post-publication process status still controls the scheduled dependencies.

[Registered transfer](docs/note/N079-vast-gpu-host.md#transfer-and-credentials) uses a reviewed pair separate from smoke inputs. The final manifest commits publication. Only matching approval and host evidence exempt this inbound pair from controller pull. Authority, the original deadline and evidence limits stay unchanged.

The supervised host requires [read-only collection](docs/note/N079-vast-gpu-host.md#returning-supervised-host-evidence) because the separate controller cannot return the whole R-261 cohort. Keep the controller ceiling. Explicit inventory totals, bounded individual batches, before-and-after verification and a last-written completion receipt protect evidence under the original deadline. No model or quality claim follows from collection.

The selected Qwen reference editor determines whether a current HTTP proof is mandatory. Removing an evidence group cannot remove that obligation. Private qualification writes preserve the logical output path that participates in the digest. [Schedule impact](tasks/R3_L40S_READINESS.md#schedule-sensitivity) is an unmeasured 20 minutes, leaving four spare before additional work.

The [project audit](tasks/archive/closed-20261231/R3_AUDIT_1041.md) found inconsistent eligibility in the R-267 test UI. A contradictory generation label now preserves the displayed result and prevents automatic editing. Legacy missing labels still use the verified flag. The keyword guide now reflects the existing structural checks.

Decision 925 separates an index reader identity from permission to run it. Bind the active client to the selected service before accepting its policy. The [verification-only profile](docs/note/R3-vast-round-plan.md#11-store-transfer-reader-decision-649) cannot create receipts.

## Eligible diffusion dispatch (1040, R-206, R-242, R-247, R-260, R-261)

The [reviewed boundary and evidence](tasks/archive/closed-20261231/R3_DISPATCH_PLAN.md) separate permission to call a model from permission to claim success. Keep the selected generator, existing spend limits and an irreversible unverified label for the one eligible original-text send. Other providers lack this response proof. Retain named source constraints, freeze the target before proposal and carry compatible scope through an upstream status override. The first observation can still be wrong. No language lists, new VLM requests, global edit substitution or retrospective qualification. External prompt enhancement remains a future API option (1039).

## Reference-aware editing and test timing (1038, R-206, R-242, R-247, R-256, R-260, R-261, R-267)

[Study and evidence](docs/note/R3-flux-ref-laptop.md#comparing-edits-across-the-same-requests-1038). Bind comparison authority to the selected verifier and the ordered sample identities, checked labels and target rows. Retain source-only diagnostics without forcing edits from them. Keep user references separate from retrieved identity obligations. A mask or placement requirement can still stop an edit. No plan-free or global substitute is authorized. The earlier gap spanned planning, prior dispatch and verification, so case-specific language rules would leave it open.

[CPU timing](tests/CPU_GPU_TEST_PLAN.md#measuring-cpu-ci-1038-r-267). Seven matched local tests took 676.69 s before and 139.34 s after reusing immutable analysis. Partial slow-test history is biased, so retain the current shard assignment and collect per-file evidence separately on both platforms. [CI outcome](tasks/archive/closed-20261231/R3_REFERENCE_ROOT_CAUSES_1037.md). Count a combined case as passed only if both stages pass. This avoids crediting X04 for an unmet source requirement.

## Two-reference masked edits (1019, R-003, R-029, R-235, R-261, R-267)

[Trial and setup](docs/note/R3-flux-ref-laptop.md). Retain the legacy projection in base profiles because they load and historical evidence binds their existing settings. The fragment selects v2 and increases the worker frame to admit the configured request envelope. Pass the retained prior into the gate constructor so the existing digest check always runs on complete inputs. Keep standalone factories callable with two arguments. Display the planned edit roster separately from observed child dispatch. No new grants or catalog retrieval. The user granted one additional local job in 1029. It reached planning but the audit required review.

## Independent VLM/LLM role bindings and removal of the former fallback paths (decision 1011, T1–T7, R-261, R-267)

- Decision 1015 approved one configurable backend per active role, with shared backend warnings. Retired planner, generation verification and enhancement fallback paths are refused. Explicit primary arm and named-window grants and qualified agreement or unanimity checks remain. The retrieval-evaluation Haiku selector fallback and concept-card run escalation are retired.
- The generation/edit verifier policies, generation/edit catalogue selectors and source/candidate count roles are distinct. Transport and durable reader identity use the active role selection. A VLM COUNT qualification binds its actual reader connection, including the generation-only route. A different verdict connection cannot inherit that authority. LMF-1 artifact authority binds the selected ledger writer. The [note](docs/note/R3-vlm-role-backends.md) owns role and validation details.
- Profile and implementation scope changes invalidate affected evidence. Historical pinned inputs retain their verified migration provenance. Live quality and performance qualification for this change is `not_run`.

## Explicit `"clear"` clarification state normalized before `CorrectionGate` (clearstate, R-261, R-260)

Root cause from `lr779-edit-obj-01-r16-edit-obj-01` (`planning_evidence-7b997a8c*.blob`) and `lr779-edit-obj-02-r4-edit-obj-02` (`planning_evidence-e700a68a*.blob`), plus `edit-cnt-02` (`4e3dc0ab`) and `edit-vn-03` (`98a223f4`): under `response_format_mode: prompt_only`, `REPLY_SCHEMA` (`planner_wire_schema.py`) exposed `clarification` with `interpretation: enum ["usable", "none"]` and `question.minLength: 1`, so Haiku frequently filled the optional object on clear prompts using `"none"` ("No clarification needed; the request is clear.") or `"usable"`, and `CorrectionGate._honoured_clarification` / `_run` blocked complete, trusted ledgers as `request_ambiguous` (`G04`) without reading question text (by design, decision 589). Fix: (1) `planner_wire_schema.py` and `requirement_ledger.py::PlannerClarification` add `CLARIFICATION_CLEAR = "clear"` (`enum ["clear", "usable", "none"]`, automatically projected by `gemini_flash_lite_planner.py`). (2) `RequirementPlannerPayload.validate_bindings` (after v2 checks), `RequirementLedger.validate_complete_graph`, `ledger_from_planner_payload`, `_scope_free_contextual_declarations`, and `CorrectionGate._honoured_clarification` normalize `"clear"` to `None` (no clarification) without inspecting `question` text; `"none"` (`request_ambiguous`) and `"usable"` (`interpretation_unconfirmed` via `candidate_coordinator.py` and `read_clarification`) keep their exact semantics, and stored `correction-clarification-v1` artifacts/receipts (`automatic_review.py`, `correction_jobs_api.py`, `wp8_live_io.py`) remain strictly `{"usable", "none"}`. (3) `requirement_planner.py` updates `_PLANNER_SYSTEM_TEXT` to name all three states (`clear` / `usable` / `none` if unexecutable) while condensing unpinned phrases (`-11` bytes system text, `+10` bytes slot margin), bumping `REQUIREMENT_LEDGER_V35` (v15), `V45` (v16 gen), `V46` (v16 edit), `RETAG_REPAIR_V35`/`V40`, and `merged_vlm_contract.py` (`merged_vlm_v20`/`v21`). Live VLM calls are `not_run`.

## Singular selection cardinality and automatic review-pause polling (singlesel, R-261, R-260)

Root causes from `runs/corrections-8071/lr779-edit-attr-02-r4-edit-attr-02/` (`"Change her jacket from blue to dark green."`):
(1) `observation_audit.assemble_audit_plan` previously mapped every existing-object edit proposal without `source_selector_box` to `RegionSelection.ALL`, causing singular edits to hit `G29 automatic_plural_approval_unavailable` in `correction_review_operator.register_automatic_plan`. Fix (model-authored closed enum, zero word lists or per-language rules per decision 589): bump `OBSERVATION_AUDIT_REVISION` (`V17`), `COUNT_REMOVAL_EDIT_REVISION` (`V18`), `COUNT_REMOVAL_QUOTE_REVISION` (`V19`), `ATTRIBUTE_EDIT_REVISION` (`V20`), and `COUNT_REPAIR_EDIT_REVISION` (`V21`), leaving `ATTESTED_REMOVAL_EDIT_REVISION` (`V15`) and `ATTESTED_GLOBAL_REMOVAL_EDIT_REVISION` (`V16`) unchanged; require `"selection": "one" | "all"` in `edit_schema` and `parse_edit_proposals` when `"existing_object:*"` is offered without `source_selectors` or attested `TARGET` removal; update `EditProposal.selection` (`reviewed_placement.py` via `PlacementEdit.selection`, `automatic_placement.py`, `auto_reference_synthesis.py`), enforce selection agreement across merged replacement members and fail closed if `selection` is absent.
(2) `EditJob.terminal` (`edit_e2e_service.py`), `_settled` / `bind_receipt` (`e2e_job_evidence.py`), and siblings (`generation_correction.py`, `b3_cluster_smoke.py`, `correction_runtime.py`, `candidate_coordinator.py`) treated `is_review_pause` as terminal even under `candidate_review_mode == "automatic"`, racing with `authorize_automatically` during the ~140 ms transition after `awaiting_plan_review`. Aligned with `correction_runtime.py`: a review pause settles/stops polling only when `candidate_review_mode != "automatic"`.
Live VLM/GPU runs are `not_run` (CPU tests and recorded `attr-02` r4 reply doubles only).

## Uncarried `object_remove` refused at ledger admission (removefix / removefix2, R-261, R-260)

Root cause from `lr779-edit-neg-03-r8` (`planning_evidence-74c00968...blob`): an edit planner reply declaring `xe máy` (`entity`, `object_remove`) and `xóa` (`event`, `object_remove`, `covered_by=[0]`) with no `negative` or `counted_removal` carrier folded the command verb onto the target entity, leaving `edit_targets=[]` -> `planning_no_op`. Fix (language-neutral, zero word lists): (1) `requirement_ledger.py` adds blocking `operation_removal_carrier_missing` (in `PlannerIssueCode` + `BLOCKING_PLANNER_ISSUES`, outside `OPERATION_ISSUE_CODES` so one-repair can run) whenever any `object_remove` entity/count/relation/attribute lacks a carrier or any `object_remove` command `event`/folded `edit_verb_event` lacks a `NEGATIVE(requested_edit=True, object_remove)` or `COUNT(object_remove, count_basis="removed")` carrier (existing unflagged `negative` rows targeting an entity without a command event remain valid absence constraints so `admit_operation_retag` and `ChangeKindGate` issue their own refusals), scopes the `OBJECT_REPLACE`/`ATTRIBUTE` folding carrier checks in `_operation_carriers_valid` to V44 (`contract_version == "6"`), and restricts `uncarried_removal_targets` + `repair_supplied_negative_targets` (`depends_on == (target,)`) + `repair_changes_selectors` (mirrored in `merged_vlm_service.py` / `merged_vlm_repair.py`) strictly to entity targets named by `operation_removal_carrier_missing` issues in a non-truncated, unambiguous first reply. (2) `requirement_planner.py` bumps v16 edit prompt to `REQUIREMENT_LEDGER_V44` and adds `_feedback_text` + `_unmet_obligations` handling for `operation_removal_carrier_missing`. (3) `observation_audit.py` formats `COUNT(object_remove)` via `_counted_removal_label` (`must remove N of ...`) + `_COUNTED_REMOVAL_OBSERVE_TEXT` instead of affirmative phrasing. (4) `planner_attribution.py` maps `planner_operation_removal_carrier_missing` to `model`. Live VLM runs are `not_run` (CPU tests use scripted doubles and recorded `r8`/`neg-01`/`cnt-02` fixtures).

## Haiku edit planner reply refused as `planner_incomplete` (planfail, R-261, R-260)

Root cause, from the four captured replies replayed offline through the live decoder: neg-01-r2 and neg-03-r4 declared a `predicate` negative with no participant (`planner_negative_target_participants`, the prompt called preservation "an unflagged negative" yet no typing exists without a named entity); vn-03-r2 invented `*_context_note` keys and omitted `stage` (`extra_forbidden`, `planner_binding_version`); cnt-02-r2 used the target noun as the selector quote plus a relation row (`binding_selector_scope`, outcome `incomplete_coverage`, not `response_failure`). All four are possible only because the laptop planner runs `prompt_only` (json_schema returned "Schema is too complex"). Fix: edit prompt `REQUIREMENT_LEDGER_V43` restates the three rules in language-neutral wording; no validator, role, repair or wire rule changed, no word list. Tests replay the captures as labelled doubles (`tests/fixtures/planfail_haiku_edit_replies.json`) and show that each reply is still refused and its conforming encoding validates and binds. Repair skip is decided behaviour (decision 795 repairs only an omitted `negative_target`; contract lines "unreadable or conflicting selector baseline refuses"; `field_extra` final). PM decision pending user review: allowing one repair for a declared participant-less negative or for `field_extra` would change those decisions; not done. Live effect unmeasured. Details: [note](docs/note/R3-planner-v16-binding.md).

## Nothing-violated correction skip and same-intent lineage text (genskip, genfix, R-261, R-260)

`_correct` skips a `not_passed` correction for a `needs_review` or `completed_unverified` verdict with `violated_count` exactly 0 and no count-repair facts: record `{"status": "skipped", "reason": "correction_skipped_nothing_violated", "violated_count", "unverifiable_count", "policy"}`, no planner call, no pass (the verdict keeps its state); `not_completed` and `always` still correct (`generation_correction_skip.py::nothing_violated`, fail-closed on bool/None/negative/float). `lineage.same_intent` gained the judge's bounded `reason` (`max_reason_characters`, prompt V02) and, for a non-`same` verdict, the refused rewrite. Review finding F1 (P2): that text bypassed decision 567. Fix: `PromptEnhancer` takes the profile's `generation_pipeline.prompt_text_record` (None = record no text); `rejected_candidate` (cut to `max_rejected_candidate_characters`) is stored only when `enabled` is true, and a text above `max_bytes` UTF-8 is named `rejected_candidate_omitted: "too_large"`, never cut; with the opt-in off the record holds only the digest, verdict and reason. Sweep of other lineage text: `reason` is the judge's own sentence (kept, bounded, not prompt text; it may quote the rewrite, accepted limit); `added_details` (ledger values of an accepted additive rewrite, a disclosed feature, pre-existing) and `reason_detail` (the reader's bounded failure detail, e.g. an exception class name) are not part of this change and unchanged; every other refusal verdict keeps only a sha and a reason code. Rejected alternative: `max_rejected_candidate_characters: 0` as "no text" (the opt-in is the one switch decision 567 names).

## G04 `planning_outcome_ambiguous` on a generate-then-correct job (corfix2, R-261, R-260)

Live job `gen-neg-03` r29 settled G04 `planning_outcome_ambiguous` with no stated cause. Replay with labelled doubles (scripted local transport, real audit service, gate and validators) reproduced it: `_review_outcome` built the `CorrectionReviewBundle` with the correction job's planning-envelope prompt ids, but a prior (generation) ledger carries the generation job's (`<gen id>-original`), so the bundle validator `_validate_bundle_integrity` (via `require_complete_edit_authority`) refused "review bundle ledger prompt provenance does not match" (a pydantic `ValidationError`, a `ValueError`) and the blind `except Exception` in `DurableCorrectionRuntime._run_planning` swallowed it. Fix: the bundle takes `ledger.original_prompt_id` / `enhanced_prompt_id` (equal to the envelope's on the planner path; the prompt bytes stay bound by sha for a prior ledger). The validator is not loosened. New closed reason codes, never message text: `planning_gate_exception:<class>` (added to `planning_outcome_ambiguous` in automatic mode; class from `contracts.closed_error_class`: timeout, value_error, type_error, lookup_error, os_error, runtime_error, other; `gate_timeout`/`gate_cancelled` for the planning deadline and a cancelled gate; human-review mode keeps its single reason code and logs the class), `review_bundle_invalid[:<check>]` (the gate settles a refused bundle as NEEDS_REVIEW; `BundleRefusalError` carries a snake_case check code per validator raise), `audit_error_class:<class>` and `rewrite_check_failed:<class>`. Sweep: the generic excepts in the auto-reference stage and region preview/replan keep their hash-bound closed evidence codes (accepted limit: the evidence schemas are not widened) and log the closed class. Not verified offline: that the editor stage accepts a bundle whose `original_prompt_id` is the generation id (only the gate was replayed). Pre-existing, not from this change: `test_language_table_ratchet` fails on `observation_audit.ATTESTED_ROUTES`/`AttestedRoute` at the baseline. The leftover file `src/image_correction/error_classes.py` is an unused stub (shell delete is denied for tracked paths): delete it.

## Fresh planner calls after an unusable first reply (plretry, Q114 option A, R-261; decision pending user review)

Capture gen-neg-03-r25: the Haiku planner's only reply failed the v6 role check on a negative row, the repair is skipped by design (`planner_repair_skipped_undeclared_negative`), the primary arm has no local fallback, so the job ended `planner_identity_missing` with no image. New required key `claude.roles.planner_primary.max_fresh_attempts_after_unusable_reply` (non-negative int, 0 in every committed profile, a missing key is refused; the PM sets 1 in `.local` laptop profiles): when no plan stands after the first NORMAL attempt and its repair step (skipped, failed or not due) and the last outcome is a response, schema, domain or incomplete-coverage failure, `RequirementPlannerService` makes up to that many further calls with the same provider, model, prompt and contract (new attempt kind `fresh`; the NORMAL prompt, no repair text, no weakened check, no provider switch). Each call is a planner call: it counts in `calls_per_job` (1 + repair + fresh) for the chain-sum check against `requirement_planner.max_attempts` (so `max_attempts` bounds it; the key itself has no source ceiling), the standalone-arm job cap, the cloud projections and the Claude ledger (call id `claude-planner:<sha256(request)>:fresh<n>`); a refused or failed call ends the sequence, so a spent window or job cap is never exceeded. Every attempt is in the planner evidence (`attempt_sequence`, label `fresh`); `PlannerAttemptEvidence` allows repeated `fresh` entries and requires an earlier NORMAL one of the same provider and model. Scope: Claude primary only (a local or cloud-first primary refuses a count above 0 at construction); named-edit profiles (slot protocol has no name for a further call) refuse a count above 0; edit and generation planners both go through `plan()` and the merged route reads the same ledger, so one implementation serves all three. Operator note: `claude.request_timeout_seconds` must cover every planned call and a window `role_limits.planner` of 100 jobs x 2 calls (the c11 overlay) is too small for 100 jobs x 3 calls when the PM raises the key: raise it with the key. Not done: no live call (no paid, GPU or network use).

## Reader re-read on `unbound` (decision 936, Q109 "A", R-261)

`ModelTextReader.read` makes one more identical reader call when its reply is refused as `model_text_reader_unbound`, so one self-contradictory reply no longer caps enhancement or blocks count repair. Count: validated profile key `max_unbound_rereads` on `image_reader` and `model_text_reader` (1 in every committed profile, 0 = old behaviour, missing refused); calls add to `max_calls` (`max_total_calls`), count in the job allowance and in the Claude/Gemini projections. Config home: a field of `ImageReaderSettings` (it enters the binding and policy digests), with the six shared fields moved to `ReaderPolicySettings`; `StoreTransferReaderSettings` shares only that base, so the store block carries no ignored key and its policy digest is unchanged. `ReadingReceipt.refused` keeps each refused reply (code `unbound`, hash, JSON); `verify_receipt` replays the accepted reply only and checks every refused one is hash-bound to the same request and still refuses as `unbound`. Class sweep: the only mapping of a refused reader reply to a cap is this reader path (image_reader and model_text_reader share it); store transfer stamping is a different contract (no unbound code, batch envelope) and is not re-read. Only the first request of a read gets the transport retry. The `reviewed_second_reader` is a different reader and is untouched.

## Concept-pool headroom and reader empty roster (decision 927, R-261)

Live job `lr779-gen-cnt-04-r15` lost every keyword to the knowledge `pool_seconds` 60 deadline (restorer then embedder per request under one 8 GB lease; 12-08 four-keyword pools took 28-38 s). 8 GB profiles now give the service 100 s, the client 105 s and the two-round correction catalogue 400 s. A refused reader answer's enumerated values now go to `reason_detail`; `require_complete_answers` stays fail-closed. A prompt sentence for the empty roster was reverted: it moved `MODEL_TEXT_TEMPLATE_SHA256`, which every stamped knowledge store binds (`StoreReaderPolicy.template_sha256`), and knowledge-serve refused `store_transfer_reader_policy_stale`. Diagnosis: `.tmp/retrto/TASK.md` (not tracked).

rdrfix (decision 928): the sentence is restored byte for byte (an empty `image_indexes` list means `outside_roster` is a boolean, never null); `require_complete_answers` is unchanged. `MODEL_TEXT_TEMPLATE_SHA256` is now `81540e33...cb37` (was `631e1f5e...ca4a`); the only literal pin is `tests/unit/test_model_text_reader.py`, the other uses import the constant. The active knowledge index is stale until one re-stamp (measured 2 paid reader calls, `.tmp/restamp928/RESULT.md`, not tracked); not run here.

## r13 planner repair lineage (R-261)

The partial v6 projection uses the validator's edge checks before protecting source-bound dependencies, relation anchors or command coverage. Duplicate pointers preserve one legal occurrence. [Hash-matched replay](docs/note/R3-planner-v16-binding.md#r13-entity-target-refusal-and-repair)

## S25 concept pool resolution (decision 893, R-261)

The stored bundle stages enumerate the requested IDs independently of the catalogue outcomes. The checker uses those IDs and the trim and payload receipts to prove the outage shape. The knowledge-serve loader validates the same bytes that the gate hashes. A successful resolution establishes the recorded failure and the admitted profile snapshot. Live recovery is separate evidence. [Operator workflow](scripts/r3_e2e/README.md#pre-run-verdict-gate-previous_job_gatepy-pm_verdictpy-t-audit-gates-g2-r-261-r-028)

## Human judging evidence (SUS-002, R-261)

Case IDs are canonicalized by key. The order of images within a display role is part of the evidence. V1 verdicts remain visible in reports while acceptance uses v2. [Judging report and export](scripts/r3_e2e/README.md#three-verdict-judging-report-judging_reportpy-r-261)

## Exact retrieval performance (R-260, R-261)

PERF-003 and PERF-004 reuse the admitted index and preserve Python float reduction order at cosine thresholds. The activation lifetime follows the validated snapshot, with no independent cache policy. [Runtime and resource behavior](docs/knowledge-platform.md#exact-retrieval-activation)

PERF-005 uses the existing store cap for projection and artifact sizing. The internal request carries the admitted corpus and the provider batch limits apply at dispatch. The curator freeze request uses the existing bundle count limits and body byte limit. [Index record capacity](docs/knowledge-platform.md#index-record-capacity)

## Merged VLM fingerprints (R-261)

Reproduce the established v18/v19 digests by hashing the shared planner template with its v15 payload version filled in. [Offline evidence](docs/note/R3-planner-v16-binding.md#offline-evidence)

## Claude prompt-only replies (R-261)

The common stage client carries the full schema in a separate user data block because it can quote job text. The client budgets the extra bytes before dispatch and binds them into call evidence. [r11 diagnosis and offline checks](docs/note/R3-planner-v16-binding.md#r11-claude-reply-contract-across-roles)

## Admission and rented-host credential audit (R-261)

The standalone embedding profile owns listener settings. Policies with unsupported rights restrictions are refused before any bundle can project their grants. Launcher request counts provide no finite bound on GPU lease holds. The Vast launch gate preserves the local credential authority and exposes the decision-649 deployment block. [Knowledge policy](docs/knowledge-platform.md) · [Vast decision-649 status](docs/note/R3-vast-round-plan.md#11-store-transfer-reader-decision-649)

## Audfix1 literal regression follow-up (R-261)

C4a ruling 100 now checks the UI schema width directly because the loopback grammar supplies
no valid literal above the removed 64-character cap. [Schema evidence](docs/note/N037-wp12-service-boundary-libraries.md#mapped-and-scoped-ip-literals-audfix1-follow-up).

## Claude v16 HTTP 400 (R-261)

The v16 Claude grammar delegates the image ordinal bound to the existing local validator. A provider compiler regression requires provider evidence beyond the published schema counters. [Request reconstruction and limits](docs/note/R3-planner-v16-binding.md#claude-structured-output)

The shared transport now retains bounded, redacted 400 wording so the next replay can identify the provider refusal. [Receipt behavior](docs/note/R3-planner-v16-binding.md#claude-structured-output)

## Run 439 standalone authorization (decision 870, R-261)

The standalone grant pins the existing window, manifest and limits. Its first authorized reservation records the approved ceiling in the same accounting transaction as the call and carries forward prior usage. Merged profiles retain their original grant. [Migration and evidence](docs/note/R3-haiku-primary-arm.md#run-439-standalone-migration-decisions-869-and-870-r-261)

## Source selectors (R-261, R-267)

The planner supplies source-only qualifiers separately from its final obligations.
Selector admission uses exact spans and typed edit-carrier bindings. Selection
and mask evidence remain subject to the existing audit. First-reply adherence
and semantic misclassification rates need paired live measurements.
[Planner contract](contracts/REQUIREMENT_PLANNER.md)

## Agy multi-edit admission (2026-12-05, R-261, R-267)

G8 keeps one authorized path per call. A mixed edit form is an ordinary denial. Unknown nested keys and spoofed text remain protected. A1 uses a separate owned file so the existing single-edit check stays independent. [Profile and qualification](docs/note/R3-agy-parity.md#pm-qualification-and-adoption)

## Agy nested-agent admission (2026-12-04, R-267)

The PowerShell adapter supplies its host venv identity and binds the pytest selection exemption to the canonical test slot. The lexical boundary and local profile update are documented in the [admission note](docs/note/R3-nested-agent-admission.md).

## cifix11 CI recovery (2026-12-03, R-267, R-261)

Preserve exact representable generation deadlines and the decision-798 shipped UI budget. Bind moved recovery exits and keep single-fetch diagnostics under the existing Vast contract. [CI repair note](docs/note/CI-cifix11.md)

## Decision 728: PM resolution of an infrastructure-failed zero-reference job (2026-11-25, R-261)

Q39 A (user). `previous_job_gate.py` lifts one `references_zero` finding with a PM-written, hash-bound `pm-resolution.json` for a final attempt whose record names a configured infrastructure failure and whose fix commit touched a configured path. Code: `scripts/r3_e2e/resolution_check.py` (invariant, checks, residuals), `pm_resolution.py` (writer). Usage: [runbook 7a](tasks/R3_GPU_BATCH_RUNBOOK.md#7a-pm-resolution-of-an-infrastructure-failed-job-decision-728).

Accepted residuals, **pending user review** (PM decision; no user approval recorded):
- R1 a comment-only edit of a fix path counts as a fix.
- R2 a later revert of the fix is not seen (only a clean working tree is checked).
- R3 the committer date is forgeable by whoever commits.
- R4 evidence is existence- and hash-bound; its content is not parsed; the PM states it supports the claim.
- R5 the job records no git revision; "ran without the fix" is approximated by `terminal_at <= committer time`.
- R6 near-names of never-eligible causes (e.g. `no_concept`) rest on the PM's config.
- R7 POSIX: a kill racing git's exit can reach a reused process-group id within microseconds.
- R8 git 2.24-2.31 ignore `GIT_CONFIG_GLOBAL`; no global file is reachable anyway.
- R9 `max_future_skew_seconds` has no source ceiling; a large value widens the forgeable window.
- R10 a generation job without a parsable `created_at` is refused (`job_record_unreadable`) until restored or moved out of the scanned roots.
- R11 a checkout without usable git history (no `.git`, shallow, wrong toplevel, grafts) refuses every resolution; the original finding stays.

Evidence: offline check on a scratch copy of the demo706 r2 job with real git (refused without, accepted with, refused after a byte change); recorded in the gate task file. Not a live GPU run.

## Vast store transfer (2026-11-22, R-261)

Decision 649 uses the existing Claude reader role on a named ledger. Reuse the evaluation reservation counters for read-only admission and count dispatched API errors toward the grant. The matching receipt policy covers the index and allocation. Evidence and the configuration audit are in the [task record](tasks/archive/closed-20261231/R3_LMF_TRANSFER_STAMP_TASK.md#turn-3-2026-11-22).

## A1 model intent migration (2026-11-09; pending integration)

R-261, decisions 628–631: reuse the configured merged VLM call, bind quotes by exact NFC, execute model fields and review missing evidence. Retire prose/spelling/shape/name gates and the pre-intent client. Round 3 migrates merged v4/templates v09-v10 to A2 V27/wire-v13, removes measurement plumbing, binds configured composite filters and retires the source-pinned FLUX token ceiling. The narrow rule repair was dropped because Unicode properties cannot establish intent. Source-contract/CPU evidence, per-key audit, required cross-branch integration and unchanged historical pins are in the [task](tasks/archive/closed-20261231/R3_AUDIT_FIX_A1_TASK.md) and [research note](docs/note/R3-audit-a1-model-intent.md). No live quality or acceptance claim.

## Hardcode gates (2026-11-08)

R-261/R-255, S27: inventory single letters, small sets, numeric clamps and scripts; replace linguistic tables with Unicode properties and require operational choices explicitly. New copy-rule/index identities prevent old evidence from attesting the changed algorithm. Unsupported forms refuse conservatively; no dictionary/config-table replacement. [Compatibility](docs/note/R3-hardcode-gates.md); [audit and checks](tasks/archive/closed-20261231/R3_LMF_HARDCODE_GATES_TASK.md).

## LMF completion G9c (2026-11-08)

R-261/R-255: required operational budgets and report-bound qualification criteria replace hidden defaults; structural claim records and Unicode readability replace language-specific admission/spelling. The narrow dictionary/config-table approach was dropped under S27. See [settings and contracts](docs/note/R3-lmf-completion-settings.md) and [G9c evidence](tasks/archive/closed-20261231/R3_LANG_MODEL_FIRST_TASK.md). Digest pins remain PM-owned.

## T-AGY-PARITY candidate (2026-11-08, R-261)

Decision 618 / accepted v8: keep the verified process-exit fact separate from cleanup authority because handle, receipt or pending-entry cleanup can fail after every process has exited. Publish release authority only after all cleanup succeeds; otherwise retain the first error, registry ownership and lease, and refuse re-entry without another proof or deadline. The [candidate contract](docs/note/R3-agy-parity.md) owns the state/receipt order, all-handle close behavior, Windows owned-tree host qualification and R1/R2/T-AGY-JOBLIST/probe PID-reuse residuals. Native admission and full Agy adoption gates are unchanged.

Decision 615 closes the extra-writer denylist and malformed descriptor-identity findings with one shared canonical validator, a positive extra-shape gate and post-alias owner/effective-Allow validation; ignored ACEs and worker precedence stay unchanged. Contract/verification limits: [candidate note](docs/note/R3-agy-parity.md); full command/audit/mutant evidence: [round-4 task](tasks/archive/closed-20261231/R3_AGY_PARITY_TASK.md#decision-615-round-4-r-261). No privilege, policy key, identity discovery or native API added.

Implemented the approved scratch-build plan for decisions 596/605/606/612: own-worktree tooling and review writes are admitted; executing policy remains root-owned. The [candidate contract](docs/note/R3-agy-parity.md) owns native-authority/profile migration, qualification v4 (executable identity bound) and caption dispositions; the task report owns checks. The review fixes require host/worker writer-boundary validation for user-installed CLIs (decision 614) and per-launch byte identity, retain every candidate HEAD/alias failure, share NFKC separator-pair refusal before filesystem access, remove ambient executable/cwd/environment authority, folds input/resolved protected paths consistently and resolves relative probe configs. Windows uses a gated wrapper plus host-owned job; Linux production refuses until a qualified kernel descendant owner exists. Process-group emptiness was rejected as proof because children can escape sessions/groups. Unverified exit retains ownership/lease and blocks reset. Normal turns refuse unqualified/stale profiles; adoption and real-kernel/installation qualification remain PM-owned.

## R3-SEMANTIC-DEFAULT a1 (2026-10-09)

Implemented decisions 187/195/198b with the spec PM corrections and the PM scope answer: reusable M6 region approval only, no automatic plan admission or independence changes. Typed GLOBAL kind/operation represent GL/scene-wide scope; local/unresolved/cyclic dependency chains count as scope bindings; global-only dependencies are allowed. See [source findings and integration contract](docs/note/R3-semantic-default.md) and [audit/checks](tasks/archive/closed-20261231/R3_SEMANTIC_DEFAULT_TASK.md). Historical gate/replay bytes preserved through explicit test policies/provider identity. No live/release qualification claimed. G-03/R-058/R-027 follow-up implements decision 153b: complete per-pair object counts, protected identity and layout are required for global automatic pass; missing evidence completes unverified. The same note owns the contract, research limitations and AUTO-MODE integration.

- 153b continuation (2026-10-09): completed timer-free structural-gate validation; fixed the missing global_edits.py import-closure binding in all five top-level evidence scopes. Evidence, audit, mutations, limits and superseded checks live in [the task handoff](tasks/archive/closed-20261231/R3_SEMANTIC_DEFAULT_TASK.md#153b-continuation-completion). Historical evidence and verifier-independence policy remain unchanged.

## R3-AUTO-MODE P3 follow-up a1 (2026-10-09)

- Pins the NATIVE-ONLY merge resolution (`cddbb1a`) with tracked tests: the mint skips ineligible routes, an all-ineligible chain ends G34 `FAILED`, a skip after a real attempt ends G25 `completed_unverified`, the human path stays on the cursor route; F2 (`_stored_scope_facts` returns `(None, None)`) proven fail-closed (G09).
- N5 chose a new deadline gate G37 over reusing G25 so the deadline reason and `TIMED_OUT` (no candidate) are kept; N3 settles, when the human-queue (or runnable) bound refuses startup, only the resting automatic outcomes that need no work (candidate-review rests via G26, stopped or past-deadline jobs via G36); plan-review and route-authorization rests stay untouched and are logged (`automatic_rest_deferred_startup_refused`) for the next startup, so a refused startup runs no authorizer, SAM or candidate (PM decision pending user review, conservative and reversible); N6 widens the delivery fallback to every store refusal except a stale ETag; N7 keeps `frozen_registries` for automatic jobs only.
- No setting, profile or digest changed; the literals are classified in the [task audit](tasks/archive/closed-20261231/R3_AUTO_MODE_P3_TASK.md). Gate map: [N075](docs/note/N075-automatic-mode-gate-map.md). No live evidence; all tests are CPU unit tests.

## R3-CONCEPT-BUDGET (2026-10-17)

PM decisions pending user review (Q1-Q5 of [the task](tasks/archive/closed-20261231/R3_CONCEPT_BUDGET_TASK.md)): no H200 startup warm-up; the load is detached only in warm pools (8 GB keeps cancel-with-request, decision 383); the concept sub-budget is enforced in `KnowledgeConceptSource.deadline_seconds` (required, = `merged_vlm.concepts.retrieval_seconds`) and summed by the validator, not moved inside the merged stage (that needs a `MergedVlmService.run` change owned by M4); the service's queue wait counts inside its `retrieval_seconds`; two tracked H200 overlays (20.0 / 19.0, unmeasured) with a test of the sums on real files. Rejected: a new `models_loading` failure code (it would change the versioned `concept-retrieval-v1` vocabulary); a pool-level load-bound key (the member `load_timeout_seconds` and the lease timeout already bound a load). Risk carried: after each 900 s idle unload the next request is cold and capped; one failed load is retried only by the next request (single flight), never in the background. Retrieval latency, cold and warm, is a GPU-round measurement (plan in the task file). No live evidence; CPU tests with labelled doubles.

P3 fix round (PM GO, 2026-10-17): lifecycle tests are bounded (20 s per scenario, 10 s per `aclose`), so a regression fails instead of hanging; `aclose` with a stuck loader stops every other member through the new `AsyncResourceManager.close_settled` (the manager's `aclose` has no timeout and would wait for the stuck start), names the stuck member and keeps `_closed`; a `use` whose member `aclose` stopped under its lease raises `ConceptModelPoolError` (no use-after-stop); `events` keeps the newest 256 (safety-bound memory limit); a joiner of a load that unloads under GPU contention still fails closed with no reload (decision 383; residual); the 60 s limit stays a measured gate, no cap enforces it. Details: [task](tasks/archive/closed-20261231/R3_CONCEPT_BUDGET_TASK.md).

## R3-EMBED-LOOPBACK (2026-10-18)

Decision 426 ("Option A"): a literal loopback `knowledge.embedding` endpoint loads without `allow_remote_endpoint`; a non-loopback one still needs the flag, HTTPS and the service key (265). One predicate, `qwen_client.endpoint_is_loopback` (the existing `ipaddress...is_loopback` test), now backs `validate_base_url`; it additionally refuses IPv4-mapped and scoped IPv6 because Python 3.12 reports `::ffff:127.0.0.1` as loopback (PM-accepted, stricter for every `validate_base_url` caller). `validate_base_url` also refuses port 0. `validate_knowledge_client_url` keeps its own inline test (not changed). Profiles: `dev`, `linux-h200`, `evaluation/r3-gen-8gb*` and the two knowledge examples moved to the server-owned external block with an unqualified evidence placeholder; `embedding_service.enabled` is `false` there (the validator forbids both). PM decision pending user review: `services/embedding.example.yaml` stays the remote TLS receiver (it is already key-checked, deploy files use it); the loopback pairing is an override documented in `configs/README.md` and validated by test, not a new profile. Details and audit: [task](tasks/archive/closed-20261231/R3_EMBED_LOOPBACK_TASK.md). CPU tests only; no live evidence.

## Decision Log

## 2026-10-09 R3-PREC A2 bounded follow-up

The PM accepted the prior chain's fail-closed residuals. R1–R5 add the two missed
qualification roots to verified ownership, repair the native-entrypoint harness,
reject true-policy multi-worker in-process embedding before composition, and test
poisoned-state refusal. No new setting or profile default is introduced. Native
harness evidence uses a labelled venv-location guard double and model stops;
unguarded integration and CUDA kernel qualification remain pending.
[Audit/checks](tasks/archive/closed-20261231/R3_PREC_A2_TASK.md#bounded-follow-up-r1r5-2026-10-09),
[behavior](docs/note/N065-explicit-model-precision.md).

R3 DINO attempt 1: [task report](tasks/archive/closed-20261231/R3_DINO_SERVICE_TASK.md), [service note](docs/note/N065-dino-service.md). Additive standalone `dino` profile; DINOv2-small is PM-pending, no winner selected. RAM admission covers decoders before queue admission and processor scratch (H20064 GiB); global drain precedes CUDA cleanup; offline hash-verified staging prevents source replacement during load. Flash/flex, warm pools and dedicated host-set integration refuse pending qualification. The PM explicitly authorized sequential direct Codex tests after the limiter lock-directory refusal. Batch1 requires at least two effective concurrent workers; discovery reduction refuses without ignoring a configured GPU. N4 migration and labelled evaluation remain separate tasks. Fix round 1 moves DINO to independent dev/H200 profiles, restoring correction hashes; builds fp32 then casts, separates pre-allocation batch refusals and validates activation capacity. The bounded follow-up moves semantic admission to DINO-owned settings and gives diagnostics a separate entry, preserving qualified evidence scope membership. Shared config retains only the structural DTO and listener security; DINO entries require the owned loader. See the task audits/residuals before R3 integration.

## R3-FLUX2-GEN implementation candidate (2026-10-09)

- Implements the requested FLUX shared Generations/Edit service, regular Klein semantic/reference editing, validated request policy and shared dynamic scheduling. [Operation note](docs/note/flux2-image-operations.md); [configuration audit and CPU evidence](tasks/archive/closed-20261231/R3_FLUX2_GEN_TASK.md).
- Ownership choice: reload one pipeline per transient leased batch; component sharing remains unqualified because WeeLLM mutates hooks. Global capability conservatively reports capacity one; native-mask concurrency evidence cannot qualify it.
- No profile enables the new operations, no routing order changed, and no historical report was rebound. Installed WeeLLM differs from the approved managed pin; PM deployment/review and GPU/quality/performance qualification remain pending.

Live decision log (documentation release 0.22, 2026-10-07). The detailed R1 and R2 era entries (2026-09-11 to 2026-10-05) are archived verbatim in [tasks/archive/implementation-notes_THROUGH_R2.md](tasks/archive/implementation-notes_THROUGH_R2.md); old links to its dated sections resolve there. Decision provenance by number: [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md). Research notes: [docs/note/](docs/note/README.md). Per CLAUDE.md section 9, record here unspecified decisions, deviations, assumptions, tradeoffs, rejected alternatives, risks and evidence, linking notes, changed files and tests; never describe a proposal as approved or an unrun test as evidence.

## 2026-10-07 documentation condense (release 0.22)

- **Decision:** the user asked for much shorter project documents and PM memory that keep every detail that still matters; the PM delegated it to a Sonnet 5.5 implementer with a cross-family equivalence review instead of user diff review (decision 163).
- **What changed:** `CLAUDE.md` and `AGENTS.md` condensed (byte-identical); PM-only dispatch rules moved to [tasks/PM_POLICY.md](tasks/PM_POLICY.md); decision provenance moved to [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md); closed history of STATUS, PROJECT_CONTEXT, IMPLEMENTATION_PLAN, implementation-notes and LESSONS_LEARNED moved verbatim to [tasks/archive/](tasks/archive/); LESSONS_LEARNED gained a deduplicated Rules digest.
- **Evidence:** the rule-by-rule equivalence table and the lost-line check are in [tasks/archive/closed-20261231/DOCS_CONDENSE_TASK.md](tasks/archive/closed-20261231/DOCS_CONDENSE_TASK.md).
- **Rejected alternatives:** deleting closed history (rejected: moves only, never deletes); rewriting relative links inside the verbatim archives (rejected: it would break the verbatim guarantee, so archives carry a header note instead); shortening CLAUDE.md to 20K characters by dropping rules (rejected: the size target was met only partly, see the task file).
- **Risk:** a rule moved to PM_POLICY.md is no longer in the always-loaded file; CLAUDE.md section 13 carries a digest and a mandatory pointer, and the PM reads PM_POLICY.md at session start.

## R3 decisions recorded in STATUS (summary; details in the task files)

- R3 design choices and user decisions 153-163 are in [tasks/STATUS.md](tasks/STATUS.md) and [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md). Research notes N055-N060 are not on this base; they live on their R3 branches (see each task file) and arrive with the R3 batch merge.
- New entries for R3 go below, newest last.
Added fork packet v2 and lineage v3 for reviewed ledger proposals; v1 packets keep plan-only meaning and placement lineage v2 is unchanged. Every admitted child ledger is application-built from the exact parent prompt with configured atomicity/coverage, policy and plan reconciliation. Parent Qwen proof uses the actual normal-plus-one-retry protocol and provider mapping, not the audit extra-call budget. Null parent ledgers require recorded attempts; no proof is fabricated. The registry sibling sweep added recomputation at authority/dispatch resolution and a proposal marker that makes lost lineage refuse. Parent ETag checking is atomic at child creation; normalized, resolved output paths cannot alias the parent. See [N054](docs/note/N054-reviewed-ledger-admission.md) and [Attempt 1](tasks/archive/closed-20261231/R2_LEDGER_SIMULATION_TASK.md#attempt-1--completion-report) for catalogue adaptations, tests, mutants, audit and hash scopes. This is implementer CPU/replay evidence; independent acceptance and phase A requalification remain PM-owned. Deterministic trust is not semantic/visual quality certification, and reviewed negative-scope edits remain conservatively limited to removal.

## 2026-10-09 R3-COLLECTOR-YIELD a2 (decision-site evidence, port allowlist, report directory)

- **Decision:** every refusal site that scans a keyed record now attaches the field name and a bounded text window (`RefusalError.field` and `.context`, report entries `field` and `context`); the Commons title is scanned before the `Candidate` is built so its site survives; list-valued `Restrictions` are kept as bounded lists; the Openverse and policy scans keep their field too.
- **Ports:** `PORTS` is an allowlist of CC jurisdiction codes, so licence element codes (nc, nd, sa, by, cc) are never ports. The list comes from a secondary compilation (Wikipedia, read 2026-10-09) because no primary CC page listed the codes; a real port missing from it is refused (yield cost only). Assumption until the `--metadata-only` report shows real values.
- **Report directory:** new required `collector.report_directory`; a `--metadata-only` report is a new file inside it (exclusive create, no overwrite). The ignored local YAML must gain the key. Metadata-only reports no longer carry hard cases.
- **Rejected:** locating the field of the whole-evidence regex sites by scanning per field instead of the joined dump (it would change admission); a hard-link atomic create (not available on every filesystem).
- **Residuals:** EXIF-rotated renditions refused fail-closed after download; stored long side may reach the 1920 ceiling; `needs-user-label-manifest.json` must be deleted by the PM before a purge; free-text port next to the rights port is not compared; the dual-offer category wording is an assumption.
- **Evidence:** [task file](tasks/archive/closed-20261231/R3_COLLECTOR_YIELD_TASK.md) a2 section, `tests/unit/test_r3_e2e_yield_a2.py`; CPU/source only, no live API call.

## 2026-10-05 B3 keyed child PM triage T1-T6 (Attempt 2)

Implemented the entire deduplicated review list in the isolated worktree; see [task Attempt 2](tasks/archive/closed-20261231/R2_B3_QUALIFIER_CHILD_KEY_FIX_TASK.md#attempt-2) for proof, sibling inventory, commands, mutants, complete audit and not_run boundaries. OS-derived executable authority replaces ambient PowerShell discovery in both reader/provisioner. Profile and listener selection precede credential checks; fixed setup/credential reasons propagate to both owners. Request-thread Qwen descendant failures use a process-local event channel; a failed log cannot prevent cleanup. The installed uvicorn 0.52.4 conflates bind and lifespan exit codes, so a scoped LogRecord factory observes only typed bind errors and is restored on exit. Text and status are never phase authority. One shared log identity closes the surviving log-name mutant. The T6 fixture-cleanup change was reverted by the PM at integration: both delta reviewers reproduced P2 defects in it (Windows teardown errors on held lease files; deletion through a replaced ancestor junction). `project_tmp` keeps its base behaviour, and the PM purges `.tmp/tests` after runs (decision 109). Operator documentation is updated once under the explicit T5 request; B3 report v1 retains its structure with additive refusal values.

PM decision pending user review: apply the PM-selected fixed phase vocabulary/report compatibility policy, preserving generic setup refusal when a phase cannot be proven. This is implementation evidence, not independent acceptance. Five exact top scopes are affected; Qwen's shared qualification source also stales three lower reports, making nine bound dev reports require fresh qualification after integration. No historical rebind. All eight distinct mutants killed and required scoped checks pass. Ten inherited fixture trees and owned scratch removed; noncredential space reclaimed 364,803,369 bytes. No full suite, native Linux, network, GPU/model/provider, quality/performance, installs or Git publication in this lane.

## 2026-10-04 R2 F4 reviewed placement (decisions 137 and 138)

Decision 137b permits a human to accept or reject the exact missing-object proposal through WP8 W2, while retaining `review_required`. Decision 138 accepts Attempt 1 after Sol 6.1 READY and Gemini READY reviews, pending the single final Opus integration review; only concrete wrong outcomes block. Decision 113 makes this the single acceptance documentation update. See the [F4 acceptance/audit](tasks/archive/closed-20261231/R2_F4_REVIEWED_PLACEMENT_TASK.md#acceptance), [architecture](docs/architecture.md#f4-reviewed-missing-object-placement-decisions-137-and-138) and [operator instructions](docs/upstream-integration.md#f4-placement-review-operator).

The Gemini pre-mortem's five binding corrections govern the implementation:

| Gap | Accepted implementation |
|---|---|
| G1: serializable authority | Only the immutable, non-serializable in-process registry token grants placement authority; wire/context models carry data only. |
| G2: caller-edited plan | The child plan comes solely from the durable, hash-bound proposal; decision packets carrying a plan refuse. |
| G3: caller-injected regions/support | Support and region IDs derive from the frozen group; external decision/support fields cannot grant F4 scope. |
| G4: stopped evidence treated as a proposal | Distinct typed proposal artifact/media and publication counterparts separate pending placement from planner failure evidence. |
| G5: omitted negatives | Reconstruct C2/N1 validation and check every negative ledger entry before dispatch, independently of reply forbidden indices; display all negatives for review. This is lexical validation, not semantic hypernym inference. |

Rejected alternatives: an editable plan would approve different content from the proposal; a second approval mechanism would duplicate the existing registry and W2 authorization path. Acceptance instead consumes one immutable decision, one destination-bound child and one dispatch. It never renews the parent deadline, changes policy, reruns Qwen for the child, retries uncertain provider work or allows route fallback. References, arbitrary masks, mixed existing edits and widened support remain unsupported for this path. C2/N1 validator refusals cannot be waived by acceptance.

Residuals: decision 138b retains semantic hypernym/synonym negation (`no animals` versus `kitten`) for informed human review, and self-consistent wrong visual counts remain a quality risk. Placement job graphs are permanently excluded from automatic retention pruning; safe graph reclamation needs a separately designed operation. Existing author/reviewer scratch cleanup was blocked and remains PM-owned; this documentation task does not retry those deletions.

PM fix `6283edd` makes `wp8_evaluation.parse_fork_packet` explicitly refuse F4 decisions after the public fork parser return type widened, adds its regression, and keeps a disabled placement profile in the legacy round-trip test. The lesson is to run mypy on all of `src` whenever a public signature changes, including unchanged callers. No new runtime/test/configuration edits or runtime tests occur in this documentation task; the executed row-by-row configuration audit and CPU evidence remain in the implementer record.

All seven top evidence scopes change and require requalification in the final GPU batch: served micro-batch, served capacity-one, FLUX private HTTP, Gemini references, Qwen HTTP, Qwen base and Qwen service. Qwen base/service path inventories did not expand, but member bytes changed. Historical evidence must not be rebound; this acceptance grants no new live-call budget. GPU live, Linux live, CI, quality/performance and final Opus review are `not_run`/pending. H200 activation values are bounded configuration recommendations, not measured H200 evidence. Earlier dated descriptions of the missing reviewed-placement path are historical; F4 supplies only the constrained CPU/source path now documented.

## 2026-10-03 R2 WP8 harness

**Disposition:** attempt 3 is accepted in CPU/source scope, pending one final Opus review. Decision 113 applies: documentation is updated once at acceptance. The [specification](tasks/archive/closed-20261231/R2_P7_WP8_PLAN.md) remains separate from the [implementation/acceptance record](tasks/archive/closed-20261231/R2_P7_WP8_HARNESS_TASK.md#acceptance). Round-1 Sol reported F1-F7; Gemini returned READY. Round 2 Gemini returned READY, while Sol returned FAIL on F5 only. Attempt-3 delta reviews by Sol and Gemini both returned READY. Review files are named in the acceptance record without links into temporary storage.

**PM triage and tradeoffs:** F1 requires authoritative final watchdog history even after a durable stable state; F2 requires shared reviewed semantics/support identity before debit and on reload; F3 requires exact preservation-goal coverage and both inspection scales; F7 requires verified calibration source bytes/current identity and derives timings rather than trusting declarations. F4 is bounded to receipt-bound same-stage/same-input measurements, with no aggregate-job timing substitute. F6 is bounded to truthful eligibility/exclusion reporting: eligible reference cells report `reference_dilation_unsupported`, while eligible native cells remain selectable. These bounded dispositions retain explicit gaps against the full plan rather than claim experiment coverage.

**Attempt-3 redesign invariant:** F5 accounting classifies the stored outcome/reason/stage against an explicit terminal allowlist before presentation remapping. Missing/unknown receipts, raw `PLAN_READY`, absent decisions, pending candidate review and generic unreached phases remain incomplete. Exact frozen exclusions and phase-bound stops need matching context. One accounting verdict feeds HTML, private packet and report JSON. The named `run_accounting`, `scoring` and `lifecycle` gates must each be boolean true for gallery completeness; delivery adds only its own gate and cannot upgrade any work gate. Conservative planning-only `PLAN_READY` remains unprocessed until reviewed execution, without rewriting receipts.

**Decisions and deviations:** share SOURCE-only Qwen planning and fork explicit reviewed children per route/variant, retain original failures and actual simulation identity, debit before dispatch, never refund or regenerate rows, keep raw/final provenance, and freeze report versions create-only. The default profile defers stale Qwen editor evidence; decision-131 inclusion is a later separately admitted phase after the base-family seal. Grounding records never enable placement continuation in this harness. Existing qualification closures include new reachable telemetry/lineage modules; stale evidence is not rebound. The PM `editor_process` readiness fix `12852d9` rejects progress before readiness and requires checked readiness before progress can be consumed; it is part of the reviewed candidate.

**Residuals:** verification replay remains `not_run: no_verification_replay_seam`. Production planner/audit receipts lack per-stage export, so thinking gates stay off without real matched per-stage measurements; typed CPU records are not measurements. Reference-plus-width profile generation/execution is unsupported. Recovered rows stay lifecycle-incomplete; recovered timing is never claimed as measured, and the whole-run lifecycle gate fails closed. GPU live, Linux live, CI, quality/performance and private publication are `not_run`; final Opus review is pending (`not_run`). CPU/source acceptance does not imply release acceptance.

**Changed behavior and tests:** [contracts](src/image_correction/wp8_contracts.py), [freeze/comparison/seal](src/image_correction/wp8_evaluation.py), [live phases](src/image_correction/wp8_live.py), [watchdog/lifecycle](src/image_correction/wp8_live_runtime.py), [transport](src/image_correction/wp8_live_io.py), [owned adapters](src/image_correction/wp8_live_process.py), [grounding](src/image_correction/wp8_grounding.py), [report/delivery](src/image_correction/wp8_report.py), [worker readiness/timing](src/image_correction/editor_process.py) and [CLI](scripts/wp8_editor_comparison.py). Regression evidence is recorded in the handoff for [review classes/F5 property](tests/unit/test_wp8_review_classes.py), [step telemetry](tests/unit/test_editor_step_telemetry.py), [editor process](tests/unit/test_editor_process.py), [reviewed fork](tests/unit/test_reviewed_fork.py), [evaluation](tests/unit/test_wp8_evaluation.py), [live phases](tests/unit/test_wp8_live.py), [watchdog](tests/unit/test_wp8_live_runtime.py), [report](tests/unit/test_wp8_report.py) and [CLI](tests/unit/test_wp8_editor_comparison_script.py). Tests are referenced as historical CPU evidence, not rerun in this docs-only task. See [architecture](docs/architecture.md#wp8-matched-editor-evaluation-harness-r2-p7), [GPU guide](docs/gpu-execution.md) and [operator runbook](tests/CPU_GPU_TEST_PLAN.md#wp8-editor-comparison-operator-run).

**Configuration impact/audit (documentation delta):** none; this acceptance adds no runtime value, default, schema, profile or literal. Existing row-by-row audits and override/failure tests in the task record remain authority.

| Changed configuration path | Validation | Example/profile | Override/failure test | Literal class |
|---|---|---|---|---|
| None (documentation only) | No runtime/test/config bytes edited; Git diff and candidate-manifest verification | Existing `wp8.example.yaml` and `wp8-rubric.yaml` unchanged | No new behavior test required; relative-link check for changed docs | No new runtime literal; command examples are operator documentation |

## 2026-10-03 R2-P6 B3 launcher, Attempt 1 resumed

PM resolved the idle topology blocker with bounded active observation; producer contracts and existing runtime/hash closures are unchanged. Unique disposable trees respect existing approved roots; live ledgers/output evidence remain preserved. SDXL service-concurrency evidence binds B3 run identity, so the explicit confirmed step generates fresh service evidence before the accepted keyed qualifier. Knowledge's embedding placeholder cannot start a production service: one real TLS embedding probe validates through OpenAIEmbeddingClient and binds endpoint evidence before knowledge starts. No historical bytes are rebound. Lease files expose locks, not a read-only holder API; the report records this limitation. Existing Qwen cache/temp roots remain project-local and unchanged.

[The resumed task](tasks/archive/closed-20261231/R2_P6_B3_LAUNCHER_TASK.md#attempt-1-resumed) contains the audit, checks, cleanup and manifest. Local selected API signatures/types were inspected; no dependency/network/model work was performed. Self-review covers configured values, partial launch ownership, failure cleanup, credential containment, redacted typed reports and portable graceful stop. Durable admission is distinct from execution overlap and image acceptance. Independent reviews/live qualification are not claimed.

## 2026-10-02 C2 Attempt 1: missing-object placement (user decision 123)

An `add_missing_object` proposal in the observation-first audit now gets one `PLACEMENT_REFINE_V07` Qwen call per object, with at most `placement_planning.max_schema_repairs` repairs from the shared `max_extra_vlm_calls`. The application validates counts, negation, size, kept objects, relation geometry, occlusion and scale. An accepted footprint becomes an `add` edit with `placement` regions; an `on`/`in` host becomes a SAM `existing` parent that locates the object but is never edit support. Every failure is review with a `placement_*` reason code, which also reaches the gate outcome. No new module was added, so no qualification-harness hash manifest changed shape; the changed modules still change those scopes' implementation hashes. Decisions not fixed by the user: an absent `placement_planning` block means disabled; `dev.yaml` and `linux-h200.yaml` stay without the block because recorded R1 manifests bind their full settings hash; only the two example profiles declare it; policy stays `review_required`; the host of `on`/`in` is the only kept object a footprint may touch. CPU tests use labeled Qwen and SAM doubles; no live placement quality is claimed. Details, configuration audit and open questions are in the [task file](tasks/archive/closed-20261231/R2_C2_MISSING_OBJECT_PLACEMENT_TASK.md). Attempt 2 (pending review) replaces V07 with `PLACEMENT_REFINE_V08`, binds the target, total, relation and anchor to the trusted text, makes the key required and enables it in `dev.yaml`; its record is in the same task file. **Accepted at Attempt 9 (2026-10-03)** after tier 3 (Opus, 4 attempts) and tier 4 (Astra 3, Fable 2): the count is established only by a closed grammar over the whole requirement (NFKC + casefold, one cardinal, the certified proposal noun phrase, closed location tails); group identity keeps possessive and demonstrative determiners; number variants, including `-ies`/`-ves` and a closed irregular-plural list, never bind one count twice. Residuals pending user review are listed in `tasks/STATUS.md`.

## 2026-10-02 D7b Attempt 2: complete uncertain-create replay

The PM's merged Sol/Sonnet findings are fixed in one uncommitted frontend candidate. Region creation retains the original asset ID, body, asset ETag and UUID through ambiguous failures and replays without a head lookup; any edit, explicit new attempt, success or known definitive 4xx refusal clears it. Pin reads own an AbortController and stop on replacement/unmount; member edits invalidate displayed pins. Ten backend-confirmed refusal codes have fixed confidential guidance, unknown 404s use sanitized generic text, and whitespace-only fields show errors. Both reviewers' probes are tracked regressions; old probe files are superseded (`not_run`). Base browser-containment test bytes are restored; its junction-writing tests are `not_run` locally for PM main integration. No configuration or protected backend change. Serial eslint/tsc/build passed, Vitest 128 passed, E2E 6/6 passed once, six focused copied-source mutants killed. Playwright teardown again awaited preview termination; stopping the run-owned Node PID 20868 allowed exit 0. Local mocks do not qualify live integration. Audit and next-agent gates are in [Attempt 2](tasks/archive/closed-20261231/R2_D7_KNOWLEDGE_MUTATIONS_TASK.md#attempt-2-d7b).

## 2026-10-02: B3 TLS qualifier Attempt 6 accepted (decoded scan, one deadline, owned closure)

Claude Opus 5.5 (`opus-implementer-high`, tier 3, attempt 2 of 4) fixed the PM-merged list:
three reproduced findings from the GPT-6.1 Sol review of Attempt 5, and three P3s from Opus.
- **Decoded scan.**
  - The credential scan now runs over every decoded JSON key and string value of a keyed
    success body, so escaped spellings of the key are refused before any client decodes them.
  - The decode errors in `_call_edit` are raised after the handler finishes, so they carry no
    cause or context.
- **Charset.** A 2xx charset other than `utf-8` is refused.
- **Total deadline.**
  - `_owned_https_transport` requires a validated `total_timeout_seconds`. It comes from
    existing settings: `request_timeout_seconds` for edits, and the service-info
    `timeout_seconds` (the runner's teardown budget). No new operator setting was added.
  - `_open_connection` replaces `socket.create_connection`, which gave each resolved address
    the full timeout. The write loop is owned by the transport.
  - The interim-response bound of 8 is safety-bound.
- **Closure.** Owned sockets and streams close in `finally`, and cancellation still propagates.
- **Rejected:** `Connection: close`, because it breaks the capacity-one 429 behaviour.
  Fail-fast on permanent readiness refusals was not implemented (optional).

Evidence:
- Author:
  - the 4 focused files gave 371 passed; the 1 failure was an expected behaviour change, and
    that test was updated;
  - 10/10 targeted mutants are killed;
  - flake8, ruff and mypy pass.
- Fresh GPT-6.1 Sol review: READY. Nine files (including the keyless, capacity-one and loopback
  suites) gave 750 passed and 1 skipped; 2 own mutants were killed.
- Fresh Opus 5.5 review: READY, with 21 probes and 3 own mutants, all killed.
- Residuals (non-blocking notes):
  - the content-type check is not ASCII-only (`re.ASCII`);
  - the decoded scan of a hostile body close to the 24 MiB limit can run for seconds after the
    deadline;
  - name lookup is unbounded (loopback IP literals only);
  - one reasoned garbage-collection window on cancellation.
- Not run: Linux execution, and GPU, provider or cloud calls.
- The DEBUG refusal is user-confirmed (decision 113).

## 2026-10-01: B3 TLS qualifier Attempt 5 (own the keyed wire and the whole body)

Claude Opus 5.5 (`opus-implementer-high`, tier 3 Attempt 1 of 3, effort high) closed the two
GPT-6.1 Sol P1 findings on Attempt 4. Decisions and reasons:

- **Body errors (Sol P1-1).** The boundary caught protocol errors only while the head was
  returned; body chunks were parsed later, and `h11` quotes an illegal chunk-size line in its
  error. The boundary now reads every body inside `handle_request` (error bodies up to 64 KiB,
  SDK success bodies up to the binding's `max_response_bytes`, service-info up to its 4 MiB
  protocol bound) and reduces any head, body, close or timeout failure to a fixed category
  raised after the handler has finished. A success body must be identity-encoded strict UTF-8
  without NUL and carry no spelling of the key; both clients now send
  `Accept-Encoding: identity`, and the head allowlist accepts only `identity`.
- **Logging race (Sol P1-2).** A read-only check before a request cannot protect a pool library
  that decides to trace when each operation starts. Keyed requests now use an owned HTTP/1.1
  transport over `socket`, `ssl` (the binding's verifying CA context) and the pure `h11` parser,
  which logs nothing, so the guarantee holds for the whole keyed operation without touching
  process-wide logging. Keyless normal-mode clients keep the pool libraries. Rejected:
  per-request re-checks (same race), logger holds or filters (the rejected Attempt 3 state), a
  child process per keyed operation (lifecycle cost for no extra guarantee).
- **DEBUG refusal kept** as the PM's provisional operator policy (pending user review); its
  message now says it is policy, and confidentiality no longer depends on it.
- **Dependency.** `h11==0.16.0` is now a direct pin in `requirements.txt` (the version already
  locked and installed through httpcore); no installation was needed.
- **Behaviour changes.** Wrong-CA and connection failures of keyed requests carry fixed texts
  (`CERTIFICATE_VERIFY_FAILED` is kept in the TLS text); the SDK client asks for identity bodies;
  a compressed or non-UTF-8 success body is refused; keyed requests open one TLS connection each.
- **Intermittent focused failure** (`test_tls_runner_publishes_fresh_report_consumed_by_another_run`
  in the Sol A4 run): see the task file Attempt 5 section for the evidence and conclusion.

Results, commands, mutants and the configuration audit are in
[the task file](tasks/archive/closed-20261231/R2_B3_TLS_QUALIFIER_TASK.md) (Attempt 5). Evidence classes: unit and
mock_contract with real loopback TLS listeners and backend doubles only; no GPU, model or
provider call. Formulas: the v6/v3 and v7/v4 definitions compare identical (25/25).

## 2026-10-01: B3 TLS qualifier Attempt 4 (sanitise at the data boundary)

Claude Sonnet 5.5 (`sonnet-implementer-high`, tier 2 Attempt 4, effort high) closed the GPT-6.1
Sol NOT READY review of Attempt 3 (two P1, one P2). Decisions and reasons:

- **No process-global logging control.** The Attempt 3 record factory, WARNING holds, SDK
  response hook and per-record redaction were bypassed (factory replaced during a scope, a late
  child DEBUG logger, structured `extra`) and they damaged unrelated logging. A program that does
  not own the process cannot police what third-party code logs. All of it is removed; the module
  only reads logging state (AST test). Rejected alternative: patching each bypass, because each
  patch keeps process-global mutation.
- **Boundary transport.** The listener's answer is untrusted text. Both HTTP clients now sit on a
  `BaseTransport` wrapper that forwards only an allowlisted head (a plain-identifier
  `x-request-id`, else `unrecognized-request-id`), refuses redirects and malformed heads with
  fixed errors raised outside `except` blocks (no credential-bearing cause or context), gives the
  SDK a fixed error body with an allowlisted code and makes a non-2xx service-info a fixed
  refusal. The verifying TLS context belongs on the inner transport (a client built over an
  explicit transport ignores its own `verify`).
- **Typed projection.** The qualifier persists no raw `service-info`. `project_service_info`
  rebuilds it from exact key sets and kinds that a test compares with the service's real
  dataclasses and snapshots; free-text fields are typed then dropped; any document carrying the
  key as a literal, reversed, percent, hex or base64 copy is refused. Report fields and the
  failure record are re-typed and scanned before they are written. Consequence: reports lose
  `lifecycle.ownership`, `resource_envelope`, `exit_reason` and worker `ownership` text.
- **Beyond the PM direction, reversible.** `httpcore`/`httpcore2` log the raw response head at
  DEBUG below any wrapper (confirmed experimentally) and the project does not control that
  logger. A keyed run therefore refuses to send, and the runner refuses to start, while such a
  logger would emit DEBUG (a root logger at DEBUG trips it). Rejected alternatives: forcing the
  loggers' level (the removed global mutation) and ignoring the residual (a credential
  disclosure path). The PM may drop the refusal and document the residual instead.
- **Claims corrected.** The Attempt 3 statement that every record is protected is withdrawn in
  the task audit and in deployment section 10; the docs now say what is enforced (data reaching
  the loggers above the transport is sanitised; the pool library's DEBUG tracing is refused, not
  controlled).
- **Behaviour change.** A non-2xx service-info raises `httpx.TransportError` with a fixed message
  (was `httpx.HTTPStatusError`); the readiness loop still retries.

Results (CPU unit and mock_contract only, real loopback TLS with backend doubles): 836 focused
tests pass (one existing Windows symlink-privilege skip); Ruff, format and win32 mypy pass; 25
normal formula definitions are identical to base; 31 new mutants killed with passing controls;
the reviewers' mutant runners were rerun (16 + 3 killed; the Opus A2 broad replay killed 22 of 23 replayed mutants, N5 being the documented equivalent mutant, with N6 and N7 not_run because the PM stopped the replay).
The Sol A3 probes show their defects absent (eight fail with `AttributeError` because they call
the removed internals; three run through and show the defect absent). No evidence was rebound;
P3-A2-3 is unchanged. Research: N049; lesson recorded in `tasks/LESSONS_LEARNED.md`.

## 2026-10-01: B3 TLS qualifier Attempt 3 review remediation

Claude Sonnet 5.5 (`sonnet-implementer-high`, tier 2 Attempt 3, effort high) closed the
PM-adjudicated Attempt 2 re-review findings. Decisions and reasons:

- **Reflected credentials in logs.** The pinned `openai` 3.13.0 client logs the response
  `x-request-id` at DEBUG and `httpcore2` traces response headers, so a verified loopback
  endpoint that reflects the token could place it in a log record. Redaction at the values the
  qualifier stores was not enough. Four layers now apply: a response hook for SDK responses, a
  reference-counted record-factory redaction, SDK and transport loggers held at WARNING for the
  extent of a request (this also covers an encoded copy), and recursive service-info redaction.
  Rejected alternative: only raising the logger levels, because a handler attached to a specific
  logger or a foreign factory change would then reopen the leak; only the factory, because an
  encoded copy of the value cannot be recognized. Each layer has its own disabling test.
- **Evidence mode.** A normal external correction profile has no managed listener and never loads
  the sibling report, so it accepted unchanged B3 evidence. The mode is now a field of the
  digest-bound evidence (`loopback_test_security_schema`, set only by the B3 runner). Rejected
  alternative: checking the sibling report only, because a missing report would hide B3
  provenance. Consequence: B3 evidence produced before this change lacks the field and is
  refused by a B3 consumer; it is stale anyway because the qualifier source changed.
- **CA identity.** The unique DER set of the bundle must equal the loaded trust anchors, so a
  repeated valid CA is accepted and omitted anchors, CA:FALSE entries, added certificates and
  malformed PEM remain refused.
- **Batch outcomes.** Service-info `outcome` values pass a fixed allowlist (`completed`,
  `failed`, `cleanup_failed` and `LocalEditorError` codes); anything else is recorded as
  `unrecognized_batch_outcome`.
- **Self-referential listener checks.** The recorded producer listener of a B3 external consumer
  is bound by the evidence digest and supplies its own service identity. The budget check and
  the `managed_local` check each have a rehashed-tamper composition test; `managed_local` is a
  defense-in-depth layer that the budget-only test did not kill.

Rows 1-16 of the Attempt 3 audit in `tasks/archive/closed-20261231/R2_B3_TLS_QUALIFIER_TASK.md` classify every retained
literal. Results (CPU unit and mock_contract only, loopback TLS with backend doubles): 698 focused tests pass (one existing Windows symlink-privilege skip);
Ruff, format and win32 mypy pass; 25 normal formula definitions are identical to base; the new
mutants and the reviewers' mutants have no survivors except the two Opus-documented equivalent
mutants (N5, N7). Probes that asserted the old defects now fail as expected (the reviewers' defect probes now fail as expected).
No evidence was rebound; P3-A2-3 is unchanged. The PM's canonical full suite after integration
remains the acceptance gate. Existing implementation-bound served, FLUX HTTP, Qwen HTTP and
dependent registry evidence stays stale until requalified. Research: N049.

## 2026-10-01: B3 TLS qualifier Attempt 2 review remediation

PM decision (agent-reviewed, conservative choice): wire external B3 correction consumers,
retaining the original consumer claims. `correction_production_from_settings` preflights
all declared Images Edit routes. `external_openai_services` loads the evidence-bound
sibling TLS report even without a local managed listener; its strict recorded listener
supplies authorized service ID/settings, while the consumer supplies route, endpoint,
key and CA. Both identity roles, source/runtime, budget and served configuration are
checked. No producer private file is loaded or ownership implied. Capacity-one diagnostic
preflight does not remove the existing candidate-policy restriction.

SDK error codes are allowlisted before exceptions/artifacts retain them; unknown values
become `unrecognized_error_code`. Single/concurrent regressions inspect actual failures,
DEBUG logs and rendered exception chains. B3 failure schema follows the selected TLS kind.
CA inventory count must equal the PEM certificate count, refusing CA:FALSE additions;
DER order/wrapping semantics remain. Both role CA fields are honestly documented as the
qualifier binding's selected trust bundle, checked against the served chain by the live
handshake. The key grammar is protocol-bound. Listener preflight/teardown uses bind_host,
including ::1; tracked tests cover actual IPv6 sockets and runner wiring.

SDK wrong-CA, tampered-plan and plaintext service-info regressions close M6/M8/M10.
The reviewers' unchanged disclosure/CA probes assert obsolete defects, so their failures
after remediation are recorded explicitly, not called a passing probe suite. The Opus
managed-listener probe remains structurally true but no longer proves skipped validation.
Results are recorded in `tasks/archive/closed-20261231/R2_B3_TLS_QUALIFIER_TASK.md` and fresh `.tmp/a2-*` outputs.
Ruff/format pass across src/tests; win32 mypy passes in 150 source files. All 25 reviewed
normal formula/scope definitions still compare identical to base. No evidence rebinding.
PM's canonical post-integration full suite is the acceptance gate; no worktree environment
repair, install, full suite, model/GPU/provider/network call or Git delivery is performed.

## 2026-10-02: R2 planner binding accepted after Attempt 3

Attempt 2 (GPT-6.1 Sol) fixed two problems: service rebuilds lost the payload-version provenance, and duplicate entity mentions collapsed into one binding. Ambiguous explicit endpoints now refuse before deduplication with `planner_binding_ambiguous`.

Attempt 3 (Sonnet 5.5) fixed the WP13 scorer:
- every v3 row gets inference and graph validation, with or without item evidence;
- when a reply span contains an entity, only the gold participants inside the span count.

**PM decision (2026-10-02, conservative, pending user review):** the ledger keeps refusing explicit endpoints outside a span that contains an entity. A relation such as `on the table` with gold `[cup, table]` is therefore inexpressible and scores `unscorable`, as on legacy rows. Ten frozen-gold relation items move from `failed` to `unscorable`, so P5 must report `unscorable_bindings` separately. The open user question is whether the ledger should accept such a superset.

Reviews:
- Attempt 3 has two READY delta reviews (fresh GPT-6.1 Sol and Sonnet 5.5).
- Sonnet's legacy differential over 182 variants shows no change for legacy rows.
- Residual P3s:
  - two scorer guard tests: an identical-span scoring gate and non-dependent kinds;
  - in-word substring ambiguity (`hat` in `that`). P5 measures its rate.

No live, quality or score-gain claim is made.

## 2026-10-01: R2 planner binding design (Attempt 1)

The approved extension uses zero-based requirement-array indexes scoped to one immutable reply, not model-owned durable IDs. Cross-segment bindings are refused for this revision. Optional ledger evidence distinguishes explicit binding agreement from absent span inference; absent metadata is omitted so v2 ledger dumps/hashes retain their old shape. Contradictory duplicates and inference conflicts block the ledger rather than reattaching an attribute. Gemini uses the same local validator. Configuration budgets stay unchanged; CPU contract evidence makes no planner-quality claim. See the [task plan and impact](tasks/archive/closed-20261231/R2_PLANNER_BINDING_TASK.md#plan-attempt-1).

V3 ledgers also retain `planner_payload_version`, so the normalized scorer can distinguish an omitted binding in an expressive v3 reply from historical v2 unscorable structure. Missing same-segment entity bindings now fail v3 scoring; unsupported cross-segment/non-entity scopes remain unscorable. Diagnostic tests now answer the advertised v3 schema, while dedicated v2 tests preserve historical parsing. Current frozen fixture byte hashes are pinned without edits: tuning `79267aa77ecaa10b37d693f6bcd8931f9d09482bda2bca4717e94302b36ff0ea`, held-out `2813e95fd95e2974b2e01b88220e32fd7f9ab5120e17a4fd03ecaa891cd05aef`.

Mutation evidence: two preliminary runs exposed masked durable/scorer target checks and an ambiguous harness anchor. Tracked standalone negative controls now isolate those guards; Attempt 1 reported a 41/41 copied-source mutant run, but its result artifact was lost and that claim is not relied on; Attempt 2 regenerated a 10-mutant set and Attempt 3 adds targeted scorer mutants (`.tmp/pb-a3/`). Compact request text bounds grew by 676 UTF-8 bytes relative to base V09; this does not qualify actual tokenizer/chat framing or repair-history capacity. [N044](docs/note/N044-wp13-phase-c-atomic-decomposition.md), the [contract](contracts/REQUIREMENT_PLANNER.md) and the task's stale inventory distinguish the new CPU capability from historical live evidence.

## 2026-09-29: quota-conscious durable P3 handoff

The user requested a checkpoint for the next agent/model. PM created `tasks/archive/closed-20261231/HANDOFF_20260929_P3_CHECKPOINT.md` and linked it from the authoritative snapshot, status and plan. Freshly inspected Qwen QA report and B3 author-task hashes match the final documentation-only corrections. Qwen is READY only for CPU/source integration; B3 has author evidence but no independent security verdict. Both runtime candidates remain uncommitted in separate worktrees; main/origin at inspection was `444aa4a`. The handoff preserves local recovery paths, pending PM briefs, reference/TLS/evidence limitations, the shared read-only environment, opaque credential use and the exact next work order. No runtime settings changed and no inference, dependency installation or tests were repeated for this documentation task.

## 2026-09-28: durable environment/secret clarification and skill discovery

AGENTS.md and CLAUDE.md now explicitly preserve the user's shared read-only project environment choice and distinguish opaque runtime credential use from agent inspection. Dummy loopback-test credentials are not real provider credentials or extra call authorization. Both rule files remain identical. PM also corrected a discovery mistake: the repository's `config-audit` and `handoff-report` skills exist on disk even though they are not in the host catalog. Both were read completely and active implementers were directed to read them before further edits; briefs record this timing honestly. Existing pre-edit Configuration impact was already completed, but final audits must still satisfy the skill checklist. This PM change is documentation-only with no runtime configuration impact.

## 2026-09-28: user selects explicit B3 test-credential mode

Luna's prerequisite inventory confirmed that temporary B3 keys cannot use the ordinary direct canonical `.secrets` path, while moving the whole service project root can invalidate managed-path qualification hashes. PM verified those source boundaries and asked the user; the user selected a narrowly scoped loopback test mode with security QA. The detailed task preserves logical direct-child names and strict loading, adds an explicit isolated credential context for dummy test material, and leaves production credentials/model roots unchanged. A separate user clarification confirms real credentials remain usable by project Python without exposing contents; it grants no extra paid-call budget. Qwen continues independently; PM integrates and verifies both before GPU source freeze. N048 and its index distinguish this approved design from pending implementation/tests.

## 2026-09-28: shared dependencies and parallel prerequisite inventory

The user explicitly chose reuse of the canonical project `.venv` to avoid duplicate installations. Worktrees retain isolated code/temp/cache and assert selected-source imports; the shared environment is read-only. This grants no package download or external-network permission. Sol/high implements the approved Qwen early preflight in its own branch while Luna/medium maps B3/WP8 prerequisites, without runtime edits. In particular, decision 96 requires temporary B3 credentials while the current secret loader validates direct `.secrets` children; the inventory must resolve that boundary before any live run, not bypass it. This PM update changes no runtime setting; Configuration impact/audit: none (orchestration documentation only).

## 2026-09-28: R2 FLUX Attempt 3 integrated after independent QA

Final PM local gate: **5,055 passed, 28 skipped, one upstream Starlette/AnyIO deprecation warning in 619.94 s; coverage 87.64%**. The separate 85% coverage threshold check and synchronized-rule check also passed; no Python process remained. `tasks/archive/closed-20261231/R2_PM_FLUX_INTEGRATION_REPORT.md` records exact commands, source identities, skip categories and unrun gates. The "running" statement below records the earlier checkpoint.

Independent QA2 found that the reference projection kept requirement strings but omitted their reviewed edit associations, and that a valid low Images Edit character cap could reject a token-fitting prompt after one-shot authorization. The reference compiler now renders linked requirement text and optional markers inside each edit's change line. Candidate review, selected-route registration/import and predispatch check the exact compiled prompt's Python character length against the existing validated route `max_prompt_characters`, alongside the approved tokenizer count. Global preservation, ordered reference transfer restrictions, V06 reference preflight and the final adapter cap remain unchanged. No model, provider, artifact, threshold, endpoint, retry or lifecycle setting changed.

Fresh GPT-6 Sol/high QA3 accepted the exact candidate: 35 focused tests plus five closure/adapter checks passed; two copied-source mutations killed the reference-link omission and both early-cap variants; four independent no-mask parity cases passed. The configuration audit is in `tasks/archive/closed-20261231/R2_FLUX_ATTEMPT3_TASK.md`. PM applied the accepted patch after checking that main's runtime/test/config baseline had not drifted, then verified all six source/test hashes matched the review. A small PM-owned test-only change persists native/no-mask A/B parity for one/two references and ordinary/literal text; QA3 reviewed that diff separately. PM's budget test file passed 29 tests; repository Ruff/format (355 files), Flake8 and strict mypy (148 source files) passed. The canonical full suite is running; GPU/served and visual qualification remain unrun and historical evidence stays stale. Shared dependencies remain read-only, with isolated code/temp/cache and asserted import origins.

## 2026-09-28: PM-owned decisions and isolated-worktree continuation plan

The user requested that Codex PM understand and direct every agent task, place agents in separate worktrees, and integrate their reviewed changes. The [continuation plan](tasks/archive/closed-20261231/R2_PM_WORKTREE_DELIVERY_PLAN.md) avoids losing the uncommitted FLUX Attempt 2 when branching from HEAD, separates worktree-local CPU environments from the canonical GPU integration host, and batches known hash-affecting changes before requalification. The user then confirmed Qwen-Image token preflight in the same batch and Codex PM review/registration of another agent's WP10 packet after independent QA, truthfully recorded as agent-reviewed. This explicitly replaces the earlier Claude-or-user-only restriction. This turn remains documentation-only. GitHub Actions remains unavailable by user confirmation; local Windows verification and unrun Linux CI will be reported separately.

## 2026-09-28: Decision-76/78 Attempt 6 stored review revalidation

QA5 showed that digest/index consistency did not validate a stored bundle's actual plan or ledger. Under decision 94, registry resolution explicitly decodes nested SkipValidation fields and runs the same CorrectionReviewBundle validation as the gate. The registry recomputes the canonical plan hash and derives kinds from the validated ledger; v1/upgraded and needs_review coverage remain non-executable. The existing operator request context is passed into pre-registration resolution. No profile changes or approval fabrication are involved. REVIEWED_PLAN artifacts contain a later authorization receipt, not an independent plan document; the actual persisted plans are in the bundle and authorization replay. Tests and final evidence are recorded in Attempt 6 of the task.

Complete bundle validation exposed incomplete test fixtures: actual global/placement policy and accepted reference scopes now accompany their synthetic stored plans, and an unresolved-applicability fixture asserts the gate's existing refusal. The first full run's three reference-geometry failures were fixture-context omissions; the repaired affected slice passed 60 tests before the final full rerun. Runtime gate semantics, the authority class and prior QA guards were not weakened. Mutation evidence distinguishes precise-diagnostic failures under redundant checks from the extra plan-binding mutant's unintended authority acceptance; see the task for exact counts and final gates.

Final full CPU result: **4819 passed, 28 skipped, 1 warning in 421.55s**. Repository-wide Ruff check/format passed on an explicit 337-file list after root-directory formatter discovery crashed; configured mypy passed 145 files. An unchanged capacity-one qualification test failed in the second full run, passed three isolated reproductions and the final run; its possible timing race remains unconfirmed and was not repaired here. WP10 still refuses stale configuration; all stale inventories are unchanged. No STATUS edit, Git delivery, live inference or evidence rebinding occurred.

## 2026-09-28: Decision-76/78 Attempt 3 QA2 repairs

QA2 found that two kind fields in one visual context could be changed together, a v1 decode could overwrite a present v2-only kind field, and an upgraded ledger could be relabelled trusted. Visual context validation and verification construction now require the authorization's separately validated, canonical-hash-bound reviewed plan. The two correction routes and WP10 requalification script pass that plan. Legacy decoders reject fields outside their v1 schemas; an upgraded ledger is always review-only, and audit/gate/reconciliation repeat that guard at their decision boundaries. No evidence was rebound or changed. The stored WP10 v1 authorization still decodes through the marked upgrade and `_verification_inputs` reconstructs eight CPU-side inputs, including the reviewed plan. The 36 planning, 15 review-bundle and 15 v1 authorization blobs under `runs/corrections/` are historical; see the Attempt 3 inventory and gates in [the task](tasks/archive/closed-20261231/R2_D76_AUDIT_FIXES_TASK.md).

Planner and gate test constructors now use the deployed one-unit threshold. The original WP9 natural-language sentence is retained in a separate test that proves its uncovered connective words require review; the shorter synthetic prompt remains in full-run test doubles so they can reach downstream audit and provider-manifest assertions. This is a test-fixture decision, not a deployment change.

Final CPU acceptance: 4,793 passed, 28 skipped and one existing deprecation warning. Ruff check/format and configured mypy pass; four final copied-source mutants were killed. One interim full run exposed a synthetic WP12 VLM ledger without the new upgrade marker; its test double now includes `None` and the whole file passed before the final full run. No GPU/cloud, visual-quality or performance evidence was collected.

## 2026-09-27: WP12-B2f Attempt 4 (Astra 2)

**PM decision pending user review:** retire definitions-only exemptions after QA3 disproved Attempt 3's allowlist with a local class-creation hook. Blacklist patches, origin/allowlist checks and recursive class syntax checks each missed implicit execution. The active exclusion table was already empty; retaining the broken checker would falsely suggest future exclusions were safe. Full entry-root closure equality now replaces it, including conditional imports without guard exemptions. Narrow future scopes by restructuring imports.

Only the scope test and B2f documentation change. Historical `WITHDRAWN_B2F_EXCLUSIONS` is a 16-name membership fixture; category/importer/reason machinery and all definition-safety functions/constants are removed. Each manifest is compared with the closure of its explicit qualification entry root plus `__init__`, independently of its current members. Four missing-entry and four existing-but-unreachable-entry mutations exercise the actual equality regression on copies. Focused result: **47 passed in 44.80s**. The first run exposed an assertion-message inspection error under pytest rewriting; the harness now checks the explicit missing/extra diagnostic. The prematurely started full run was interrupted and restarted after the focused suite passed.

Before/after snapshots prove all four ordered manifests and digests identical (134/134/136/137 files), preserving the QA3-confirmed 13 newly stale reports. No runtime source, evidence or profile binding is edited. Full suite: **4766 passed, 28 skipped, 1 warning in 420.49s (0:07:00)**; Ruff check/format, source-backed mypy and scoped diff checks pass. P1 is **FIXED** by retirement; independent review and live qualification remain pending. No tracked references to the obsolete ignored mutation script/results were found, but automatic approval review blocked their deletion; they remain historical artifacts and do not participate in the new tests. See [retirement note](docs/note/WP12-B2f-definitions-allowlist.md) and [Attempt 4 audit/handoff](tasks/archive/closed-20261231/R2_WP12_B2F_TASK.md) for commands/results. No install, network, GPU, commit, push, stash or evidence rebinding occurred.

## 2026-09-27: WP12-B2f Attempt 3 (Astra 1)

PM decision pending user review: the definitions-only gate now uses an explicit statement/expression allowlist. The literal constants-or-names rule applies to postponed annotations too; class-local execution and called defaults cannot pass. All 16 former exclusions fail this policy and are moved into each top evidence scope, along with 13 newly reachable dependencies. No operational setting or evidence binding changes. See the [policy and per-module reasons](docs/note/WP12-B2f-definitions-allowlist.md) and [task audit/handoff](tasks/archive/closed-20261231/R2_WP12_B2F_TASK.md). Focused tests: 116 passed; copied-source mutation proof: 8/8 killed. The Qwen base 1536, base 2048 and service 1536 reports become stale in addition to the previous ten HTTP/served reports because the Qwen manifest file is itself hashed by those scopes. Composition refuses the stale routes; binding digests still match (zero mismatches). Full suite: **4835 passed, 28 skipped, 1 warning in 420.70s (0:07:00)**; Ruff/format, flake8, mypy and scoped diff checks pass. GPU requalification, independent QA and Git delivery remain outside this attempt.

## 2026-09-25: R2 WP7 external Images Edit routes in durable correction

Delegated Opus 5.5 implementer (high effort); not committed, independent QA pending. Task record: [R2 WP7](tasks/archive/closed-20261231/R2_WP7_EXTERNAL_IMAGES_EDIT_TASK.md). Research: [N030](docs/note/N030-openai-compatible-runtime-protocols.md) (facts unchanged) and [N034](docs/note/N034-external-images-edit-data-boundary.md) (status line added). Evidence: `unit` and `mock_contract` only; live qualification `not_run`.

- **Implemented user decisions (approved 2026-09-25):**
  - Required `editor.openai_images.data_boundary` (`self_hosted | third_party`). `EditorSettings.route_data_boundary` / `route_uses_cloud_boundary` replace the three protocol-set checks in `correction_production.py` (registration and import) and `correction_review_operator.py`. Gemini is `third_party` by invariant and `project_editor_v1` is `project_operated`.
  - A real `OpenAIImagesCorrectionRouteExecutor` (`openai_images_correction_route.py`), modelled on the Gemini executor. The protocol refusal is removed only for this executor, and `candidate_coordinator.py` accepts the protocol.
  - A per-route extension allowlist (`extension_fields`, only `seed`), which must also appear in the evidence's `extension_fields_tested`. `openai_images_seed_not_allowed` replaces `openai_images_seed_unsupported`.
  - `mask_encoding` (`openai_alpha | binary | none`), bound to the evidence and its mask transport.
- **Decisions not specified by the brief:**
  - At most one enabled `openai_images_edit` route per profile, because the schema has a single `editor.openai_images` endpoint block. `openai_images_for_route` is the seam for a later per-route map. Rejected alternative: a per-route endpoint map now, which would widen the schema beyond WP7's need.
  - `runtime_id` and `runtime_revision` are required endpoint fields and part of the evidence identity, because the brief requires exact runtime identity and the evidence had no runtime field.
  - The evidence revision moves to `openai_images_edit_probe_v2` (adds `runtime_id`, `mask_encoding` and `extension_fields_tested`). v1 is not accepted; no real v1 evidence exists.
  - Every HTTP status and every ambiguous transport failure maps to FAILED or TIMED_OUT. The coordinator therefore ends the job in review as `candidate_outcome_not_retry_safe`: a remote edit may already have run, so the project never retries it. Precise codes: 400 `request_rejected`, 413 `request_too_large`, 422 `request_unprocessable`, 429 `rate_limited`, 5xx `server_error`, other `http_error`, no status `request_failed`, timeout `timeout_ambiguous` (all prefixed `openai_images_`).
  - A `binary` or `openai_alpha` route requires a single-channel project mask (mode L or 1). An RGB mask is `openai_images_input_invalid` rather than being converted.
  - The converted mask, not the project mask, counts toward the per-image and total byte budgets.
  - `CorrectionEditorRoute.verify_with_diagnostic_support` (default `False`) lets the new executor verify against the diagnostic support mask, as Gemini does, because a remote mask is never certified.
  - `allow_cloud` for `third_party` is enforced by correction composition (like Gemini) and again by the executor. The standalone adapter factories do not check policy.
  - Both new example routes are `evaluation_only: true`, `production_eligible: false`: the runtimes are pre-release pins and no live qualification exists.
  - SGLang Qwen-Image-2.1 advertises zero extra references (N030: cap unconfirmed). The /32 geometry rule is not preflighted (open question).
- **Evidence-hash consequence:** `config.py`, `correction_production.py`, `correction_composition.py` and `candidate_coordinator.py` are in the FLUX HTTP and Qwen HTTP hash scopes. The reports current at `HEAD` are now stale: `runs/r2-wp4-flux-http-{dev,eval,reference}-v2/flux2-http-qualification.json` and `runs/r2-wp4-qwen-http-{dev-v2,reference-v3}/qwen21-http-qualification.json`. The R2 plan defers re-qualification to WP12; no GPU run was made.
- **Tests:** `tests/support/images_edit_mocks.py` provides loopback-only test doubles. New suites: `test_images_edit_mock_contracts.py`, `test_openai_images_route_fields.py`, `test_openai_images_correction_route.py`, `test_openai_images_data_boundary.py` and `test_images_edit_mock_isolation.py`. Existing suites were updated for the v2 evidence and new fields.
- **Not changed:** `editor_contracts.py` and `edit_compiler.py`, which are hash-scoped. Adding `strength` would need a contract field there, so it is an open question.

### Follow-up: QA fixes and user answers (2026-09-25)

QA verdict APPROVE WITH FIXES. The user's answers of 2026-09-25 are applied below; the PM decision is marked. Research: [N030 addendum C](docs/note/N030-openai-compatible-runtime-protocols.md). Evidence is still `unit` and `mock_contract` only.

- **Production eligibility (user-confirmed):**
  - A `self_hosted` route may be `production_eligible` only with bound evidence whose `qualification_kind` is `live_endpoint` and `production_qualified` is `true`.
  - Load-time validation cannot read evidence. The profile therefore declares `production_qualification: none | live_endpoint`, which must equal the evidence, the same pattern as `mask_encoding`.
  - The rule is enforced at load time (`EditorSettings.validate_openai_images_route_eligibility`), in `candidate_routes_from_runtime` and in the executor constructor.
- **Third-party routes are evaluation-only (user-confirmed invariant, 2026-09-25):**
  - The PM first proposed this. The user then confirmed it, like Gemini.
  - It is the named safety invariant `EVALUATION_ONLY_IMAGES_DATA_BOUNDARIES` in `config.py`. Configuration, the coordinator and the executor all read it, and each has a failure test.
  - An earlier boolean switch (`THIRD_PARTY_IMAGES_ROUTES_EVALUATION_ONLY`) was replaced, because a confirmed invariant does not need a relaxation toggle.
- **`allow_cloud` (user-confirmed):** `RuntimeSettings.require_cloud_policy_for_third_party_images` checks every enabled third-party `openai_images_edit` route at load time, with or without a correction section. It replaces the composition-only check.
- **Source geometry (user-confirmed):**
  - `source_size_multiple` is bound in evidence. The executor passes `SourceGeometryBounds` into its `CorrectionEditorRoute`, so the existing preflight refuses the source with `source_geometry_unsupported` before transport and the candidate policy moves on. The adapter repeats the check (`openai_images_source_geometry_unsupported`). Nothing is resized.
  - SGLang uses 32 (N030). The pinned vLLM-Omni pipeline derives its multiple from the VAE config, which is unconfirmed. A summary-level, untraced reading also shows it resizing condition images above 1024*1024 pixels. Its examples therefore use the conservative 32 and `max_input_pixels: 1048576`. The 1,048,576-pixel value comes from a WebFetch summary of the pinned pipeline, not from a traced source read. See the lessons-learned entry "Trace the argument type before claiming an upstream library limit": the same `1024 * 1024` pre-resize in the managed FLUX path did not apply to list inputs.
- **FLUX.2 [klein] 4B and 9B (user-confirmed support):**
  - `model_variant` is an explicit validated identity bound in evidence and never inferred from `model`.
  - A separate 9B example profile was chosen instead of a commented block, because every tracked profile is load-tested and a comment block can rot unnoticed.
  - Official sources (N030 addendum C): 4B is Apache-2.0; 9B is gated under the FLUX Non-Commercial License. The pinned vLLM-Omni `Flux2KleinPipeline` metadata does not distinguish them, so 9B support is inferred from source and not live-tested.
  - The 9B route requires `model_license_acknowledgement: flux-non-commercial-license` (`OPENAI_IMAGES_RESTRICTED_LICENSES`, artifact-bound). Whether a non-commercial variant may ever be production-eligible is left to the PM and user; the code does not forbid it.
- **`strength`:** deferred to R2 WP12 (user decision), because it needs a field in the hash-scoped `editor_contracts.py`.
- **QA P3 items:**
  - `assert images is not None` in `correction_production.py` became an explicit `CorrectionProductionError`.
  - New executor guard tests cover a gained mask or region guide, a capability change and exhausted transport capacity.
  - The mock's 401 body is listed in `UNCONFIRMED_ASSUMPTIONS`.
  - The SGLang example notes that it ignores `model` and that `runtime_revision` must be a full 40-character commit.
  - Executor revalidation was not moved: it already runs inside the transport-capacity gate immediately before the send.
- **Evidence revision:** `openai_images_edit_probe_v2` was extended in place with `data_boundary`, `model_variant`, `source_size_multiple`, `qualification_kind` and `production_qualified`. It is uncommitted and no real v2 evidence exists.
- **Evidence-hash consequence:** unchanged. The follow-up touched `config.py`, `correction_production.py` and `candidate_coordinator.py`, which were already in the stale set; the list above still holds.
- **Tests:** new `tests/unit/test_openai_images_production_and_geometry.py`; existing WP7 suites were extended.

### Final round: QA re-check fixes (2026-09-25)

- **9B production (user decision, `tasks/STATUS.md` item 13a, N034 decision 7):** the implemented behavior is kept. A self-hosted 9B route with `model_license_acknowledgement` and live-endpoint evidence may be production-eligible. A test pins it at every layer, and a 9B route without the acknowledgement fails to load. It supersedes, for this route type only, the older 2026-09-21 precedent in `tasks/STATUS.md` (section "paused Qwen-Image-2.1 planning addition", cited by the PM as line 605 and currently at line 609) that a non-commercially licensed route stays evaluation-only.
- **Reference geometry (decision):**
  - `SourceGeometryBounds` gains an optional `max_reference_pixels`, and `route_capability_preflight` adds the new route-local code `reference_geometry_unsupported`. `_may_advance` admits it next to `source_geometry_unsupported`.
  - The Images executor sets the bound to `max_input_pixels`. An oversized reference is therefore refused before transport and the next route runs. Previously the adapter refused it after the route committed, and the job ended `candidate_outcome_not_retry_safe`.
  - Managed routes pass `None` and are unchanged. `correction_pipeline.py` is in no evidence hash list. `candidate_coordinator.py` is in the FLUX/Qwen HTTP lists but was already in the stale cause set, so the stale list is unchanged.
  - Rejected alternative: reusing `source_geometry_unsupported` for references, which would mislabel the refused input.
- **Live qualification requires a full commit:** with `production_qualification: live_endpoint`, `runtime_revision` must match `(<label>:)?<40 lowercase hex>`.
- **N030 wording:** the 1 MP value is summary-level and untraced, not a confirmed threshold. The 1,048,576-pixel value comes from a WebFetch summary of the pinned pipeline, not from a traced source read. See the lessons-learned entry "Trace the argument type before claiming an upstream library limit": the same `1024 * 1024` pre-resize in the managed FLUX path did not apply to list inputs.
- **Test leak:** `tests/unit/test_gemini_multimodal_protocol_probe.py` created `runs/multimodal-probe-test-<uuid>/source.png`.
  - Three tests had setup code between creating the image and their `try`/`finally`, so a failure there leaked the directory.
  - Every test now uses a `make_probe_image` fixture (a context manager) that registers each directory before writing and removes it at teardown. A new test proves removal when the body raises.
  - The leaked directory held one 83-byte 16x12 PNG of the fixture colour (42, 71, 98), created at 21:02. All completed suite runs passed, so no test failed inside the uncovered setup code. The most likely cause is the full-suite run the implementer force-stopped during this session: an interpreter killed with `Stop-Process -Force` skips every `finally`, and no in-process cleanup can prevent that (inferred, not proven). The directory was deleted after this check.

## 2026-09-25: R2 sibling store generation races

Delegated Opus 5.5 implementer; follow-up to the R2 flaky timing tests after independent QA; not committed. Task record: [R2 flaky timing tests](tasks/archive/closed-20261231/R2_FLAKY_TIMING_TESTS_TASK.md), section "Follow-up: sibling store races".

- **Correction of the 2026-09-20 entry (decision):**
  - That entry says both stores "reject a lower generation than the process high-water". The comparison used the high-water read *at check time*, after the SQLite read. A commit recorded by another thread between the read and the check made a valid, older snapshot look like a rollback.
  - `CorrectionJobStore`, `GeminiCallLedger` and `KnowledgeStore` now capture the floor before the read starts and reject only `generation < floor`. The high-water mark is still raised with a maximum.
  - Why this is sound: a generation is recorded only after its commit (ledger and correction store) or after a read has observed it (knowledge store). Either way it is visible to any statement that starts later, so a read below the pre-read floor still proves a rollback.
  - Impact before the fix: the ledger could raise after `claim_transport_attempt` had durably marked an attempt `dispatch_started`. The Gemini editor then never dispatched, and the attempt was consumed and not retryable. The knowledge store poisoned the whole store instance permanently.
- **Known limitation (not fixed, pre-existing):** the check compares a counter, not a per-commit identity. If the file is restored to a snapshot whose generation is not below the floor, for example one generation back while a newer commit or read is still being recorded, and a later write reaches the lost generation number again, the lost commit is not detected. A per-commit token would close this; it was not implemented in this change. The limitation is stated in the docstrings of all three checks.
- **Editor strict xfail hardening:** `test_asgi_same_tick_deadline_rounding_is_not_an_invalid_request` now raises a dedicated test-local exception only for the exact 422 `invalid_request` response and passes it as `raises=`, so any other failure fails the test. It freezes only the running loop's `time`, not `BaseEventLoop.time` process-wide. `editor_service.py` is unchanged.

## 2026-09-25: R2 flaky timing tests

Delegated Opus 5.5 implementer; not committed. Task record: [R2 flaky timing tests](tasks/archive/closed-20261231/R2_FLAKY_TIMING_TESTS_TASK.md).

- **Store generation check (decision):**
  - `CorrectionJobStore` now captures the high-water generation before the meta read and rejects only a read below that floor.
  - Rejected alternative: holding `_generation_lock` across the SQLite read. It would serialize every store access across threads and would still compare a snapshot with a later commit.
  - Consequence: a rollback that races a concurrent commit is detected on the next read instead of the current one.
- **Editor deadline rounding (deviation):**
  - The root cause is in evidence-hashed `editor_service.py`, so it was not fixed, as the brief requires.
  - A strict-xfail test pins it instead. Changing the FLUX test's clock was rejected because it would hide a production defect.
  - Proposed fix: `min(remaining, end_to_end_deadline_seconds)` in `/v1/edit`. It was checked only in a scratch copy of the package under `.tmp/r2flaky/fixcheck`.
- **Evidence method:** scratch harnesses under `.tmp/r2flaky/` call the unchanged test functions repeatedly. They log store errors, wire error codes and coordinator outcomes through test doubles and can shift the event-loop clock origin. These are unit/mock-contract results, not live evidence.

## 2026-09-25: R2 WP6 editor capability table and switching recipe

Delegated Sonnet 5 implementer (low effort); documentation plus one CPU test, not committed. Task record: [R2 WP6](tasks/archive/closed-20261231/R2_WP6_CAPABILITY_TABLE_TASK.md).

- **Capability table (decision on sourcing):** every cell in the new `docs/editors.md` table was traced back to the exact bound evidence, not to prose that could describe a superseded report. For SDXL specifically, the currently bound base-capability report changed from WP2's to WP5's path between task records, and the currently bound concurrency report changed again from WP5's to WP4's path (WP4 re-qualified SDXL's service report because it touched shared `editor_service.py`). Reading the actual JSON at `runs/r2-wp5-sdxl-requal/qualification/sdxl-editor-qualification.json` and `runs/r2-wp4-sdxl-service/sdxl-editor-service-concurrency.json` directly (rather than trusting the last prose mention) confirmed the figures cited in `docs/editors.md`'s own "Worker startup and inference deadlines" section (8.2 s / 28.8 s, 7,254 MiB) are still the ones `configs/dev.yaml` binds today.
- **License gaps left open, not filled from outside knowledge:** the SDXL Inpainting 0.1 model's license and the exact Gemini API license/terms are not recorded in any project research note (`docs/note/N008-sprint4-editor-and-correction-planning.md` documents only the SDXL model card's technical content). The task's hard constraints forbid network calls, so these two cells report "not recorded in project evidence" rather than a value pulled from general knowledge. A future note should research and record them.
- **Row identity clarified:** the FLUX.2 Klein "ordered-reference evaluation route" is `configs/r1-private-flux-evaluation.example.yaml` (`reference_hard_limit: 3`), not `configs/flux2-klein-native-mask.example.yaml` (`reference_hard_limit: 0`, a plain non-reference evaluation route). The two are easy to conflate by name alone.
- **Test scope kept minimal:** the new negative test (`test_removing_an_ordered_route_fails_with_the_existing_message`) deletes only `editor.services.sdxl` from the dumped `dev.yaml` payload, because `RuntimeSettings.validate_correction_composition` checks `ordered_service_ids` against `editor.services` before any other cross-field check runs; deleting `local_services`/`technical_verification` entries too was unnecessary and would have made the test assert a less specific failure path.
- **Gate scope correction:** an initial `python -m mypy --strict src tests` run reported roughly 1,650 errors, all pre-existing and entirely outside `tests/` files unrelated to this change (`test_config.py`, `test_cli.py`, `test_embedding_server.py`, etc.) — confirmed by `git status --short` showing no `src/` change and the actual CI gate (`.github/workflows/*.yml` runs a bare `python -m mypy`, scoped by `pyproject.toml`'s `files = ["src/image_correction"]`) passing cleanly at 124 source files. Do not widen the mypy invocation beyond the pinned CI command when checking a gate; it surfaces unrelated, out-of-scope debt.
- **Gates:** full suite 2,981 passed / 17 skipped / 85.68% coverage (WP4 baseline 2,964/85.67% plus exactly the 17 new tests). Ruff, format, flake8, the CI-scoped strict mypy, compileall and `cmp AGENTS.md CLAUDE.md` are clean. No runtime code or profile value changed.

## 2026-09-25: Prompt-surface audit of the Claude-facing instructions

The PM ran `/claude-api prompt-audit` over `CLAUDE.md`/`AGENTS.md`, `.claude/agents`, `.claude/skills` and the task template; the target models are Claude Opus 5.5, Sonnet 5 and Fable 5.1. The user approved the proposed diff, applied after WP4:
- **Literal classes aligned.** `CLAUDE.md` section 5 listed five retained-literal classes, while the `config-audit` skill and the task template listed six. Agents had started inventing classes such as `parser-bound` and `safety invariant`. The rule now names the same six classes everywhere.
- **Agent descriptions reworded.** The `.claude/agents` descriptions described work categories through R2 work-package IDs; they now name the categories themselves, so they do not rot when R2 ends.
- **`gpu-live-run` points at the CLI.** It no longer enumerates commands, because the list had fallen behind the CLI (`qwen21-bootstrap` and the FLUX qualification commands were missing). It points at `--help` and `scripts/README.md`.

Out of scope: the runtime prompts in `prompts/` target Qwen3.5-2B and Gemini through their own SDKs; they already use structured output and no emphasis markers. No Anthropic API code exists.

## 2026-09-25: R2 WP5 QA fixes and PM decisions

- **External deadline semantics (decision):**
  - An external SAM or editor route has a `null` startup deadline, so its `request_deadline_seconds` is the whole remote end-to-end budget.
  - The examples now include the remote cold start: SAM 300 s, editor 480 s.
  - The alternative was a separate remote-startup field. It was rejected because the client cannot observe the remote service's phases.
- **Job budget (decision and deviation):**
  - Profiles raise `job_timeout_seconds` so that a second ordered fallback route can run after a first route fails.
  - The matching load-time rule is deferred, not dropped. Adding it to `config.py` would stale the bound FLUX HTTP evidence, so it lands with the next FLUX re-qualification.
  - Until then a profile can still under-budget the job. The job then ends with its existing timeout, which is visible and not silent.
- **Hidden default removed:** `Sam3ProcessConfig.request_timeout_seconds` no longer defaults to 120 s. The worker launch key set now includes it.
- **E2E evidence:** the FLUX tags-mug rejection is VAE drift outside the support region, not an editor error, and it motivates WP11. The C06 false failure is a Qwen3.5-2B verifier limitation and is recorded for WP8. Neither is a quality claim.


## 2026-09-25: R2 WP5 worker startup deadlines and FLUX at 1536x1024

Delegated Opus 5.5 implementer; not committed. Task record: [R2 WP5](tasks/archive/closed-20261231/R2_WP5_STARTUP_DEADLINES_TASK.md).

- **Startup deadline (user decision on [N028](docs/note/N028-sam3-cold-start-deadline.md), option A):**
  - SAM and every managed editor child send a `ready` frame after import, model load and device placement.
  - The parent bounds spawn-to-ready by `worker_startup_timeout_seconds` and ready-to-result by the request deadline, both inside the caller's absolute deadline.
  - `startup_timed_out` (HTTP 504, `WorkerStartupTimeoutError`, support reason `sam_startup_timed_out`) is distinct from `deadline_exceeded`.
  - Clients, endpoints, admission and qualification clients use the derived `end_to_end_deadline_seconds`.
  - Load-time validation enforces the SAM 600 s wire bound, the 3,600 s editor bound, and the support and candidate stage coverage.
  - Profiles moved from 180 to 300 s support and from 600 to 900 s candidate stages.
- **Decision, removed hidden default:** `SupportAssemblyRequest.sam_timeout_seconds` no longer defaults to 120 s. Callers must pass it.
- **Deviation, FLUX ceiling:** the brief assumed a hard 1 MP limit. Pinned-source reading first suggested the limit was artifact-bound, but a live diagnostic disproved it: the pipeline's pre-resize is a no-op for the adapter's list inputs ([N032](docs/note/N032-flux-klein-source-geometry.md)).
  - The literal is replaced by parser-bound schema limits (8,192 per side, 67,108,864 pixels) plus the evidence-bound rule: a profile may not exceed its base report's exercised geometry, and qualification refuses a source below the profile limits.
  - FLUX was re-qualified at 1536x1024. The development and local evaluation routes now admit 1,572,864 pixels.
- **Decision, reference example:** it keeps 1024 / 1,048,576 with its own 1024x1024 base report. Its unchanged 3,145,728-pixel aggregate reference limit cannot hold three 1536x1024 references, and that load was not exercised. Raising it is left to the PM.
- **WP3 QA items:**
  - The GGUF key map counts each (raw, slice) pair once.
  - Extra GGUF header exceptions map to `unsupported_runtime`.
  - A conflicting WeeLLM `License` is rejected.
  - Reference digests must be distinct and must differ from the source.
- **Risk:**
  - One FLUX eval HTTP qualification at 1536x1024 failed its scheduler/idle check (`runs/r2-wp5-flux-http-eval-v2/http-failure.json`); the retry passed. The record does not say which condition failed. A non-coalesced two-caller batch at larger upload sizes is suspected but not proven.
  - SAM live timing was warm (8-9.5 s startup). The cold 100 s case was not reproduced.

## 2026-09-25: independent services across clusters (WP12) and runtime research follow-up

The user added a requirement during R2. On the server, services run on different clusters and call each other, so each service must run on its own and handle many concurrent requests. The PM inspected the code before asking questions:

- **Already in place:** VLM, SAM 3 and the editors have `managed_local`/`external` modes with remote endpoint approval and service keys. The correction service has its own API with `max_concurrent_jobs`. SAM 3 and the editors have bounded micro-batching.
- **Gaps:**
  - `managed_service_server.py` does not check a key on inbound requests.
  - There is no TLS path (`proxy_headers_enabled` is fixed to `False`).
  - Every service loads the whole configuration.
  - Nothing coordinates GPU use between independent services.

The user chose the following (R2 decisions 20-23):

- HTTPS plus a key on every non-loopback hop, with TLS in the service or at a declared proxy.
- GPU sharing set by configuration: `dedicated` or a host-local `host_lease`.
- Per-service serve commands and profiles, Dockerfiles and a compose example, and a loopback multi-process cluster smoke.
- "Diffusion" means the editor services.

The PM placed WP12 before WP9 and WP8, because qualification evidence binds service code paths. A short rule was added to CLAUDE.md/AGENTS.md section 8 so later agents keep services independent.

Docker is not installed here, and image layers would live outside the project root. Local image builds are therefore `not_run`, and the compose file is checked statically.

Runtime research (N030) follow-up: the research agent reported that no runtime supports Qwen-Image-2.1. The PM also checked each project's default branch and found `QwenImage21Pipeline` in unreleased SGLang `main` (commit `f9c2791460b3`, 2026-09-20). That pipeline edits with ordered condition images; its mask field is still a no-op. vLLM-Omni has no Qwen-Image-2.1 pipeline. This is recorded in the N030 addendum, the WP7 plan and a new lessons-learned entry.

## 2026-09-25: R2 amendments and Claude Code delegation tooling

User decisions: (1) no real vLLM/vLLM-Omni/SGLang endpoint exists, so their behavior is covered by test-only mock servers that emulate the documented protocol of pinned versions; evidence is `mock_contract`, live stays `not_run`, and no profile may resolve to a mock. The mocks stay inside `tests/` because CLAUDE.md forbids success-shaped fakes outside explicitly labelled tests; a runnable mock server outside tests was offered and declined. (2) The worker startup deadline covers SAM 3 and every managed editor worker, each with its own configuration value. (3) PX-01 `deterministic_composite` becomes R2 WP11 before WP8, because SDXL, FLUX.2 Klein and Qwen-Image-2.1 all decode through a VAE, which changes outside-mask pixels (tags-mug: about 99% changed); without a transparent composite, WP8 would mostly measure VAE loss. The Diffusers v0.40 inpainting guide documents the same effect and offers `VaeImageProcessor.apply_overlay()` at the cost of less natural transitions. (4) Passing work packages are pushed to `origin/main`.

Delegation policy: the user asked the PM to route easy/medium work to Sonnet 5, hard work to Opus 5.5 and to escalate to Fable 5.1 only when Opus cannot finish, and to set effort and skills per agent. CLAUDE.md and AGENTS.md must stay byte-identical (the CI step asserts it) while AGENTS.md is read by Codex, so section 13 now carries a host table (Claude Code models and Codex GPT-6 models) instead of splitting the files. Claude Code documentation (sub-agents and model-config pages, read 2026-09-25) states that agent frontmatter supports `model`, `effort` (`low`-`max`) and `skills` (preloads skill content), that an unsupported effort falls back to the highest supported level at or below it, and that the delegation call itself only selects a model. Therefore each effort level is a separate checked-in definition in `.claude/agents/`. Three project skills in `.claude/skills/` hold the configuration gate, the live GPU procedure and the handoff format so every delegated agent loads the same rules. Rejected alternative: splitting CLAUDE.md and AGENTS.md, which would remove the byte-sync invariant and require a CI change.

Evidence limit: the running session did not load the new definitions because `.claude/agents/` did not exist when it started; the model, effort and skill-preload smoke test is `not_run` and must be repeated in a new session before the first dispatch.

## 2026-09-24: R2 plan extended with VLM work (WP8-WP10)

The user added three requirements:
- WP8, a full-flow comparison of SDXL, FLUX.2 Klein and Qwen-Image-2.1 on C01-C14 plus the N026 prompts. It starts from fixture images, keeps Gemini off, and produces agent-viewed outputs and an HTML gallery.
- WP9, a Gemini diagnostic of the Vietnamese/JSON/Chinese weakness.
- WP10, complete VLM settings for llama.cpp, vLLM and SGLang.

Inspection recorded in [N029](docs/note/N029-vlm-multilingual-weakness-and-runtime-settings.md) found the following:
- The failures are semantic audit/planner errors, not parsing.
- Gemini is wired only into the planner.
- Thinking is a server-wide llama.cpp launch flag.
- `top_k`/`min_p` are rejected for external runtimes.
- Seed, penalties, stop sequences and per-stage settings do not exist.

No code changed.

## 2026-09-24: R2 editor-backend plan approved

User decisions on 2026-09-24: plan approved; WeeLLM accepted as MIT; Qwen-Image-2.1 download and the Qwen Research License accepted for this research project (code stays production quality; revisit before commercial use); switching is config plus restart; SAM option A, a separate worker startup deadline. The approved work packages (dependency pinning, FLUX.2 Klein default route, Qwen-Image-2.1 WeeLLM backend, SAM startup deadline, switching recipe, server route) are in [tasks/archive/closed-20261231/R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md](tasks/archive/closed-20261231/R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md), with research in [N027](docs/note/N027-configurable-editor-backends-flux-default.md) and [N028](docs/note/N028-sam3-cold-start-deadline.md). Risk: WeeLLM needs unreleased Diffusers main, which invalidates every current local-route evidence file; the plan pins exact commits and re-qualifies instead of trusting old evidence. Nothing is implemented yet.

## 2026-09-24: language-neutral planner, observation-first audit/verify and first live post-review path

**Task and user decisions:** The user asked for an independent audit, a verified root cause of the C06 planner failures, a fix that works for any prompt language and format, a live end-to-end run through the durable service, and one report at the end (Option B). The user authorized free Qwen use, SAM 3/SDXL GPU use with shutdown afterwards, coverage-check changes with thorough tests and noted reasons, merging the previous agent's uncommitted work, pushing to `origin/main`, and agent review of plans and candidates on the user's behalf. Those reviews are recorded as agent review under user delegation, never as human review. Gemini stays off by default (`allow_cloud=false`); it was not called.

**Root causes (verified live, details in [N026](docs/note/N026-language-neutral-planner-observation-audit.md)):** an English keyword/suffix coverage heuristic rejected every non-ASCII prompt and even typed tags; the model was asked for character offsets; grammar order `kind` before `excerpt` made greedy decoding label every tag/JSON leaf `global`; the V06 audit and V06 verifier asked a 2B model to regenerate complete contracts and both produced inconsistent verdicts; audit artifact IDs collided across jobs when greedy decoding repeated a reply; support assembly compared SAM detector boxes with mask bounds; the SDXL adapter sent a 771-token instruction that CLIP truncated to its generic header; swallowed exceptions hid these failures.

**Decisions:** application-owned segmentation and span binding (`prompt_segments.py`); planner wire v3/`REQUIREMENT_LEDGER_V09` with `segment → excerpt → kind`, per-request segment enum and a segment character-class excerpt pattern that excludes `"` and `\`; blocking coverage only for segments without an atomic requirement (advisory counts for unmatched excerpts and uncovered words); observation-first audit (`OBSERVATION_AUDIT_V01`) and verification (`OBSERVATION_VERIFY_V01`) that the application assembles into the unchanged `AuditPlan`/`VerificationPayload`; inferred-relation answers only for relation/event kinds; Unicode evidence without quote/backslash/control characters; owner-bound audit artifact IDs; SAM detector boxes no longer compared to mask bounds; redacted `audit_error:`, `editor_error:` and `visual_error:` reason codes; SDXL native prompt projection with a hard tokenizer check. New explicit settings: `requirement_planner.include_source_image`, `max_atomic_excerpt_units`, `audit_protocol` and `vision.verification_protocol`, declared in every planner/vision profile.

**Rejected alternatives:** per-word leftover labeling repair (labeled "A"/"in" as attributes), `wrong_now` reframing of the edit call (flipped a correct plan), ASCII-only evidence (invented objects for Vietnamese requirements), changing the SAM producer box (would alter recorded parity evidence), and starting the queued `deterministic_composite` task in this change.

**Evidence and remaining limits:** planner complete on 6 of 7 constructed prompts (Chinese blocks, fail-closed); correct reviewed plans for C06, English prose, XML and tags cases; json-lake and vi-mug plans would be rejected in review. Durable-service E2E ran planning, agent plan review, `correction-review-register`, SAM 3, SDXL, technical verification, observation verification and agent candidate review. Both candidates were correctly rejected: SDXL-inpaint 0.1 regenerates the whole scene for a whole-image mask and does not recolor the handle even with a delivered prompt, and its VAE round trip changes about 99% of pixels outside the mask. SDXL capability and service-concurrency evidence were regenerated live after the adapter change. The first SAM request after a cold start exceeded its 120 s deadline (a warm call took 29 s); the deadline was not changed. `correction_review_operator.py` keeps `prompt_revision="V06"` because it is the editor prompt revision; the audit protocol is recorded in `coverage_notes`.

**Files and tests:** see [the task handoff](tasks/archive/closed-20261231/R1_LANGUAGE_NEUTRAL_PLANNER_AUDIT_TASK.md) for the file list, configuration audit and exact commands.

## 2026-09-24: V07 live C06 exposes another wire/local offset mismatch

The V07 dependency-index prompt passed independent QA and final Windows 2,649/17/85.21%-coverage plus static gates. One new immutable exact registered C06 cloud-denied job then stopped `needs_review/planning_requires_review`: Qwen normal and repair both had fixed `requirements.item/source_offset_pair`. No trusted requirement, audit, review bundle, editor or image candidate followed. The earlier `self_dependency` code did not recur, but that single observation is not a general V07 proof. No Gemini call occurred; ledger/store integrity passed and owned process/ports/GPU were released.

The project wire schema currently allows `source_start` and `source_end` independently nullable/optional, while local provenance requires both or neither. V06/V07 text explained the pair but cannot structurally constrain a grammar whose schema permits one-sided values. Stop prompt-only iteration and inspect a pair-safe provider wire representation or equivalent qualified schema that preserves repeated-excerpt disambiguation and strict local checks. Sol/high has a read-only design task; no next model call is authorized by that research alone. See [N025](docs/note/N025-qwen-planner-wire-schema-projection.md) and [the live handoff](tasks/archive/closed-20261231/R1_C06_V07_QWEN_FIRST_LIVE_TASK.md).

## 2026-09-24: pinned Qwen wire grammar works; real C06 exposed an unstated dependency rule

The completed `requirement-planner-wire-v1` projection and explicit `vision.structured_output=json_schema` mode passed independent QA and the final 2,648-pass Windows suite at 85.21% coverage. A synthetic text-only request against the selected pinned b10883 server logged an effective two-branch response-format grammar and yielded one locally valid incomplete planner payload. This is selected-runtime structural evidence, not proof of visual accuracy. The owned model process exited and board use returned to its 14 MiB baseline.

The next exact C06 prompt/image durable job used Qwen first and denied cloud; it stopped `needs_review/planning_requires_review` with local fixed `self_dependency` on normal and repair. No trusted requirements, review bundle, editor or candidate resulted; Gemini budgets did not change, stores remained integral and owned compute/ports were released. The local validator correctly rejects self-dependencies, but the V06 instruction omitted the meaning of `depends_on_indices`. We are correcting that project-side gap in V07 without deleting dependencies or loosening validation. This is a hypothesis to test, not a declared model-quality fix. See [N025](docs/note/N025-qwen-planner-wire-schema-projection.md), [the V07 task](tasks/archive/closed-20261231/R1_QWEN_DEPENDENCY_PROMPT_CONTRACT_TASK.md) and [live report](tests/R1_E2E_LIVE_TEST_REPORT.md).

## 2026-09-24: explicit response-format mode and planned schema projection

The unconsumed `vision.structured_output: capability_checked` profile label was a release-contract defect. It is now a required `json_schema` or `json_object` value propagated through `QwenClientConfig` into both sync/async OpenAI request bodies. The latter is explicit compatibility mode, not a silent fallback: schema mode without a schema raises a fixed error before HTTP, and the structural-repair call uses its own bounded envelope schema. All 10 tracked Qwen profiles and two ignored local evaluation copies explicitly select `json_schema`. Installed-SDK mock-transport and local-validation tests passed 176 focused cases; independent QA closed the two detected P2 test/repair gaps. Final full-suite integration remains pending. This only fixes a false configuration claim and hidden repair downgrade; it does not prove server grammar or C06 correctness.

Separately, [N025](docs/note/N025-qwen-planner-wire-schema-projection.md) used exact pinned llama.cpp Python/C++ converter sources to design a top-level disjoint `oneOf` wire schema: true/nonempty requirements/empty reasons versus false/nonempty reasons, with local refs inlined and bounded reason IDs. The Python converter accepted the synthetic candidate; no C++ binary or live model was used, and Gemini's provider projection differs. Sol/high is implementing this as a versioned projection under [the scoped task](tasks/archive/closed-20261231/R1_QWEN_WIRE_SCHEMA_PROJECTION_IMPLEMENTATION_TASK.md). Do not rerun C06 until offline integration, effective grammar and context admission are checked.

## 2026-09-24: project schema versus local validator correction

The user reports successful schema-following by their own Qwen3.5-2B 2-bit setup, so project evidence must not be framed as model incapacity. The latest V04 C06 attempt failed local `RequirementPlannerPayload` validation at `root/incomplete_without_reason` in both attempts. Inspection of the generated JSON Schema shows independent `coverage_complete:boolean` and `unresolved_reasons:array` without a conditional or `minItems`; `false` plus an empty array is wire-schema-permitted but rejected by the Python after-validator. The pinned llama.cpp guide lists `if/then/else` conditionals as unsupported. This is a demonstrable project contract gap, not proof the model disobeyed the supplied schema. Source search also finds `vision.structured_output: capability_checked` only in configuration/examples, not in a runtime capability check. PM stopped the idle V05 service before submitting a request; the V05 prompt is QA/tested offline only. A read-only independent wire/schema audit is active; no new paid/model call, candidate or E2E pass. Do not quietly soften the semantic validator to get a success state.

## 2026-09-24: read-only unresolved-reason item diagnosis

Two exact C06 Qwen-only jobs at a 5,120 output cap produced the same safe `unresolved_reasons.item` / `field_invalid` class, but no private item text is retained. Current schema requires each unresolved reason to be a short ASCII `RegistryId`; the planner system instruction says only “unresolved reason” and does not spell out that code format, though the generated schema is included in the request. Synthetic inputs show natural sentences, invalid code punctuation, non-ASCII text, empty/overlong strings, and non-strings all yield the same fixed evidence. Thus a prompt-clarity gap is demonstrable, but the live subtype and whether clarification fixes Qwen remain unknown. The recommended next task is a fixed allowlisted reason-item subtype diagnostic with independent privacy QA, then a separately authorized bounded observation; a prompt clarification may follow without loosening or coercing the validator. This diagnosis changed no runtime setting/code and made no model, GPU or paid call. See [N021](docs/note/N021-qwen-planner-private-failure-capture.md) and [the task matrix](tasks/archive/closed-20261231/R1_UNRESOLVED_REASONS_ITEM_DIAG_TASK.md).

## 2026-09-24 C06 Qwen sampling evaluations stopped at planning

Two fresh, cloud-denied durable correction jobs used the exact registered C06 source/prompt and pinned Qwen2-bit/runtime after full Windows/QA gates. Raising only the output cap from 4,096 to 5,120 avoided the earlier `truncated_response` but normal and repair both failed strict `unresolved_reasons.item` validation. A second evaluation used the [official Qwen3.5-2B non-thinking VL sampling recipe](https://huggingface.co/Qwen/Qwen3.5-2B/blob/main/README.md) at the same cap and failed the identical fixed schema location on both attempts. These results do not expose the invalid value and therefore do not prove whether model output or the schema/prompt boundary is primary. Both jobs stopped before audit, reference resolution, SAM/SDXL, raw candidate or human review; they are negative full-flow evidence, not E2E passes. No Gemini budget changed; ledger/store integrity passed and owned services/ports/GPU were released. Further arbitrary hyperparameter trials are rejected. See [5,120 task](tasks/archive/closed-20261231/R1_QWEN_5120_C06_LIVE_TASK.md), [official-VL task](tasks/archive/closed-20261231/R1_QWEN_OFFICIAL_VL_SAMPLING_C06_LIVE_TASK.md) and [live report](tests/R1_E2E_LIVE_TEST_REPORT.md).

## 2026-09-24 Qwen VLM inference settings audit

The user's expectation that max output, thinking and related VLM controls are selectable exposed a real configuration mismatch. `vision.max_output_tokens` already reached Chat Completions `max_tokens` (R1 profile 4,096), but reasoning and temperature had been hardcoded. The scoped repair makes managed reasoning mode/budget and request temperature/top-p/top-k/min-p/presence penalty explicit, validated profile choices and forwards them through the pinned server/SDK wire. R1 remains non-thinking with its observed sampling baseline; no model, output cap, budget, provider or per-request contract changed. Enabled thinking is not yet GPU-qualified: the earlier RTX 5070 auto-reasoning image/projector path had a CUDA synchronization failure. The selected GGUF template uses `enable_thinking` but has no named `reasoning_effort` variable, so named tiers remain unadvertised. External reasoning and llama.cpp-only sampling extensions are `null` and fail closed. An enabled configured-vision planner now requires an explicit vision stanza; three adjacent examples were repaired after a hidden-default path was found. A static per-slot context inequality is only a partial admission guard, not full request-token accounting. Focused 214 CPU tests and changed-file Ruff/mypy passed; independent/full QA is pending. See [task report and Configuration audit](tasks/archive/closed-20261231/R1_QWEN_INFERENCE_CONFIG_AUDIT_TASK.md), [N024](docs/note/N024-qwen-vlm-inference-config-boundary.md), [official Qwen model card](https://huggingface.co/Qwen/Qwen3.5-2B/blob/main/README.md), and [pinned llama.cpp server source](https://github.com/ggml-org/llama.cpp/blob/91f6a6cf361385700bbe15981f0f39909df77498/tools/server/server-common.cpp#L1209-L1285). Sprint 5/6 remain `TESTING`.

Independent QA then found that direct typed construction still inherited hidden Qwen model/inference defaults despite the file-loader gate. `VisionSettings` now requires every field, including artifact/device/cooldown, in its input mapping. `RuntimeSettings` uses `vision=None` when Qwen is absent and rejects an active configured-Qwen planner or correction path without a complete vision profile. Qwen service/client entry points fail clearly on absent vision. Nine managed examples now explicitly state the unchanged one-second failure cooldown. The repaired focused/adjacent suite passed 343 tests, and full-source mypy passed; PM full QA remains pending. No model, GPU or paid provider was invoked for this repair.

Luna's independent re-review closed the hidden-default and missing-sync-assertion findings, then identified one legacy Sprint 4 factory that dereferenced optional vision before its managed-Qwen admission check. PM changed only that entry point to call the existing fail-closed `require_vision()` guard and added a regression using a valid no-Qwen external-embedding profile. Its eight module tests and touched Ruff/format/mypy passed. This is a configuration error-path repair, not evidence of model or end-to-end editing quality.

## 2026-09-24: live Qwen planner failures are truncated responses

After the fixed-code bridge passed independent/full Windows gates, a fresh C06 request with cloud denied ran through the actual durable service. Qwen normal and reevaluation both ended `truncated_response`, so no complete trusted ledger or audit was reached. The existing 4,096 max-output-token and 16,384 context/two-slot settings are explicit in the R1 profile, but this evidence does not prove which limit should change or that a larger limit would improve the 2-bit model's visual-semantic accuracy. The previous audit also omitted a mandatory relation, duplicated IDs and falsely judged daytime as twilight; output-budget work must not be mistaken for an audit-quality fix. No paid call or image editor was used; both ledgers remained integral, budgets unchanged, candidate count zero, and owned resources were released. The pinned [llama.cpp b10883 server documentation](https://github.com/ggml-org/llama.cpp/blob/b10883/tools/server/README.md) documents `--ctx-size`, `--parallel`, `--kv-unified` and per-slot options; actual effective slot context/resource use still needs measurement before profile changes. See [the live handoff](tasks/archive/closed-20261231/R1_QWEN_TAXONOMY_C06_LIVE_TASK.md).

## 2026-09-24: fixed Qwen planner failure codes without private capture

The slot-twelve C06 Qwen planner attempts had only broad `response_failure` outcomes and response digests. The local diagnostic bridge now adds an optional fixed allowlisted `qwen_failure_code` to attempt evidence for the six existing response-failure categories, collapsing unknown Qwen codes to `other_qwen_failure`. Old ledgers deserialize without the field, and the code is constrained to compatible outcomes. No raw response, error message or secret is persisted by the bridge. Existing outcome mapping, Qwen-first retry/fallback rules, response budget, timeout and profiles are unchanged. Focused tests and limits are recorded in [N023](docs/note/N023-qwen-planner-response-failure-codes.md) and [the task](tasks/archive/closed-20261231/R1_QWEN_RESPONSE_FAILURE_TAXONOMY_TASK.md); this does not diagnose the old digest or repair Qwen's audit-quality failure.

## 2026-09-24: final approved planner slot exposed Qwen audit ID collision

The user-approved C06 full-flow rerun used the exact registered image/prompt after narrow wire-0.5 tag repair and independent/full Windows QA. Qwen normal and one reevaluation returned `response_failure`; Gemini Flash-Lite planner slot twelve returned a complete five-requirement ledger and the live tag/source gate passed. This resolves the specific earlier local `incomplete_coverage` blocker, not the full pipeline. The subsequent local Qwen audit produced parseable JSON but failed trusted validation because IDs across requirement/entity/region/edit objects were not globally unique. Read-only inspection also found a false `twilight_lighting=satisfied`/`unchanged` judgment against the bright daytime SOURCE; an ID-only repair would conceal a separate semantic failure. The correction job safely stopped at planning review, before any SDXL candidate or image-quality review. The raw response was not altered, and no stronger model or manual plan was substituted. The planner's separate `response_failure` cause is not established by this evidence. No more Gemini planner calls are approved: ledger 12/12; image-edit 4/5. See [the live task](tasks/archive/closed-20261231/R1_GEMINI12_C06_FULL_QWEN_FIRST_TASK.md) and [test report](tests/R1_E2E_LIVE_TEST_REPORT.md). A future fix must preserve trusted identity validation and be proven on a new Qwen-first run; passing JSON/schema alone is insufficient.

## 2026-09-24: bounded wire-0.5 atomic tag recognition

The user selected automatic recognition of clear untyped tags. The local implementation now infers `TAGS` only for at least two delimited atomic Unicode identifiers, preserves original spans, and requires exact tag-by-tag coverage. It permits distinct entity/relation bindings on the spatial compound C06 tag only through a generic relation morphology rule; it rejects duplicate kinds, cross-tag spans, unsupported kinds and conflicting negation/count operators. The tag parser alone advances to `prompt-envelope-tags-v2` so 0.6 JSON/XML/prose identities remain compatible. This syntax check does not establish semantic image correctness. Focused CPU and independent QA evidence are tracked in [N022](docs/note/N022-wire05-atomic-tag-coverage.md) and [the scoped task](tasks/archive/closed-20261231/R1_UNTYPED_TAG_COVERAGE_FIX_TASK.md); no old C06 job is promoted and no provider call was made by this implementation.

## 2026-09-24: Gemini full request accepted; local tag-coverage gate blocks C06

The R1 `prompt_only` mode passed independent QA and full Windows 2,557/17-skips/85.14% coverage plus static gates. One fresh matched C06 correction job ran Qwen normal/repair first (both invalid at `unresolved_reasons.item` / `field_invalid`), then one Gemini fallback. Gemini returned a structurally valid five-requirement response without HTTP 400; the local outcome was `incomplete_coverage`, so the job stopped before review bundle, SAM, editor or candidate. Planner accounting is 11/11 with slot eleven completed once, image-edit 4/5; store/ledger integrity and resource teardown passed. This is negative full-flow evidence, not a usable edited image.

Read-only code/evidence replay exposed a local semantic-gate mismatch: wire 0.5 treats the untyped comma-separated C06 caption as prose, while suffix-based cue detection reads `twilight_lighting` as an event. The retained model-origin binding identifies an attribute and all four tag spans, but the current provider-authored cue rule rejects them. Raw Gemini text is not retained, so its original `coverage_complete` claim is not reconstructed. The user selected auto-recognition of clear untyped tag lists in wire 0.5 and authorized one more paid planner call, cumulative twelve, only after an independently reviewed fix. The [tag task](tasks/archive/closed-20261231/R1_UNTYPED_TAG_COVERAGE_FIX_TASK.md) and [budget task](tasks/archive/closed-20261231/R1_GEMINI_ONE_CALL_12_EXTENSION_TASK.md) proceed in parallel; no immutable job or model response is altered to manufacture a pass.

## 2026-09-24: explicit Flash-Lite prompt-only evaluation mode

The user-approved slot-ten image+text probe succeeded on the registered C06 source in one physical request, leaving planner 10/11 and image-edit 4/5. This isolates image transport but does not identify the cause of eight full-request HTTP 400 responses. The scoped [prompt-only task](tasks/archive/closed-20261231/R1_GEMINI_PROMPT_ONLY_FULL_REQUEST_TASK.md) adds a required validated `response_format_mode` in every planner profile. Only the R1 Gemini evaluation profile selects `prompt_only`; others retain `provider_json_schema`. The prompt-only wire keeps the versioned system/user prompt and exact image but omits provider response MIME and JSON schema. The installed SDK still serializes an empty `generationConfig` at null temperature. Strict local payload, semantic coverage, source binding, Qwen-first, cloud consent, ledger and one-attempt gates remain unchanged. Offline mock/focused checks do not prove the final full request will be accepted; independent QA and PM full gates precede the one remaining call. See [N010](docs/note/N010-sprint5-gemini-fallback-weellm-flux2.md).

## 2026-09-24: isolate Gemini multimodal transport before another full request

The user challenged the repeated Qwen planner failure and requested a Gemini check rather than an unapproved Qwen 4-bit download. They authorized at most two additional paid Flash-Lite planner calls (cumulative eleven); image-edit remains four used/five authorized. Offline review confirmed the model documents image input and structured output, and the 2.9 MB C06 source is below the inline-request limit. The pinned SDK/mock wire has text+inline PNG, system instruction and projected JSON Schema; the latter is only a possible complexity risk, not a proven HTTP 400 cause. The project will first implement/test the eleven-call accounting boundary and a one-attempt image+text-only slot-ten diagnostic under the same ledger. Slot eleven is reserved for a fresh full Qwen-first service job only if slot ten succeeds and offline request-shape review passes. Neither probe outcome alone closes Sprint 5. See [N010](docs/note/N010-sprint5-gemini-fallback-weellm-flux2.md), [the plan](tasks/IMPLEMENTATION_PLAN.md) and [the scoped tasks](tasks/archive/closed-20261231/R1_GEMINI_MULTIMODAL_PROBE_TASK.md).

The preceding V03 C06 full-service rerun remained a negative result: Qwen normal had a response failure, the one reevaluation failed local payload validation at `unresolved_reasons.item` / `field_invalid`, and no bundle/SAM/editor/candidate was produced. This does not establish that the earlier source-offset defect was fixed; normal output never reached payload validation. Gemini ledger and owned compute remained unchanged/idle. The paired source/prompt and raw evidence were not altered to force a downstream pass.

## 2026-09-24: full C06 service attempt identified Qwen source-offset pair failure

After independent fixed-code privacy QA and 2,516-pass Windows gate, PM submitted one registered C06 prompt/generated-image pair through the actual durable correction service with `allow_cloud=false` and SDXL as the only selected editor. Offline Qwen/SDXL artifact and route checks passed. Qwen normal and one repair both failed strict payload validation at `requirements.item` with the new fixed code `source_offset_pair`; the job stopped `needs_review/planning_requires_review` before plan review, SAM, editor or candidate. Gemini ledger remained planner 9/9 and image-edit 4/5, candidate count zero; service/Qwen processes exited and GPU compute returned idle. This proves a one-sided source-offset validation failure in this live output but does not reveal raw text or prove image-edit E2E. The next [V03 prompt task](tasks/archive/closed-20261231/R1_QWEN_OFFSET_PAIR_PROMPT_TASK.md) changes only versioned pair/null instructions and keeps the validator unchanged; its live benefit is not yet proven.

## 2026-09-23: bounded Qwen validation codes implemented for offline QA

Under the approved [fixed-code task](tasks/archive/closed-20261231/R1_QWEN_FIXED_ERROR_CODE_TASK.md), the planner now records optional fixed codes aligned with safe schema-error locations for Qwen payload failures. The three existing item-validator conditions have stable Pydantic error identities for offset pairing, offset order and duplicate dependency indices; non-object items and known field failures have separate fixed labels, while unknown types collapse to `other_validation`. Old evidence remains readable. The classifier excludes Pydantic input, context and message, caps output at eight distinct safe location/code pairs and never persists raw response text. No prompt, response schema, provider, config/profile, permission, budget or semantic-coverage behavior changed. Initial focused CPU tests passed 133 cases. Independent privacy QA found a P2 first-code loss for mixed failures at one normalized location; PM fixed pair de-duplication, added two order-permutation regressions, and 72 focused tests plus independent re-review passed. Final Windows suite passed 2,516/17 expected skips at 85.15% branch-aware coverage; full Ruff/format/mypy passed. Ubuntu CI and a PM-owned full Qwen-first live attempt remain; this diagnostic does not itself repair C06 or establish an E2E candidate. N021 records the precise limits.

## 2026-09-23: requirement-item repair blocked by coarse Qwen evidence

The scoped [Qwen requirement-item repair task](tasks/archive/closed-20261231/R1_QWEN_REQUIREMENT_ITEM_REPAIR_TASK.md) inspected the installed `openai==3.13.0` response-schema call and `pydantic==2.13.5` item validator. The generated schema is passed on the Qwen OpenAI-compatible wire, but local model-level offset-pair and dependency-uniqueness rules are absent from JSON Schema. Three synthetic invalid shapes (one-sided offset, duplicate dependency index, non-object item) all produce the same durable `requirements.item` label observed in the C06 run. The identical live response hashes add no contents. No runtime/prompt/configuration change is warranted. N021 records a separate fixed-vocabulary diagnostic proposal: generic Pydantic error types distinguish a non-object item, while validator-specific codes would be needed to separate the two `value_error` cases. This proposal requires privacy review and explicit scope before implementation; no model/cloud call or raw capture occurred during this diagnosis.

## 2026-09-23: Qwen-only C06 live schema diagnosis

After the raw-capture rollback and full Windows/independent privacy gates, PM verified the exact configured project-local Qwen GGUF/projector and llama.cpp CUDA runtime against their pinned manifests and hashes without acquisition. A single registered C06 request used `allow_cloud=false` and stopped at planning. Both Qwen attempts returned the same response hash and fixed in-memory category `payload_validation`, location `requirements.item`; this is narrower than the historical undifferentiated `schema_failure` but does not expose the invalid item or establish a root cause. The durable job ended `needs_review/planning_requires_review` with zero candidates and no Gemini/SAM/editor work. Gemini ledger integrity/accounting stayed planner 9/9, image-edit 4/5; owned processes, ports and GPU allocations were released. This Windows dev diagnostic is not Ubuntu CI, full edit E2E or image-quality evidence. See [the live task](tasks/archive/closed-20261231/R1_C06_QWEN_CLASSIFIER_LIVE_TASK.md) and [N021](docs/note/N021-qwen-planner-private-failure-capture.md).

## 2026-09-23: Qwen planner classifier-only privacy rollback

The proposed private raw writer in the [initial scoped task](tasks/archive/closed-20261231/R1_QWEN_PLANNER_PRIVATE_CAPTURE_TASK.md) passed focused CPU tests but failed independent privacy QA before any live use: POSIX file modes do not guarantee a private Windows DACL, path-based checks leave concurrent reparse windows, and the per-instance cap/crash-part behavior could retain extra raw bytes. Under the [P1 rollback task](tasks/archive/closed-20261231/R1_QWEN_CLASSIFIER_ONLY_P1_TASK.md), the writer, replay API and all capture configuration/profile fields were removed. The remaining in-memory classifier records only fixed JSON-structure or Pydantic-validation categories and allowlisted bounded field locations in ordinary attempt evidence. It does not persist raw Qwen text or infer response contents from matching hashes. The full Windows and independent re-review gates passed; Ubuntu CI for the uncommitted tree remains pending. See [N021](docs/note/N021-qwen-planner-private-failure-capture.md).

## 2026-09-23: final Gemini planner slot remained a safe stop

After the slot-eight text-only success, GPT-6 Sol/high projected the strict planner schema into the model-documented `responseJsonSchema` wire and retained full local validation. Focused tests/independent QA/full Windows gates passed. The scoped [C06 rerun](tasks/archive/closed-20261231/R1_GEMINI9_C06_QWEN_FIRST_TASK.md) set the R1 profile and request's global-lighting permission explicitly true, kept semantic/same-size and layout constraints, and used the registered C06 source and exact original prompt rather than fabricating a new case. The final planner slot ran Qwen normal and repair first, then one Gemini fallback. The job stopped at `planning_requires_review` because Qwen schema failed twice and Gemini again returned HTTP 400. No plan authorization, SAM, editor candidate or quality evidence followed. Ledger integrity remains `ok`: planner nine/nine (eight failed full, one completed minimal), image four/five. Owned compute stopped and GPU processes returned to none. We cannot attribute the 400 to a particular field, and the user's planner-call allowance is exhausted; no further cloud planner dispatch is permitted without new consent. The remaining image-edit allowance is a separate role and cannot be used to conceal planner failure.

## 2026-09-23: offline Flash-Lite JSON Schema compatibility

The text-only slot-eight success separated basic key/model access from the seven failed full multimodal/structured requests. The [scoped task](tasks/archive/closed-20261231/R1_GEMINI_JSON_SCHEMA_COMPAT_TASK.md) replaces only the planner's deprecated `responseSchema` encoding with the exact model-documented `responseJsonSchema` path. Pinned `google-genai 2.23.0` forwards that value unchanged, so the provider projection explicitly converts string constants to enums, retains documented `$defs`/`$ref`, required fields and `additionalProperties: false`, and rejects any unknown current-schema keyword, non-strict/schema-valued `additionalProperties` or malformed reference. Unsupported `default`, `minLength`, `maxLength` and `pattern` remain enforced by the full local Pydantic validator and present in the rendered output contract. Focused offline transport/planner/runtime tests passed 100; touched Ruff/format and strict mypy passed. This does not identify the prior HTTP 400 cause or qualify the full request. The real ledger and reserved ninth planner slot were not touched; PM full-suite and independent QA remain open. See [N010](docs/note/N010-sprint5-gemini-fallback-weellm-flux2.md).

## 2026-09-23: one-slot minimal Gemini generation isolation

The user explicitly directed one minimal text-only Flash-Lite `generateContent` diagnostic through planner slot eight and reserved slot nine for the Qwen-first pipeline. The [scoped task](tasks/archive/closed-20261231/R1_GEMINI_MINIMAL_GENERATE_PROBE_TASK.md) adds an opt-in Python probe that uses the existing validated R1 model/key/timeout/ledger configuration and one pinned-SDK transport attempt. Independent QA found the initial generic reservation could consume slot nine after a competing eighth call. PM added an atomic expected-sequence guard to the SQLite reservation transaction and tests for competition, replay, HTTP 400/429, non-default timeout and cancellation/client close; QA re-review found no scoped P0-P2. Full Windows suite passed 2,476/17 at 85.12% branch-aware coverage and static gates. The single real slot-eight probe generated text in one physical attempt; ledger integrity stayed `ok`, planner eight/nine, image four/five. This narrows the historical HTTP 400 to the full planner request shape or its inputs, but does not identify the exact rejected field or prove correction quality. The remaining slot nine must not be spent on another blind request.

## 2026-09-23: inactive planner history after the seventh call

Independent QA reproduced a P1 availability regression: the ordinary development profile (`gemini_fallback.enabled: false`, limit six) could not construct its requirement runtime once the shared ledger recorded planner slot seven, because ledger initialization treated valid history above the local admission limit as a startup error. The [scoped repair](tasks/archive/closed-20261231/R1_GEMINI_INACTIVE_HISTORY_TASK.md) derives an inactive-history mode from the validated fallback flag. Only an inactive profile may open seven-to-nine historical planner rows while retaining its local six-call reservation cap; an existing over-cap reserved row cannot claim a new transport attempt. Active under-limit profiles, image-edit accounting, >nine tampering and SQLite identity/generation checks remain fail closed. Test-owned focused cases and independent QA pass; a read-only real-ledger seam opened with dev limit six and seven prior calls. Full `configs/dev.yaml` correction-service startup still fails at a **separate stale SDXL capability-evidence gate**, before planner-runtime construction; do not present that generic setup failure as evidence that the ledger repair failed or that dev service now runs. Fresh SDXL evidence remains its own gate.

## 2026-09-23: Sprint 5 planner-only three-call extension

The user explicitly added three Flash-Lite **planner** logical calls for the Sprint 5 evaluation, taking its cumulative ceiling from six to nine; the fifth Gemini image-edit call remains separate and unused. The [scoped task](tasks/archive/closed-20261231/R1_GEMINI_THREE_CALL_EXTENSION_TASK.md) keeps the ledger constructor default and every other profile at six, raises only the validated safety maximum and the explicit R1 evaluation profile to nine, and tests test-owned six-to-nine continuity, concurrent reservation and the separate image cap. Existing real ledger reservations are not reset or forked. The adapter now attempts to log only a fixed-vocabulary `google.rpc.BadRequest.fieldViolations.field` path for HTTP 400; raw provider error messages/bodies are never logged, and absent/unapproved paths remain `unavailable`. This is observability, not proof that the earlier 400 was caused by the schema field. No new provider call has occurred in this change; independent QA and full integration gates precede one supervised live probe.

## 2026-09-23: safe HTTP 400 message classification after slot seven

The first newly authorized matched-source regression used planner slot seven and still returned HTTP 400; the structured field-path diagnostic was `unavailable`. The [scoped follow-up](tasks/archive/closed-20261231/R1_GEMINI400_SAFE_MESSAGE_CLASSIFIER_TASK.md) added a bounded in-memory parser for a protobuf `Unknown name "..." at '...'` message shape. It emits only constant/fixed-allowlist labels, not the raw exception message, description, provider body or arbitrary captured name/path. Synthetic secret/prompt-sentinel, malformed and overlong cases passed 44 focused tests; independent privacy QA found no scoped P0-P2. Google may not return this shape in the project's actual request, so this is a better future diagnostic, **not** a cause determination or reason to burn another planner slot automatically. N010 and its index record the evidence boundary.

## 2026-09-23: Gemini planner REST Schema keyword projection

The pinned `google-genai 2.23.0` mock transport showed `additional_properties: false` at two levels of the Flash-Lite planner's `responseSchema`. The [Google REST `Schema` list](https://ai.google.dev/api/generate-content) omits that field for `responseSchema`, while the installed Developer API guard only rejects truthy values. The scoped [task](tasks/archive/closed-20261231/R1_GEMINI_SCHEMA_WIRE_REPAIR_TASK.md) removes only that false keyword from the provider-facing schema; it retains the original Pydantic `extra="forbid"` validation after response and does not change any profile value, cloud consent or durable accounting. The prior live HTTP 400 outcomes have no retained server error body, so this local compatibility correction is not claimed as the proven root cause or a successful provider test. Planner usage remains 6/6 until new user authorization; no call is spent here. See [N010](docs/note/N010-sprint5-gemini-fallback-weellm-flux2.md) and the task's offline evidence/audit.

## 2026-09-23: urgent genuine-flow gate and exact editor identity

- The first real durable correction submissions created `data/correction/jobs.sqlite3` under the project root. The repository already ignored `data/knowledge/` and `runs/` but did not ignore `data/correction/`; PM added that exact runtime-store directory to `.gitignore` and verified `git check-ignore` before any staging. No private image, prompt, SQLite ledger, secret or weight file was staged/pushed.

- After the format repair, a fresh matched prompt/image case again reached two local Qwen3.5-2B planning attempts and stopped at `needs_review` because the trusted requirement ledger remained incomplete; there was no SAM/editor candidate. The earlier opaque-format defect no longer appears. The operator-review CLI's fabricated-Qwen provenance P1 and nested duplicate-JSON-key P1 were repaired and independently QA-checked. Full Windows Python/static checks passed 2,434 tests/17 skips/85.13% branch-aware coverage. A distinct one-attempt Gemini Flash-Lite planner profile was then validated against the unchanged real ledger (planner 3 failed, image 4 completed). Independent pre-call QA discovered that profile-level cloud permission did not constrain an individual false-consent request at the planner fallback boundary. The paid call is paused; a request-bound consent gate and regression tests are assigned in [the scoped task](tasks/archive/closed-20261231/R1_PLANNER_REQUEST_CLOUD_CONSENT_TASK.md). No new paid call or Qwen-Image-2.1 service inference occurred.
- The request-level consent P1 passed owner/independent QA and full Windows tests. Two separate supervised Qwen-first jobs then used one Flash-Lite planner fallback each, both stopping at `needs_review`, the second with a sanitized HTTP 400. The real ledger is planner 5/6 failed, image 4/5 completed; no image edit occurred. A Google `models.get` metadata call confirmed key/model visibility, not generation. Official Gemini 3 documentation identified hardcoded `candidate_count=1` as unsupported and low hardcoded temperature as discouraged; [the scoped compatibility task](tasks/archive/closed-20261231/R1_GEMINI3_PLANNER_REQUEST_COMPAT_TASK.md) removes the count and adds explicit nullable temperature to ten profiles. Real SDK mock transport, focused 153 tests, independent QA, full Windows 2,443/17 skips/85.14% and static gates pass. The prior 400's exact response text cannot be reconstructed, and no successful live retry has yet occurred. One planner slot remains; it must not be spent blindly. See indexed [N010](docs/note/N010-sprint5-gemini-fallback-weellm-flux2.md).
- The user rejected the deliberately mismatched white-handle source/blue-target prompt as an E2E case; only true generation-prompt/image pairs are allowed. Four built-in generated previews (left-blue, two handles, square handle, exact Vietnamese lettering) all appeared to satisfy their prompts, so none was dishonestly labelled a generation failure. The last authorized planner call used a fresh ID on the existing frozen matched blue-handle pair. Despite the compatibility fix, it again received HTTP 400 after Qwen normal+repair and stopped before bundle/SAM/editor. The ledger is now planner 6 failed/6 authorized, image 4 completed/5 authorized; every new planner call used one physical attempt. Service/child processes stopped and GPU returned to zero. The removed unsupported parameter and sampling change remain source-backed correctness improvements, but did not establish live Gemini compatibility or the prior 400's cause. Further generation calls require new authorization; continue offline diagnosis and genuinely matched edit-case search. See [the exact live task](tasks/archive/closed-20261231/R1_GEMINI3_FINAL_MATCHED_LIVE_TASK.md).

- The user requires the future Qwen-Image-2.1 managed WeeLLM service and separately deployed SGLang/vLLM alternatives to be called through an OpenAI-compatible image-edit endpoint. N016 and the combined plan now bind the managed correction-facing facade to `POST /v1/images/edits`, ordered multipart source/references and raw base64 output. The official vLLM-Omni recipe documents this shape and four total images on its described branch; the SGLang cookbook does not expose a static exact form schema, so its exact profile remains a live-probe gate. This is a product requirement and documented wire research, not a working Qwen service.
- Independent N020 header mapping established complete **structural** name/shape maps for 297 GGUF transformer tensors, 750 normalized encoder tensors and 238 VAE tensors. It does not implement the 254 int8 ConvRot encoder dequantizations or qualify community BF16 VAE placement against official F32. No 14.63 GB weights were downloaded and no Qwen-Image-2.1 model inference ran. The package acquisition/lock deadline P2 remains open; structural mapping must not be mistaken for loadability.
- The six Windows SAM/editor/FLUX process launch sites now use creation-time Job association with suspended validation before model execution. Independent QA reproduced a P2 cleanup leak in the SDXL qualification runner and the owner fixed it with a fault test; no P0/P1 remained in that scoped review. The final pre-E2E Windows aggregate passed 2,414 tests/17 skips at 85.06% branch-aware coverage. Ubuntu CI and refreshed FLUX live reports remain open.
- The real Gemini ledger migration supersedes the earlier Phase A-only note below: read-only preflight showed schema v1 with planner failed 3/3 and image completed 4/5; a recoverable project-local SQLite backup was made and checked. The configured constructor migrated the **same** file to schema v3/selected planner ceiling 6. Read-only integrity and role/state/count/sequence comparison against the backup passed. No provider call or secret read occurred. Missing/replaced-ledger continuity remains an operational fail-closed check before paid dispatch.
- A true 1536x1024 test-owned white-mug generated source and its exact generation prompt were retained under ignored `runs/`; its distinct blue-handle correction target is explicitly a constructed mismatch diagnostic, not a failed generation from that target prompt. A second blue-handle image is paired with its **actual** generation prompt for a matched no-op evaluation. The bundled E2E runbooks mistakenly invoked `python -m image_correction.cli`, which silently returned 0 because that module has no main guard; they now use executable `python -m image_correction`. The silent run was not counted as evidence.
- Real SDXL base qualification on the new source passed five cases, and separate real managed-service qualification passed two callers with observed overlap. Both stopped and board VRAM returned to 0 MiB. Correction composition then revealed an existing exact identity contradiction: the approved artifact/live capability says `sdxl-inpaint-0.1`, while five route profiles and validators said `sdxl-inpaint-1.0`. The route therefore failed despite green smoke tests. The validator, route guard and profiles now use the actual artifact identity; the old alias fails validation. Focused 121 tests, route capability load and full composition construction pass. This is reachability evidence only, not an image-correction quality result. See [the configuration-audited task](tasks/archive/closed-20261231/R1_WHITE_MUG_E2E_PROFILE_TASK.md).

## 2026-09-23: Gemini planner cumulative ceiling Phase A

- The user-authorized cumulative Flash-Lite planner ceiling is six logical calls, not six new calls. Phase A added an explicit required validated ceiling in all eight planner profiles, passed it to the shared role-scoped ledger, and raised only the planner's safety maximum. The five-image-edit ceiling and four historical image reservations, per-correction one-fallback limit, provider/model/credential selection and physical transport-attempt policy are unchanged. Test-owned legacy v1 databases prove 3+4 history survives migration, slots 4–6 are the only new planner slots, slot 7 is denied, concurrent migration/reservation cannot overrun six, and an ambiguous dispatch cannot replay. See [the scoped task](tasks/archive/closed-20261231/GEMINI_PLANNER_CEILING_EXPANSION_TASK.md).
- The actual ignored project-local ledger remains untouched at schema v1 with three failed planner reservations and four completed image reservations. Phase B requires an independent review and controlled project-local backup/migration/count comparison before any paid call. Changing configuration alone does not authorize running C06 again or bypass Qwen-first planning.
- An integrated Windows test then exposed a true concurrent v1 cold-start race: SQLite returned immediate `SQLITE_BUSY` from `PRAGMA journal_mode=WAL` despite the existing 5000 ms busy timeout, before `BEGIN IMMEDIATE` could serialize writers. A five-process barrier reproduced it. The ledger now retries only that idempotent PRAGMA within the *same* configured monotonic busy deadline and assigns only remaining time to the transaction; no reservation or provider call is retried. The 10 ms sleep is a named internal safety cadence, not a second deadline. Test-owned 80 ms expiry, 500 ms release, non-BUSY rejection and 25/25 isolated concurrent runs passed. The real ledger was not opened writable or migrated.

## 2026-09-23: FLUX HTTP evidence held by Windows process-ownership review

- A fresh private FLUX HTTP v4 qualification did run two real n=0 multipart callers in one microbatch and observed full Job/server/worker/GPU teardown; raw candidates and an evaluation-only report exist. The report does not test reference bytes, correction quality or `pixel_exact`. Independent QA then found that the n=0 report validator should explicitly require empty reference provenance. PM added that invariant and a valid-reference tamper regression in [the scoped task](tasks/archive/closed-20261231/R1_PM_HTTP_N0_PROVENANCE_TASK.md); the v4 implementation digest is now stale and requires a new live report after the ownership fix.
- More importantly, all six Windows SAM/editor/FLUX Job-owned launch sites currently start the `.venv` Python proxy before assigning it to the Job. A no-model probe observed the proxy creating its interpreter before an induced assignment failure; both happened to exit in that trial, which is not a proof that no orphan can occur. Successful Job assignment may also be too late to capture a descendant already started. The PM paused further GPU service trials and commissioned a reusable atomic owned-launch design with real failure/teardown tests. The current v4 run remains historical observation, not accepted lifecycle certification. Official [Microsoft Job documentation](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-assignprocesstojobobject) says children inherit a Job after association; [the process-attribute API](https://learn.microsoft.com/en-us/windows/desktop/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute) supports a Job list at process creation on Windows 10+, so atomic association is under evaluation. No workaround is assumed correct before implementation and tests.
- The first atomic helper implementation used native creation-time Job/handle lists and a suspended primary thread and passed 2,368 Windows CPU tests/17 expected skips at 85.13% branch coverage. Independent QA then reproduced exception-path cleanup gaps: `close()` could leave handles/streams open after a termination or wait error, and post-create rollback did not prove kill/reap before returning. A primary-thread handle close was unchecked, and concurrent spawns sharing one Job need an enforced one-child invariant. The helper was returned for repair; no call site was switched and no model/GPU run followed.

## 2026-09-23: Qwen-Image-2.1 package preflight and genuine-flow boundary

- The scoped [Qwen package task](tasks/archive/closed-20261231/QWEN21_PACKAGE_CLOSURE_TASK.md) pinned an exact official/community package identity and acquired only 18 official metadata files (15,996,016 bytes) into ignored project-local storage, with offline verification. Community text-encoder/VAE header names do not directly match the official indexed layout: 352/750 encoder names and 0/238 VAE names match exactly. This is a demonstrated direct-load blocker, not evidence that a carefully verified remap is impossible. To avoid an unjustified 14.63 GB acquisition and idle resource use, the large component weights and GPU inference remain unstarted pending complete key/shape/dtype/quantization closure and independent QA. Artifact verification alone does not advertise an editor route.
- The [genuine correction runbook audit](tasks/archive/closed-20261231/R1_E2E_RUNBOOK_AUDIT.md) mapped the actual durable jobs API and trusted review/authorization seams. C06 cannot be continued as a frozen-plan test: its Qwen/Gemini planning did not produce a valid reviewed plan, and its original 3/3 Gemini planner ceiling was spent. The one remaining Gemini image-edit allowance is a different budget. The user then approved three additional Flash-Lite planner logical calls, raising the cumulative authorized ceiling to six while leaving all historical charged attempts and the image-edit cap intact. Phase A code/profile/test work is complete but the real ledger has not yet been migrated; an independent review and controlled migration gate run before any paid fallback. A fresh Qwen-first automatic case may use the new allowance only after that gate, while a distinct human-reviewed frozen plan can exercise downstream integration without claiming automatic planning success.

## 2026-09-23: Windows extended-drive path spelling and R1 live-probe gate

- The new live probe initially lowered aggregate branch coverage below the unchanged 85% gate. Meaningful CPU tests of tamper, child failure/unload, Job ownership, resource admission, parent report and CLI failure paths raised the final Windows aggregate to 2,320 passes/16 expected skips and exact 85.056283% branch-aware coverage. Full static/compile/dependency checks passed. Commit `11c98a8` was pushed, and Actions run `35840657909` passed Windows/Ubuntu Python and both frontend jobs; this is CPU/contract delivery, not real-image quality certification.
- A separate concurrent artifact-bootstrap regression intermittently raised `ProjectPathError` despite both threads targeting the same project. Traceback showed Windows `Path.resolve` sometimes returned `\\?\D:\...` for `.tmp/model-bootstrap` while the project root used `D:\...`. The path validator now removes only the drive-letter extended prefix for comparison after real resolution, returning the original resolved target. It does not strip UNC/device prefixes, bypass traversal or change configured paths. The targeted bootstrap case passed 40 repeated Windows runs and the four-job Windows/Ubuntu CI. See the [configuration-gated PM task](tasks/archive/closed-20261231/R1_PM_WINDOWS_EXTENDED_PATH_TASK.md).

## 2026-09-23: Private FLUX reference-bearing GPU evidence

- The generated, test-owned alpine-lake source and distinct twilight/roof references were copied as 512x512 RGB PNG fixtures under ignored `runs/flux2-multiref-fixtures/`. A bounded Windows Job-owned probe ran three separate exact Q4_K_M/WeeLLM native-mask calls with the same neutral prompt and seed: A only, B only and A+B. See the [live task and configuration audit](tasks/archive/closed-20261231/R1_FLUX_MULTIREFERENCE_LIVE_TASK.md) and ignored v3 report. The first v1 prompt named both target attributes, so it was confounded and is not proof of reference influence.
- Independent visual review found A changed twilight only, B changed the cabin roof only, and A+B combined both; raw hashes and current implementation/config hashes match. Peak board allocation was 4,330 MiB, peak process-tree RSS 15,457,935,360 bytes, and GPU returned from 0 to 0 MiB after child teardown. This supports genuine reference influence for one/two extras in this exact private runtime, not a model-wide maximum or service/full-flow claim.
- A+B added foreground boulders and altered shore detail, so its preservation/naturalness review failed. The full-white-mask ablation is a capability probe, not a C06 quality pass. The configured three-extra limit is provisional and untested live; prior private base/service/HTTP reports are stale. Linux live probing fails closed pending robust child containment, and private rights authorization remains operator-trusted rather than server-verified. A narrower-mask quality trial and service/HTTP qualification remain necessary.

## 2026-09-23: R1 FLUX ordered-reference CPU implementation

- Commit `197ddc2` was pushed to `main`, and Actions run `35835548978` passed Windows/Ubuntu Python plus both curator frontend jobs. This closes the CPU cross-platform delivery gate for the ordered-reference contract only; no reference-bearing model run, quality review or production rights proof was created by CI.
- The exact installed Diffusers 0.40.0 native-mask path has a list-valued `image_reference` argument. It accepts source and mask in the same call, but source inspection does not establish a resource-safe maximum or output quality. The configured three-extra ceiling is provisional and counts SOURCE as the fourth conditioned image under the conservative BFL interpretation; it is not a live-qualified maximum.
- Normal FLUX/C06/SDXL route capabilities stay at zero. Only the explicit private evaluation route can create a distinct positive experimental capability; source/config changes make the old private GPU/HTTP reports stale. Fresh base, service and HTTP qualification must precede a later real reference-bearing trial. The current CPU tests use tiny synthetic images and a call spy only.
- Editor request schema `0.2` carries ordered ID/role/hash metadata and separate multipart reference parts. Version `0.1` rejects references. Strict soft overflow and hard overflow stop before compute; warning overflow forwards every reference and attaches a reason code to the editor result. The service bounds individual and aggregate bytes/pixels and the worker frame.
- Exact Diffusers `prepare_image_latents` can reinterpret a reference list as per-sample images when reference count equals prompt batch size. Positive-reference inference therefore rejects multi-request batches; the private service rejects a second reference caller with explicit capacity status. Future safe batching requires separate source-level design and live qualification. Mixed aspect ratio reference preprocessing may crop; no raw reference pixels are pasted into a candidate.
- A direct private-service caller can self-attest reference property-copy scope in v0.2 metadata. An empty `allowed_transfers` tuple remains valid and distinct from asset-use rights. The service and FLUX backend reject context/negative/verification-only roles; direct private evaluation assumes separate operator approval for asset use. Private metadata is not independent legal or curator rights certification.
- The frozen-bundle editor-role set is now shared with support assembly and the private service, so context/negative/verification-only references stop before segmentation or inference. Completed private FLUX results carry an ordered ID/image-ID/role/hash manifest in raw candidate provenance; client, service and replay validation compare it with the request. It proves byte/identity submission order, not model attention or output quality.

This file must be updated continuously during implementation. It records decisions beyond the specification, necessary deviations, tradeoffs, rejected alternatives, risks and anything the user needs to know. Do not wait until final delivery to reconstruct the history.

## 2026-09-23: R1 resumed; Qwen and pixel-exact remain queued

- The user additionally authorized selecting the reasoning-effort level per delegated task. Future assignments record difficulty, model, explicit effort and rationale; the PM adjusts effort to the task's uncertainty/risk rather than assigning one level to an entire model family. Active agents with no explicit override are not retroactively labelled with a particular effort.
- The user subsequently authorized implementation and real end-to-end testing. GPT-6 Sol owns hard R1 Python/coverage/configuration closure, GPT-6 Luna owns bounded frontend Playwright closure, and the PM owns integrated review and documentation. The earlier same-day policy-only and 2026-09-21 pause entries below are historical checkpoints, not the current execution state.
- R1 remains `TESTING` until at least 85% aggregate branch coverage, all static and browser gates, configuration audit, reviewed delivery and Windows/Ubuntu CI pass. Qwen-Image-2.1 and `pixel_exact` are approved but queued in `PLANNING` behind that baseline; no new model acquisition or GPU/editor/cloud call has occurred in this resume checkpoint.
- The `deterministic_composite` exception was made explicit in synchronized agent rules: the user selects it, raw output remains separate, exact source/mask/raw/final hashes are retained, and zero outside-mask decoded-pixel mismatches are independently verified. This does not certify native editor preservation. The alternative `native_only` route still needs exact runtime evidence.
- Existing real C06 source and raw SDXL/Gemini candidates were inspected for E2E preparation. The SDXL image visibly replaces the house and much of the setting; Gemini more closely preserves the scene but changes canvas. Those remain negative acceptance evidence, and the last legacy paid image allowance is not spent automatically.
- A historical local `.coverage-r1-gap` diagnostic file appeared as untracked because `.gitignore` matched only the exact `.coverage` filename. The ignore rule now covers `.coverage*` so coverage variants cannot be accidentally staged; the diagnostic file was not deleted or modified.
- The active Sprint 6 corpus plan now reflects the user's later decision: exactly 400 source-bound records across Vietnamese police/army/navy uniforms, Hanoi and other landmarks, and varied foods. Earlier 300-800/two-domain wording was a superseded proposal. Category distribution remains evidence-driven, with no inferred quota; no item is marked active without human curator review.
- The resumed local frontend gate passed typecheck, lint, 40 Vitest tests, build and five Playwright workflows using an explicit project-local Chromium build 1161. The official Playwright installer downloaded the archive under `frontend/.tmp` but stalled at extraction on this Windows host. Manual extraction into `frontend/.cache` plus `PLAYWRIGHT_EXECUTABLE_PATH` enabled the workflows; default startup still lacks the expected headless-shell and winldd artifacts. This workaround is reported as such, not as a passing installer or as live image-correction E2E.
- Independent frontend QA flagged that the executable override was previously unconstrained. The PM amended the frontend task Configuration impact, validated the resolved file under the project-local browser cache, rejected empty/missing/outside paths in two new automated tests, and reran typecheck, lint, 42 Vitest tests, build and five Playwright workflows. This closes the override escape without claiming the default installer is repaired.
- After the correction owner reported full-tree Ruff formatting gaps outside its assigned files, the PM applied formatter-only changes to eight non-overlapping editor/reference/knowledge-qualification files and verified focused Ruff and Flake8 pass. No runtime behavior or configuration value was intentionally changed by formatting; integrated tests remain pending the knowledge P2 handoff.
- The post-P1/P2 integrated Windows Python run passed 2,075 tests with 13 expected platform skips, but its 84.41% branch-aware coverage failed the unchanged 85% release gate. Static Ruff/format, Flake8, strict source mypy, compileall and `pip check` had passed before the latest test-only additions. Independent GPT-6 Luna/medium config/model-artifact QA, GPT-6 Sol/high correction-API QA, and PM-owned bounded artifact/resource-probe tests now exercise additional fail-closed paths; focused tests pass, and the stable aggregate is being rerun. No model, cloud or credential operation was needed for this QA.
- PM corrected stale top-of-file status/snapshot text that still described the 2026-09-20 pause and earlier test counts. Historical checkpoints remain below with their dates; current state is R1 `TESTING`, Sprint 5/Sprint 6 `TESTING`, Qwen-Image-2.1/`pixel_exact` queued.
- The next integrated run passed 2,098 tests and reported a conventional rounded `85%`/exit zero, but the JSON's exact branch-aware total is 84.555666%. Because the written release requirement is at least 85.0%, the PM did not promote this display-rounding pass into acceptance. Separate hard durable-store and medium editor-report QA continue against meaningful failure paths; the test threshold and coverage scope remain unchanged.
- To make the gate machine-readable rather than relying on JSON inspection, `pyproject.toml` now sets coverage report precision to two decimal places while retaining `fail_under = 85`. Re-reporting the same data displays 84.56% and exits 2, as intended. This is test instrumentation only, not a runtime configuration or lowered standard.
- Independent adversarial QA and PM follow-up extended correction-store/API, artifact/acquisition, editor-evidence, resource-probe and configuration tests. One Windows full run uncovered a test-only Qwen replica race: the fixture asks the OS for an ephemeral port that can be too close to 65535 for four replicas. The test now pins the valid boundary port 65532 and still rejects overflow at 65534; no runtime port allocator changed. The stabilized full Windows run passes 2,181 tests, 13 expected platform skips and exact 85.057862% branch-aware coverage. See `tests/R1_TEST_REPORT.md`; CI and image quality remain open.
- Commit `a903ce3` was pushed to `origin/main`. First Actions run `35802237758` passed both frontend jobs but exposed four Ubuntu and three Windows Python test failures while both measured coverage above 85%. For the symlink swaps, one security layer detects directory identity change before the lower path-link detector, so the tests now accept only those two exact fail-closed causes and still assert no external artifact. On Linux, a same-size staging replacement yields content-change rather than path-change detection; both reject publication. The Qwen planner cutoff assertion failed on floating representation of exactly 0.015 seconds and now uses a 1-microsecond tolerance while retaining its upper deadline, with 20 focused repeats. Independent Sol/high is still verifying that the external embedding close-timeout failure is a test event-order race rather than premature runtime release.
- Independent Sol/high confirmed the close-timeout test race by inspecting source event order: `client._close_task` is allocated before the configured 10 ms deadline. Releasing a blocked transport immediately after allocation could make close finish normally. A deterministic event at `_drain_close_task` entry now proves deadline cancellation and pending physical ownership before release; the focused test passed 21 Windows runs. No runtime implementation or operational setting changed. A second cross-platform CI run is required; Windows evidence alone cannot certify Ubuntu.
- Hotfix commit `0840443` was pushed. Actions run `35803231828` passed both frontend jobs and Windows Python (2,193 passed, one skip, 85.05% coverage). Ubuntu reached 85.07% with 2,188 passes/five skips but one test read a tampered staging temp after Linux had legitimately removed it during fail-closed cleanup. The test now confirms tampered bytes within the injection hook, still requires a rejected publication and absent final artifact, and only reads/unlinks the temporary if retained. Focused local test and lint pass. Third CI observation is required before claiming cross-platform acceptance.
- Commit `988533e` was pushed; Actions run `35803745999` passed all Windows/Ubuntu Python and Node 24 curator jobs. Ubuntu Python had 2,189 passes/five skips and Windows Python 2,193 passes/one skip, both 85.07% coverage. This validates the deterministic baseline, not production image quality.
- Immediately after that CI gate, PM traced the approved C06 route and found that `correction_production_from_settings` explicitly rejects any route not `project_editor_v1`/`sdxl_inpainting` at lines 303-306, while `_load_route_capabilities` only loads SDXL at lines 523-538. The generic coordinator and separate FLUX/Gemini components are therefore not sufficient: the durable production service cannot yet execute the approved SDXL -> FLUX -> evaluation-only Gemini sequence. This is a release-blocking R1 reachability defect, not merely a missing YAML profile. An independent Sol/high read-only audit is assigned before a configuration-gated runtime task. R1/Sprint 5 remain `TESTING`; no model or paid call is started to conceal this gap.
- The independent [route audit](tasks/archive/closed-20261231/R1_ROUTE_REACHABILITY_AUDIT_TASK.md) completed without runtime/model/cloud work. It additionally found one global `editor.local` cannot represent two local backends, external project-editor configuration cannot compose, cloud protocols are rejected in the candidate factory, the executor never constructs Gemini or consumes the image ledger, unsupported/prohibited outcomes can advance incorrectly, and soft-guide verification lacks approved support-mask diagnostics. The implementation plan now separates named local route composition from the dependent cloud/progression repair. GPT-6 Sol/high owns the first slice under [a pre-edit configuration brief](tasks/archive/closed-20261231/R1_LOCAL_EDITOR_ROUTES_TASK.md). Neither private FLUX reports nor hosted Gemini evaluation may be represented as production capability; prior C06 failed candidates stay negative evidence.
- The local-route owner confirmed private FLUX qualification lacks a normal durable service capability, so merely accepting its route in the coordinator would be a false success. The owner is implementing exact named SDXL/external bindings and preserving fail-closed FLUX setup pending a separate private-evaluation service boundary. A second, disjoint GPT-6 Sol/high [candidate-progression task](tasks/archive/closed-20261231/R1_CANDIDATE_PROGRESS_TASK.md) addresses safe zero-call skips, unsafe failure advancement and durable redacted evidence. Both have pre-edit Configuration impact and no paid/model action.
- The candidate-progression owner completed the scoped slice: both modes now check exact route authorization before support, persist confirmed unsupported with zero editor calls, stop ambiguous/provider/budget/rights/canvas/cleanup outcomes, and require human rejection after uncertain visual failure. Typed raw provenance is retained. The owner's 47 focused CPU tests, Ruff and strict mypy passed; PM independently reran the 47 tests. Separate artifact and candidate writes can leave an orphan report on interruption, but restart recovery pauses the job rather than replaying a call; the known non-atomicity remains documented. See [the configuration audit](tasks/archive/closed-20261231/R1_CANDIDATE_PROGRESS_TASK.md). No live quality claim follows.
- The named-route owner completed exact per-route settings/client/managed-server selection, versioned hash-bound external capability evidence and explicit external backend/provider/model/runtime revision comparison. Private FLUX still fails closed because its only qualifying service is not a durable evaluation boundary. The prior SDXL report's config hash is `9ef134c4f479ba6095d15cabbc2af8dbf7a38077b83de42ebf90f0b1d573d1f0`, versus current `31f7ffecebebf4334d3849e6676f1018ed00dcb6191caf2744237f4cc859f2cb`; excluding the later `max_prompt_characters` field exactly reproduces the stored hash. PM did not alter the report or loader and will require a new bounded live qualification. Owner-focused 210 CPU tests passed. PM's integrated Windows run passed 2,207 tests/13 expected skips/85.06% branch coverage, with Ruff/format, Flake8, strict mypy, compileall and pip check green. Independent QA and fresh CI are still open; no GPU/cloud/secret call occurred. See [local route audit](tasks/archive/closed-20261231/R1_LOCAL_EDITOR_ROUTES_TASK.md) and [test report](tests/R1_TEST_REPORT.md).
- Independent GPT-6 Sol/high QA found no new P0/P1 in the inspected route/progression diff but reproduced two P2 config defects: raw URL comparison admitted `/v1` and `/v1/` aliases of one service, and duplicate nested managed service IDs failed only when the runner started. PM completed the bounded [configuration task](tasks/archive/closed-20261231/R1_PM_CONFIG_P2_TASK.md), reusing `validate_base_url` for canonical endpoint uniqueness and rejecting duplicate IDs in `EditorSettings`, including profiles without correction. The named-route/config focused suite passed 124 tests, with Ruff/format, Flake8 and strict source mypy green. The full post-fix suite and CI remain separate gates. QA also noted the dedicated two-managed C06 example remains pending the private FLUX service; no profile-only shortcut can close that gap.
- The final post-P2 Windows Python integration passed 2,210 tests with 13 expected platform skips and exact displayed 85.07% branch-aware coverage; the separate precision-two threshold report exited zero. Full Ruff/format (230 files), Flake8, strict mypy (105 source files), compileall, pip check and `git diff --check` passed. This is local deterministic evidence only; fresh Windows/Ubuntu Actions and live FLUX/Gemini/C06 quality gates remain open.
- Commit `f5082d3` was pushed, but Actions run `35807603069` is red because one pre-existing Windows API deadline test asserted a slow importer had finished even when the request expired before starting that importer. Ubuntu Python and both frontend jobs passed; Windows had 2,221 other passes and 85.07% coverage. Inspection found an adjacent runtime race: `_OwnedRequestOperations.run` created an owned task before checking `remaining <= 0`, so an expired request could later start a mutation. PM moved the existing deadline check before task creation and closes the unstarted coroutine on expiry, then changed the test to require no side effect if never started or physical completion if started. The API suite passed 39 tests and the two deadline cases passed ten repetitions. No operational timeout/capacity changed; full post-fix CI remains open. See [the configuration audit](tasks/archive/closed-20261231/R1_REQUEST_DEADLINE_RACE_TASK.md).
- Final post-fix Windows integration passed 2,210 tests/13 expected platform skips/85.07% coverage, with separate 85% threshold exit zero; full Ruff/format, Flake8, strict mypy, compileall, pip check and diff check passed. This still needs a new Windows/Ubuntu Actions matrix. Private FLUX and Gemini agents completed source-backed design/configuration-impact briefs without runtime edits, service startup, GPU work, paid calls or secret access. The private FLUX design explicitly requires fresh `private_gpu_live` mask and two-caller reports after service-path edits, plus a separate two-HTTP-caller live service gate; old in-process reports do not certify the new ASGI path.
- Hotfix commit `14b4532` was pushed. Actions run `35808703939` passed Windows Python (2,222 passes/one skip/85.08%), Ubuntu Python (2,218 passes/five skips/85.06%) and both Node 24 curator jobs. This closes the deterministic cross-platform gate after the request deadline fix. It does not close private FLUX/Gemini/C06 quality, stale SDXL evidence or the 400-record Sprint 6 curator gate. GPT-6 Sol/high has resumed only the private FLUX CPU implementation; GPT-6 Luna/medium has begun a read-only corpus source/rights inventory. No new GPU/model/paid call is implied.

## 2026-09-23: Future agent model assignment updated

- User decision: delegate easy and medium tasks to GPT-6 Luna, hard tasks to GPT-6 Sol, and use GPT-6 Astra only after Sol has attempted the specific task and documented why it cannot complete it. The PM still completes small, low-risk work directly.
- Updated the synchronized root rules, the agent task template, the active implementation plan and project snapshot. Previous GPT-5.6 task records and Luna replay evidence retain their historical model identities.
- The [official OpenAI model list](https://developers.openai.com/api/docs/models) confirms the exact `gpt-6-luna`, `gpt-6-sol` and `gpt-6-astra` identifiers as of this inspection. This is documentation of agent routing, not evidence of a model run or a change to the correction pipeline.
- R1, Sprint 5/Sprint 6 and Qwen-Image-2.1/`pixel_exact` remain paused or in their recorded testing state. No new implementation authorization was inferred from the assignment request.

## 2026-09-21: Qwen-Image-2.1 and pixel-exact work planned but paused

- The user selected Qwen-Image-2.1 Q4_K_M as an additional real editor candidate and a separate WeeLLM-backed development microservice, with SGLang Diffusion and vLLM-Omni retained as independently qualified external deployments.
- Official evidence caps the model at ten total condition images, not fifteen. Because correction has one mandatory source image, the route may expose at most nine additional references and only after the exact runtime exercises that count; current runtime-specific lower limits take precedence.
- The planned component package pins the official base, community Q4_K_M transformer, int8 Qwen3-VL text encoder, BF16 VAE and WeeLLM source revision. The package is roughly 14.63 decimal GB before configuration/cache/output artifacts, so the GGUF alone is not represented as a runnable model.
- The Qwen Research License is non-commercial without separate rights, and WeeLLM still lacks repository license text. The managed route therefore remains private evaluation evidence and cannot silently become production-eligible.
- The Qwen service and the previously approved `pixel_exact` strategies are combined in the future plan but remain separate from the paused R1 baseline. No dependency, model, service, secret, provider or GPU action is authorized until the user says `start`. See [N016](docs/note/N016-qwen-image-2-1-weellm-service-planning.md).

## 2026-09-20: R1 production-reachability remediation started

- The user approved implementation after an independent reachability/configuration audit found that several real component implementations were not reachable through a production composition root.
- Sprint 5 and Sprint 6 remain `TESTING`. The remediation must not convert component, mock, replay or Gemini-only evidence into a local production-flow pass.
- Work is split into durable correction jobs/candidate coordination, deployable SAM/editor service and CLI paths, concrete knowledge/external-embedding composition, PM-owned shared configuration integration, and later independent QA.
- Three task briefs record Configuration impact before runtime edits. Shared `config.py` and profiles are PM-owned to prevent concurrent merge conflicts and inconsistent operational defaults.
- Cloud calls, credential access, artifact acquisition and heavy inference are deferred until the deterministic path, durable accounting, configuration audit and CPU gates pass. Generated ordinary/adversarial images will then be used for bounded full-flow evidence with raw outputs retained.
- Inspection of the pinned Uvicorn implementation found that its concurrency gate rejects when the current connection or task count is already equal to `limit_concurrency`. Managed SAM/editor, embedding, and knowledge runners therefore reserve one protocol bookkeeping slot beyond the configured application request capacity; each application scheduler remains the authoritative bounded admission layer. This keeps the configured request capacity reachable instead of rejecting its last connection at the server boundary.
- Independent QA found that the first R1 replay importer accepted hash-valid non-image bytes and compared only planner identity, prompt and source hashes before combining planner and visual evidence. The importer now validates encoded image headers and exact geometry, derives the execution request ID and every visual requirement, preservation, knowledge, region and reference assignment from the reviewed plan, and binds each reference ID to a separately reviewed content hash. Replay evidence remains evaluation-only.
- Reference role text is now part of the reviewed replay identity, and requirement assignments are limited to the ordered intersection of requirements actually bound by an edit and the trusted allowlist. Reference-to-preservation assignment is left empty in both live composition and replay because the current plan contract has no authority edge for that relation; edit co-occurrence is not treated as evidence.
- Gemini transport retries now treat only an explicit HTTP 429 as retry-safe. A 5xx may be returned after provider dispatch, so 500/502/503 stop after one attempt just like timeout or connection ambiguity; the durable ledger preserves the spent logical call and transport attempt.
- Independent QA found that editor HTTP admission and its deadline began only after multipart upload. The editor endpoint now acquires bounded admission before streaming, applies one deadline across upload, validation and compute, passes only the remaining budget into the managed service, and waits for owned compute to drain before releasing the endpoint lease. A slow-stream regression proves timeout and lease recovery.
- Managed editor qualification no longer verifies a path and then reparses that path. The server opens each evidence file once, performs a bounded read, checks the configured digest, and passes those exact bytes into the qualification parser. This removes the replace-between-hash-and-parse race for capability and concurrency reports.
- Integration and independent QA rejected several false-green paths before live testing: whole-corpus single-batch embedding despite a 32-input service limit, non-drained shielded knowledge builds, direct external-credential reads outside `SecretLoader`, non-atomic snapshot activation/idempotency, correction background admission after HTTP 202, missing actor ownership, local-only reference projection reused for cloud candidates, and ineffective thread timeouts. These findings remain blocking until fixes and regressions pass.
- The exact Qwen3-Embedding-0.6B snapshot was acquired through the project bootstrap and passed bounded Windows/RTX 5070 qualification. Earlier attempts exposed float16 normalization, retained cuBLAS workspace, false input-count concurrency evidence, retained host working-set pages, missing source identity and an evidence-publication race. Current qualification v9 uses evidence schema v3, binds the exact managed-runtime implementation hash, proves two independent callers in one compatible microbatch, passes four semantic pairs, records NVIDIA driver 616.92, returns allocated/reserved CUDA memory to zero and returns process RSS within the configured tolerance. This does not satisfy the 400-record retrieval benchmark.
- Managed SAM service bind, port, backlog and lifecycle settings are now profile-required rather than instantiated as hidden source defaults. Direct unit-test construction uses an explicitly labelled test-only factory; omission fails before runner composition.

## 2026-09-19: Sprint 6 knowledge sources remain draft until human review

- Added [N014](docs/note/N014-sprint6-knowledge-and-embedding-sources.md) to pin the managed Qwen3 embedding identity and record the initial official legal and Hanoi heritage sources.
- The upstream multilingual claim is discovery evidence, not a Vietnamese quality result. Project metrics remain blocked on the labelled benchmark.
- Automated source processing may create traceable `draft` or `needs_review` records only. It must not manufacture facts, infer reuse rights or activate records to satisfy the 300–800 pilot target.
- Official source text and linked images have separate rights decisions. Missing cloud/editor/display permission remains deny-by-default.

## 2026-09-19: Managed Qwen embedding backend remains offline and artifact-bound

- Added the concrete factory behind the Sprint 6 managed embedding scheduler. It verifies the complete pinned `Qwen/Qwen3-Embedding-0.6B` snapshot before importing optional runtime libraries and never downloads, trusts remote code or uses an ambient cache.
- The pinned model-card behavior is explicit: configured detailed query instruction, left padding, bounded tokenization, last-token pooling, configured Matryoshka truncation and L2 normalization. Attention implementation, token limit and resource-probe deadline are required configuration rather than hidden operational defaults.
- Resource admission checks current host RAM and selected-device VRAM against configured budgets and a dtype-aware weight floor. This is fail-closed startup evidence, not proof that maximum batch/sequence shapes fit or that physical GPU memory releases correctly.
- `26` injected CPU tests pass with one Windows symlink-capability skip; focused Ruff, Flake8, strict mypy, compileall, `pip check` and diff checks pass. No model, GPU, network provider or secret was used; live/quality certification remains open. See [N015](docs/note/N015-qwen3-embedding-managed-backend.md) and [the task audit](tasks/archive/closed-20261231/S6_02_MANAGED_QWEN_BACKEND_TASK.md).
- Reviewer P1 removed two ignored-limit paths: managed embedding now requires `worker_count == len(device_ids)` at profile and runtime boundaries, and knowledge imports require `max_records <= max_records_per_transaction` while commits remain atomic. The dev, Linux/H200 and external example profiles all declare `1000` for both record limits; a non-default `777` pair and inverted-limit failures are tested.

Release 0.10 includes the Sprint 1 foundation, Sprint 2 Qwen vision audit and Sprint 3 SAM 3 segmentation implementation. Earlier proposal and corrected-failure entries remain historical decision records.

## 2026-09-11: English documentation and synchronized agent rules

**Context:** The user requested English repository content and complete rules in both AGENTS.md and CLAUDE.md, while conversational replies follow the user's language.

**Decision:** Translate/rewrite all active repository prose and runtime prompt instructions in English, preserve the correction requirements, and make both root rule files byte-identical. Preserve non-English data only where the task needs exact input text, names or multilingual fixtures.

**Tradeoff:** Duplicated rules are easier for different agent entrypoints to discover but can drift. Add a synchronization check. Runtime prompt wording changes, so IDs advance to V06; application wire schema remains 0.5.

**Evidence:** Latest user instructions; supplied v0.5 files. No new model/API inference. See [N002](docs/note/N002-v06-working-decisions.md).

## 2026-09-11: Separate CPU testing from GPU validation

**Context:** The user explicitly described the coding environment as CPU while earlier identifying a separate 8GB GPU and later H200 target.

**Decision:** Require bounded CPU tests and configurable user-run Single-GPU/Multi-GPU smoke deliverables. Keep live integration and quality gates pending until real evidence exists. Training rules are conditional on a future training task; the current project remains inference-only.

**Tradeoff:** Complete code and good CPU tests do not establish GPU correctness, model quality or SLA. Reports must distinguish these levels rather than hiding unavailable hardware.

## 2026-09-11: Model paths, dependency naming and Git delivery

**Decision:** Default all local model components and caches to the project, accept explicit per-model paths, and implement permitted supported downloads as setup/bootstrap. Invalid explicit paths fail. Keep a canonical runtime dependency manifest when code is implemented, respecting an existing intentional singular filename only through a documented strategy.

**Decision:** Include confirmed/authorized GitHub commit-and-push as the coding agent's delivery step, without guessing a remote or publishing in this documentation task. Exclude Co-Authored-By trailers from new commit messages without falsifying identity or removing legal notices.

**Tradeoff:** Additional path/capability/permission checks are necessary to avoid accidental global caches, hidden model changes, secret leaks and unsafe publishing. The original release 0.6 packaging did not itself prove a push; the later project-local artifact-rule change was delivered on `main` as commit `2d800b3601c4e44045b6d3ed63b5514689417225`.

## 2026-09-11: Confirmed upstream and project-local service boundary

**Context:** The user clarified that upstream provides the original prompt and generated image, with an optional enhanced prompt in an arbitrary caption representation. VLM, diffusion/editor and embedding workloads should run as separate microservices, while every project-managed artifact remains under this project root.

**Decision:** Treat the repository as a monorepo service boundary. Services may be separate processes, ports and isolated project-local environments, but no external-artifact ownership exception exists. Preserve raw prompts, keep enhanced text non-authoritative and reject paths that escape the root after normalization and link resolution.

**Tradeoff:** Service isolation improves runtime independence but adds lifecycle, capability-discovery and GPU-residency coordination. On the 8 GB development GPU, heavy services will normally need sequential leases until measurements prove safe overlap.

**Evidence:** User confirmation and [N004](docs/note/N004-service-runtime-and-quality-gates.md). No runtime was installed or executed.

## 2026-09-11: Reference architecture and quality proposal

**Context:** Reference data includes hierarchical and faceted cases such as uniform seasons/ranks/components and places/landmarks. The user requested deep research before implementation and confirmed `pixel_exact` terminology.

**Proposal:** Use typed concept/evidence/decision graphs, deterministic applicability and rights gates, requirement-level bindings and default-deny visual transfer. Add a context-only reference role so contextual evidence cannot silently become a binding visual standard. Evaluate retrieval, applicability, mandatory coverage, abstention, naturalness and preservation separately. Treat strict `pixel_exact` as a capability gate, not a similarity score.

**Tradeoff:** This design prefers review over false binding and may reduce automatic coverage until a curated, versioned, licensed knowledge base exists. The proposal is not yet an implemented wire-schema change or user approval of a specific embedding/editor backend.

**Evidence:** [N003](docs/note/N003-reference-knowledge-architecture.md) and [N004](docs/note/N004-service-runtime-and-quality-gates.md). No index, editor or quality benchmark was run.

## 2026-09-11: Approved Sprint 1, opaque credentials and stop-on-idle resources

**Context:** The user approved the Foundation and Contracts sprint plan, required Hugging Face and Gemini keys to be loaded only by Python without agent inspection, and required CPU/RAM/VRAM consumers to stop when unused.

**Decision:** Record Sprint 1 as approved but not started. Use separate ignored `.secrets/huggingface.token` and `.secrets/gemini.api-key` files, component-scoped Python loading and direct SDK arguments without global login/export or logging. The bootstrap process uses the Hugging Face token only to acquire a gated project-local snapshot; normal SAM inference is local-only. Default every project-owned model service/worker to load on demand and unload/stop when its queue drains, including every error and teardown path. A warm pool requires explicit later approval and bounded resources.

**Tradeoff:** Direct file loading honors the user's opacity requirement but Python strings cannot be guaranteed to be zeroized; the design minimizes lifetime and prevents persistence/exposure instead. Stop-on-idle reduces resource waste and 8 GB contention but adds cold-start latency.

**Evidence:** User approval; official [Hugging Face token guidance](https://huggingface.co/docs/hub/en/security-tokens), [Hugging Face authentication API](https://huggingface.co/docs/huggingface_hub/main/package_reference/authentication) and [Gemini API-key documentation](https://ai.google.dev/gemini-api/docs/api-key). No credential was received or read and no SDK call was made.

## 2026-09-11: Sprint 1 foundation implemented and reviewed

**Task:** Implement the user-approved Foundation and Contracts sprint without accessing real secrets or running AI models/providers.

**Decision:** Retain public wire schema 0.5 and implement richer prompts/references as internal models. Use Pydantic strict models, defused XML, bounded YAML/JSON inputs, project-root path resolution, opaque service-scoped secret loading, deterministic reference gates, FastAPI/HTTPX ASGI contracts, an application-owned state/queue, and canonical sync/async stop-on-idle resource managers. Return HTTP 503 for unconfigured readiness and a prompt-redacted request-validation receipt.

**Dependency evidence:** Python 3.12.10; pinned direct manifests and a generated 38-package lock in `.venv`; project-local cache/temp/wheelhouse. Exact installed APIs/signatures and limitations are in [N005](docs/note/N005-sprint1-dependency-verification.md).

**QA evidence:** 145 passed, 2 platform skips, 87.83% coverage, Flake8/compileall/pip check/CLI doctor/offline wheel resolution passed. Ruff and mypy are blocked by Windows Application Control and are not reported as passed. See [the test report](tests/SPRINT1_TEST_REPORT.md).

**Security/resource evidence:** No real credential content was read. No model, GPU, network provider or long-lived server was used. Secret handling fails closed on unsafe POSIX modes and Windows DACL metadata; Windows decisions use an explicit owner/trustee allowlist and redacted subprocess failures. Resource tests cover success, error, timeout, cancellation, delayed cleanup and cleanup-failure retry; warm residency remains rejected.

**Gemini budget:** The user identified the current ignored Gemini credential as free-tier and will provide a billed credential only when needed. Its presence does not authorize a call or imply available quota; `allow_cloud` remains false in the development profile.

**Remaining:** Windows junction and POSIX permission validation on capable hosts; Ruff/mypy on an allowed host; all Qwen/SAM/embedding/editor/live-quality work belongs to later authorized sprints.

**Delivery:** Sprint 1 implementation commit `25f6f602d55ad6cbdef3b38a9fe198702bfc8257` was pushed normally to `origin/main`. The project state returned to `PLANNING`; no later AI-integration sprint is implied or authorized by this delivery.

## 2026-09-11: Proposed Sprint 2 Qwen vision audit service

**Task:** Produce a clear Sprint 2 plan and identify user decisions before coding.

**Proposal:** Scope Sprint 2 to the local Qwen audit path: full AuditPlan contracts/validators, V06 rendering, an explicit-local OpenAI-compatible client, a project-owned llama.cpp supervisor, artifact bootstrap/manifest controls, bounded schema repair, CPU adversarial tests and optional authorized RTX 5070 live smoke. Defer SAM, retrieval embeddings, editors and edited-image verification.

**Artifact/runtime direction:** Prefer the non-MTP third-party Unsloth `UD-Q2_K_XL` 2-bit GGUF with its same-revision F16 projector, served by a pinned official project-local llama.cpp CUDA build. This is not approved or live-tested. Exact revisions/hashes and API versions must be reverified immediately before implementation.

**Why:** llama.cpp directly matches the required GGUF/projector topology and exposes an OpenAI-compatible multimodal endpoint. The larger inspected 2-bit candidate is a reasonable first quality test within the user's quantization constraint, while F16 avoids the F32 projector's larger footprint. Quality and 8 GB fit remain experiments, not conclusions.

**Security/lifecycle:** Do not use global installation or implicit `-hf` caching. Normal inference is local-only from a verified artifact set. Do not read the Hugging Face token for a public anonymous download. Bind to loopback, disallow redirects/remote image URLs and stop the owned server when idle.

**Evidence and unresolved decisions:** See [N006](docs/note/N006-qwen35-2b-gguf-service-planning.md). User approval is needed for the third-party artifacts, prebuilt versus source-built llama.cpp and controlled download/live GPU scope. No dependency installation, model/runtime download, secret access or inference occurred during planning.

## 2026-09-11: Sprint 2 Qwen vision audit implemented and live-tested

**Task:** Implement the approved local/remote-compatible Qwen audit service, keep every project artifact local, stop all owned resources when idle and support Windows plus Linux globally.

**Artifact decision:** Pin the user-approved non-MTP Unsloth `Qwen3.5-2B-UD-Q2_K_XL.gguf` and same-revision `mmproj-F16.gguf` at revision `f6d5376be1edb4d416d56da11e5397a961aca8ae`. Pin official llama.cpp b10883/`91f6a6cf361385700bbe15981f0f39909df77498`. Windows uses verified CUDA 13.3 release archives; Linux uses a project-local static source build because the release does not provide the equivalent Linux CUDA bundle. Downloads are command-gated, staged, hash-checked and atomically promoted. The public model repository was downloaded anonymously, so the available Hugging Face token was not read.

**Transport/service decision:** Use `openai==3.13.0` with explicit base URL, zero automatic retries, disabled redirects/proxies, ordered in-memory data URLs and JSON-schema output. Managed-local mode is numeric loopback and owns the llama.cpp process. External mode accepts an explicitly authorized HTTPS endpoint on another backend with a lazily loaded project-local service credential; it cannot claim local runtime artifacts or fall back to a public provider.

**Validation decision:** Treat all VLM output as untrusted. AuditPlan validation binds exact source spans, registries, candidate/reference IDs, normalized geometry, dependency graphs, policy permissions, violated requirements and no-op/review/edit consistency. Raw responses remain private run-owned artifacts. One optional schema-repair call can correct only bounded structural errors and shares the request budget.

**CUDA finding:** The first full-GPU image request failed at CUDA synchronization while llama.cpp reasoning/template behavior was automatic. Capacity was ruled out as the simple explanation: CPU-model/GPU-projector, partial-model/GPU-projector and full 25/25 model plus GPU projector all passed after `--reasoning off --reasoning-budget 0`. The final full-GPU image-dependence test used about 2,328 MiB sampled board VRAM, not the 8 GB limit. The failure resembles upstream Qwen3.5 M-RoPE/image-position reports but is recorded as a supported hypothesis, not a proven identical root cause. CPU projector remains a slower fallback.

**Live evidence:** The final generated fox/car test returned the correct distinct subjects with 2.094-second startup and 3.281/0.703-second calls. A separate `A fox.` V06 audit was rerun after the last prompt change, recorded both current template hashes, and produced one validated satisfied requirement with `unchanged`. Both stopped the owned server and returned observed project GPU use to zero. See [N006](docs/note/N006-qwen35-2b-gguf-service-planning.md) and the [Sprint 2 report](tests/SPRINT2_TEST_REPORT.md).

**CPU evidence before the CI hotfix:** 305 passed, 2 platform skips and 85.01% branch-aware coverage after independent QA repairs and final static-type cleanup. Ruff check/format, strict mypy across 22 source modules, Flake8, compileall, `pip check`, offline artifact verification and offline wheel resolution passed. The later Linux-stub issue and current 306-test evidence are recorded below.

**Extended quality finding:** Count output improved after explicit prompt constraints, but the 2-bit model still emitted an unjustified full-frame box. It omitted the negative clause in `A fox with no car.`, collapsed `A red fox standing in a green meadow.` into one entity requirement, and looped to truncation while claiming the absent car in `A fox beside a blue car.` required no edit. Transport, raw retention and cleanup failed closed, but no structural validator can detect requirements the model never emits.

**Independent QA repairs:** The final review closed fail-open reference scopes, untrusted metadata forwarding, enhanced-prompt omission, requirement status/observation inconsistencies, edit-policy gating, raw-artifact I/O redaction, Hub/Xet cache escape, exact artifact-set verification, CPU/GPU placement ambiguity, Windows child-process cleanup, supervisor handle loss, CI failure masking and fixed-port test flakiness. The current-template AuditPlan live rerun closed the final prompt-provenance blocker.

**Proposal requiring user decision:** Keep the small Qwen model as a visual observer and supply a frozen requirement ledger from a separately evaluated text stage/upstream contract, or first test a higher Qwen3.5-2B quantization against the same fixed matrix. Do not silently substitute the model or promote this proposal to an approved architecture.

**Remaining:** Production requirement-planner decision, broader human-reviewed Qwen accuracy, Linux/H200 source build/live smoke, SAM 3, embeddings, Gemini, local editor and end-to-end quality. Do not infer those results from the basic Sprint 2 smoke.

**Delivery:** Sprint 2 implementation commit `c07bc6a48b0af875e539a235c9a1d44e23f93805` was pushed normally to `origin/main`. GitHub CLI 2.100.0 is installed but has no authenticated host, the repository is private to anonymous access and the in-app browser is signed out, so the Actions result is recorded as `not_observed`, not passed. The project state returned to `PLANNING` for the open planner-quality decision and later user-authorized sprints.

## 2026-09-12: Linux CI portability hotfix

**Observed failure:** After GitHub CLI authentication became available, Actions run `34629159276` showed the Windows job passing every step and Ubuntu failing only strict mypy. Linux ctypes stubs correctly rejected two direct `ctypes.windll` references in the Windows RSS sampler; runtime `os.name` branching did not narrow the platform-specific module surface for static analysis.

**Fix and evidence:** Resolve the optional Windows loader with `getattr(ctypes, "windll", None)` and fail closed when unavailable. Added a regression test for this capability boundary. Local evidence after the change is 306 passed, 2 platform skips, 85.03% coverage; Ruff check/format, strict mypy across 22 modules, Flake8, compileall and `pip check` pass. Hotfix commit `0f1179a95de00a5ee9024d2f2a43c3f77fa3ad79` was pushed normally. Actions run `34629947969` then passed every step on Ubuntu in 48 seconds and Windows in 1 minute 9 seconds. No model, GPU, secret or cloud service was used for this hotfix.

## 2026-09-12: Proposed Sprint 3 SAM 3 segmentation service

**Task:** Produce a detailed Sprint 3 plan and identify user decisions before writing SAM code.

**Proposal:** Scope Sprint 3 to real Transformers image concept segmentation, original-canvas masks, conservative instance selection, deterministic edit-support composition, job-scoped vision-feature reuse, managed/on-demand lifecycle, optional external HTTPS transport and bounded RTX 5070 live evidence. Defer editors, embeddings, video, training and the open Qwen requirement-ledger decision.

**Artifact/dependency direction:** Prefer only the Transformers-compatible files in gated `facebook/sam3`, with planning-time revision `3c879f39826c281e95690f02c7821c4de09afae7`; exclude duplicate native `sam3.pt`. Use a dedicated project-local service environment. Transformers 5.17.0, PyTorch 2.14.0 and TorchVision 0.29.0 are current planning candidates, not tested locks. Begin with documented 1008-pixel eager SDPA inference and BF16 as the first GPU candidate; custom resolution and compilation require separate parity evidence.

**Contract decision proposed:** SAM returns bounded candidates, original-size masks, boxes/scores and provenance. Trusted application logic selects by ROI/identity or returns review; confidence alone does not establish identity. Existing masks, host subregions, placements and global support remain distinct. An empty SAM response does not prove absence.

**Evidence and decisions:** [N007](docs/note/N007-sprint3-sam3-transformers-planning.md) records official API/source/model/license evidence and five user gates. No dependency, model, credential, GPU or service was used during planning.

## 2026-09-12: Sprint 3 decisions approved and implementation started

**User decisions:** Gated model access is accepted; controlled download and bounded RTX 5070 live testing are authorized; external service support and conservative candidate selection are required. Reuse the root `.venv` to avoid duplicate packages and split only on demonstrated conflict. The service must support concurrent calls rather than an eligible workload completing strictly one-by-one. Generated fixtures should cover ordinary and edge cases. All live resources stop immediately after the queue drains.

**Global service clarification:** Any stage may call an explicitly configured compatible external service and does not have to be self-deployed or localhost. Managed and external modes share versioned request/response, capability and concurrency contracts. External services cannot depend on project filesystem paths; the client cannot claim ownership of remote artifacts or silently fall back to another provider.

**Interim live evidence and correction:** The first real Windows/RTX 5070 SAM run passed six functional cases and a compatible two-request micro-batch. Scheduler workers drained and the CLI process exit returned observed board memory to the 0 MiB baseline. However, samples after logical adapter unload still showed roughly 3.85 GB process RSS, so an independent reviewer correctly rejected the initial `service_stopped` claim. Cache clearing/reference deletion cannot bound a hung CUDA call or prove native RAM release inside a persistent ASGI process. Sprint 3 therefore remains implementing while a transient child compute-process supervisor is added and revalidated.

**Final lifecycle and concurrency evidence:** Managed SAM now uses one transient supervised compute child per compatible batch. Bounded framed JSON IPC, Windows Job Object ownership, Linux parent-death/process-group guards, project-local offline runtime paths and finite graceful/terminate/kill/reap escalation replace the rejected in-process lifecycle. The final Windows run passed six semantic cases plus batch size two, measured 3,768,426,496 bytes peak child RSS and 2,994 MiB peak board VRAM, reaped seven of seven generations and returned child/GPU residency to zero. Cached/uncached masks reached 0.999703 minimum binary IoU. Qwen's two-slot live gate recorded 4.659 seconds of overlapping request time and stopped after the last lease. See [Sprint 3 evidence](tests/SPRINT3_TEST_REPORT.md).

**Release-review repairs:** Endpoint admission is acquired before reading an authenticated multipart body and held through response serialization; a single absolute deadline covers upload, parse, validation, the remaining scheduler wait and serialization. The lightweight parent uses lazy image headers, a configurable 16,777,216-pixel default cap and a bounded 256 KiB TIFF orientation parser; it never calls Pillow pixel load/copy/transpose, while full decode remains in the transient child. Worker output has a separately configured aggregate response budget no larger than its frame. The adapter converts only one mask at a time, retains only budgeted PNG data and returns a complete `resource_limited` query result instead of a partial candidate prefix. A defense-in-depth canonical JSON check prevents oversized result frames. Clean CPU CI installs exact Torch 2.14.0 CPU wheels from the dedicated official index so adapter tests are not skipped.

**Final CPU evidence:** 572 passed, 2 platform skips and 85.48% branch-aware coverage after the cross-platform typing regressions. Ruff check/format, strict mypy across 36 source modules on the native and explicit Linux targets, Flake8, compileall and `pip check` pass. Final Actions run `34691018333` passed the full Windows/Ubuntu matrix.

**Implementation interpretation:** Keep separate SAM requirements/platform wheel evidence while sharing the environment. On one GPU, admit calls concurrently and form compatible bounded micro-batches; across multiple GPUs, use dynamically assigned parallel workers. Return all candidate masks and let trusted ROI/identity logic select or review. Use reviewed queries for SAM evaluation so the known Qwen planner limitation does not contaminate segmentation evidence.

**Response-budget remediation:** A valid worst-case set of base64 PNG masks could exceed the child IPC frame despite request-frame checks. `worker_max_response_bytes` is now propagated into the transient child and the adapter. It reserves explicit `resource_limited` results, processes raw mask tensors by index, retains only response-budgeted PNG candidates and base64-encodes only a complete query result that fits canonical JSON. The final protocol check is a defense-in-depth frame guard. A limited query exposes no candidate prefix, so missing candidates are visible rather than silently dropped. CPU evidence: 136 focused adapter/worker/process/config tests and 185 SAM unit/integration tests passed; Ruff check/format and strict mypy passed for the changed source modules. No GPU, model download, secret or network operation was used for this remediation.

**CI addition:** Replace SHA-pinned Node 20 checkout/setup-python revisions with official Node 24 releases pinned by full SHA. Planning inspection identified checkout v7.0.1 commit `3d3c42e5aac5ba805825da76410c181273ba90b1` and setup-python v7.0.0 commit `5fda3b95a4ea91299a34e894583c3862153e4b97`; verify action metadata and hosted-runner compatibility before delivery.

## 2026-09-12: Sprint 3 cross-platform mypy remediation

**Observed failure:** The first Sprint 3 Windows/Ubuntu CPU matrix failed before its tests at strict mypy. The CPU profile intentionally installs Torch but not the optional Transformers SAM runtime, leaving the top-level `transformers` import unresolved. Ubuntu's platform stubs also correctly reject direct assumptions about Windows-only `ctypes.get_last_error` and `subprocess.CREATE_NO_WINDOW`; conditional runtime branches do not make those names visible to static analysis. `WindowsJob` instance fields also needed declarations outside its platform-gated constructor.

**Decision:** Add one narrow missing-import override for the top-level `transformers` module. It does not skip an installed package, so developer environments with Transformers retain its available type information. Declare `WindowsJob` ownership fields. Use capability lookups for Windows-only APIs. On a missing `get_last_error`, report the ordinary enumeration failure without fabricating an error code. On Windows, require a valid integer `CREATE_NO_WINDOW` flag and fail closed if unavailable; Linux still has zero creation flags.

**Evidence:** Focused adapter/process/ownership tests, strict mypy across 36 source modules, Ruff check/format and Flake8 passed. No model, GPU, credential, network or provider operation was used. The subsequent delivery and final green matrix are recorded below.

## 2026-09-12: Sprint 3 CI test and NumPy remediation

**Observed failure:** Cross-platform typing commit `38cedcd7c45bd5c1ddb0ccaf6ed4a53b6a21eb25` was pushed normally. Actions run `34690562687` passed mypy on both operating systems but failed tests. Ubuntu's `subprocess` module intentionally lacks the Windows-only hidden-window flag, making the regression fixture's ordinary monkeypatch assignment invalid. On Windows, the stalled-upload regression used a 0.05-second service deadline; its later valid recovery request returned 422 under full CI scheduling. Repeated isolation implicated inadequate fixture timing slack, but the status code alone is not proof of a production timeout. Both were test defects, not a reason to weaken runtime behavior.

**Decision:** Use `raising=False` when the test creates a synthetic Windows-only subprocess attribute. Keep the test's endpoint timeout finite, but raise that isolated fixture's deadline to 0.5 seconds and retain an outer one-second bound; include the recovery response body in a failed assertion. Pin `numpy==2.5.3` in `requirements-dev.txt` so the Torch CPU adapter path initializes without its missing-NumPy warning. The workflow still installs Torch only from its dedicated CPU index, then installs development requirements through normal PyPI; no extra index is introduced. `requirements.lock` remains the separately documented Sprint 2 foundation snapshot.

**Evidence:** The stalled-upload test passed 12 consecutive local invocations. The ASGI/process focused set passed, and the complete CPU suite passed 572 tests with 2 expected platform skips at 85.48% branch-aware coverage in 25.07 seconds. Ruff check/format, Flake8, strict mypy, compileall and `pip check` passed; local NumPy reports 2.5.3. No model, GPU, credential, network or provider operation was used. A fresh matrix remains required evidence for warning-free cross-platform CI.

## 2026-09-12: Sprint 3 final delivery

**Delivery:** CI-test stabilization commit `ce576bf9484c18397e85b8cda1055f7b6c371300` was pushed normally to `origin/main`. Actions run `34691018333` passed every Windows step in 2 minutes 51 seconds and every Ubuntu step in 2 minutes 6 seconds, including isolated dependency installation, Flake8, Ruff, strict mypy, the full CPU/coverage suite, compileall and synchronized agent rules. Log inspection found neither the Node 20 deprecation warning nor Torch's missing-NumPy warning. Sprint 3 is `DONE`; Linux/H200 live inference, external live endpoints, editors, embeddings and end-to-end correction remain future work.

## 2026-09-12: Sprint 4 scope and usage-aware PM planning

**User direction:** The next sprint should deliver more product behavior than the preceding stage-focused sprints. The PM should handle simple, bounded and low-risk fixes directly instead of creating unnecessary agent context/usage; delegation remains appropriate for hard specialist work, independent QA and meaningful parallel execution.

**Proposal:** Combine both editor adapters, capability gating, deterministic and visual verification, application-owned result gating, concurrent service behavior and a one-round executable correction flow from a reviewed frozen `AuditPlan`. This creates a useful vertical slice while keeping semantic embedding/retrieval and the unresolved Qwen 2-bit completeness problem outside the sprint. Recommend Gemini 3.1 Flash Image for broad semantic editing and SDXL Inpainting 0.1 as the first native-mask managed-local development candidate, with all alternatives reachable through the same external editor contract. See [N008](docs/note/N008-sprint4-editor-and-correction-planning.md).

**Unapproved gates:** The user must decide the local backend, local artifact/RTX authorization, permission for at most three free-tier Gemini synthetic calls and whether editing requires a reviewed plan or Sprint 4 must also add a stronger planner service. No dependencies, artifacts, secrets, cloud calls, GPU work or implementation code were used for this proposal.

## 2026-09-12: Expanded Sprint 4 and Luna evaluation simulation

**User decisions:** Approve SDXL Inpainting 0.1 as a concurrent service baseline, authorize controlled project-local model/dependency acquisition and bounded RTX 5070 testing, provide a paid Gemini key while limiting calls, and expand Sprint 4 to detailed full-flow testing. Local editor orchestration must remain backend-neutral so Qwen Image Edit and FLUX.2 adapters can be added later. The user clarified that GPT-5.6 Luna means a Codex subagent simulating the VLM during the flow, not an OpenAI API integration.

**Evidence and interpretation:** Current official Google documentation shows `gemini-3.1-flash-lite-image` supports image editing at 1K only and lists a lower price than `gemini-3.1-flash-image`; neither image model has a free API tier. Official OpenAI documentation confirms GPT-5.6 Luna can accept image input, but that API fact does not turn a Codex subagent into a deployable project service. Current FLUX.2 documentation supports a backend-neutral future-adapter design. See [N008](docs/note/N008-sprint4-editor-and-correction-planning.md).

**Decision:** Use one context-preserving Luna subagent only when fixture/candidate images exist. It emits validated, prompt/image-hash-bound AuditPlan or verification artifacts for the reviewed/replay boundary and is labeled `luna_agent_simulation`. Compare it with live Qwen on the same C01-C14 matrix. Do not spawn an agent per case and do not advertise a Luna production endpoint. The remaining pre-code gate is the contradictory Gemini wording plus approval of the proposed six-call ceiling. No implementation, model acquisition, secret access or provider call occurred.

## 2026-09-12: Sprint 4 implementation authorization

**Confirmed:** `gemini-3.1-flash-lite-image` is the default paid editor because it is cheaper than Flash Image. Flash Image is disabled without separate approval. The entire Sprint has a hard ceiling of six Gemini image-edit calls, including the soft-guide A/B pair, and ambiguous failures are never retried automatically.

**State transition:** All pre-code Sprint 4 decisions are closed. M4 and the scoped M5 vertical slice moved to `in_progress`; the overall project moved from `PLANNING` to `IMPLEMENTING`. Exact dependency/artifact inspection precedes installation and acquisition, and all agents remain bound by the synchronized project rules.

**VLM priority clarification:** Qwen3.5-2B remains the preferred VLM. Each evaluation case receives one normal call and at most one bounded schema-repair/re-evaluation call. Luna simulation is invoked only if Qwen still fails to answer, validate or cover the case's mandatory expectation ledger; the report retains the Qwen failure rather than presenting Luna as a transparent fallback.

**Future multi-GPU clarification:** Although current development and deployment descriptions each name one GPU, all self-hosted services must use every eligible configured GPU in future topologies. Independent jobs are dynamically assigned to per-device workers, compatible requests may micro-batch per GPU, and coupled scene edits are not split merely for utilization. Oversized single models need supported sharding/offload rather than replicated-worker claims. CPU simulations cover multi-device scheduling; live claims remain hardware-specific.

## 2026-09-12: Sprint 4 implementation checkpoint

**Dependencies and artifacts:** The shared project `.venv` resolves Google GenAI 2.23.0, Diffusers 0.40.0, Accelerate 1.15.0 and the existing Torch 2.14.0+cu130 stack; `pip check` passes. `requirements-editor-windows-cu130.lock` records the exact Windows runtime closure. The approved SDXL Inpainting snapshot at revision `115134f363124c53c7d878647567d04daf26e41e` was acquired anonymously through project Python, verified against its immutable 18-file manifest and promoted under `models/editors/`. The selected files total 6,941,218,469 bytes. Downloads, package caches and staging remained under the project root. This acquisition did not load the model or allocate VRAM.

**Implemented CPU boundaries:** Provider-neutral editor contracts, deterministic V06 compilation, the real Gemini Flash Lite adapter, the real Diffusers SDXL backend, managed/external editor service transport, transient per-device workers, deterministic technical verification, bounded advisory visual verification, application result gating and the one-round reviewed-plan/replay state machine are implemented. CPU tests demonstrate compatible one-device micro-batching and simulated dynamic 2/4-device dispatch; these simulations do not certify live multi-GPU inference. Native-mask and concurrency capabilities remain unadvertised until same-runtime live evidence exists.

**Evaluation fixtures:** Nine generated, non-private source/reference images cover the C01-C14 cap/version/fine-detail, lakeside structure/reflection/lighting, child activity/count, umbrella contact and crowd/instance-assignment classes. They are stored only in ignored `outputs/sprint4/fixtures/`; the committed evaluation manifest records their bounded project-local identities and expectation ledger without committing generated pixels. Prompt representation varies across natural-language, tag, JSON and XML cases.

**Current evidence and remaining gates:** The completed editor/compiler/verification/pipeline focus set passed 148 tests with one expected Windows symlink skip. The local editor focus set passed 32 tests, and its previously timing-sensitive sibling-deadline regression passed 20 repeated agent runs after bounded fixture timing repair. No Gemini request, SDXL inference, Qwen C01-C14 audit or Luna simulation has run yet. Live Windows mask polarity, quality, leakage, concurrency and complete teardown; bounded Gemini calls; Qwen-first evaluation; conditional Luna replay; full static/CPU suite; independent release review; CI and Git delivery remain required.

## 2026-09-12: Sprint 4 Windows live editor and Qwen evaluation checkpoint

**SDXL backend qualification:** The immutable v4 report at `runs/sprint4-sdxl-live/qualification-v4/` passed the real Diffusers SDXL FP16 backend on the 1,024 by 1,536 source. Empty, full, partial and exact two-item list-batch cases retained five raw candidates. Peak board use was 7,254 MiB of the reported 8,151 MiB; the child was reaped and board use returned from 0 MiB to 0 MiB. Partial cases changed the requested region more than the outside region, but visible inspection also showed semantic changes to the face. This report proves mask transport, geometry, raw output, backend batching and lifecycle only; it is not a naturalness or product-quality certificate.

**Qualification failures retained:** Earlier immutable runs document two harness defects. One placed best-effort CUDA cache cleanup before evidence persistence. The next exposed that the restricted Windows child environment omitted `PROGRAMFILES`, causing NVML initialization to fail. Evidence is now persisted before non-authoritative cache cleanup, failure codes are bounded and redacted, immutable runtime identity is captured before model load, and only the required system driver location is passed while every cache/temp/home path remains project-local.

**SDXL service concurrency:** A direct list batch is no longer accepted as service-concurrency evidence. The v2 service report at `runs/sprint4-sdxl-live/service-concurrency-v2/` records two independent caller submissions coalesced into one exact batch, pre-admission invalid-request isolation, queued-deadline sibling isolation, four admissions, three completions, zero scheduler rejections, two fully reaped transient child generations, 7,254 MiB peak board use and return to the 0 MiB baseline. Only the combination of the immutable base and service reports mints `MICRO_BATCH` capacity two; base evidence alone remains `CAPACITY_ONE`. Multi-GPU live behavior is still not run.

**Qwen-first C01-C14:** The first attempt correctly stopped before inference because ignored fixtures were outside the Qwen client's owned `runs/` input boundary. The runner now hash-verifies and stages exact copies create-only under `runs/sprint4-evaluation/inputs/` instead of widening client path permissions. The fresh live run received one response for every case, used one managed server generation with at most two concurrent calls, then stopped the server and returned board VRAM to 0 MiB. Nine outputs validated structurally but none passed the trusted semantic coverage ledger; five outputs failed through truncation or strict response validation. Only C08 selected the expected route. All fourteen cases therefore entered the user-approved Luna simulation boundary.

**Luna evidence boundary:** The first Luna input export was rejected because it included evaluation answers. The committed runner now strips requirement/status/route/applicability outcomes and exposes only upstream prompt/image/reference-role/reference-scope/selection/policy evidence plus bounded Qwen exhaustion provenance. Original Luna candidates were also rejected because they used a non-project schema. A single schema-focused repair is in progress; no Luna artifact becomes reviewed or frozen until the application validates it against the trusted context and the PM reviews its semantics.

**Remaining:** Gemini has not been called. The Gemini fixed-1K, instruction-only/soft-guide and concurrent-call evidence gates, Luna validation, selected full-flow executions, complete CPU/static review, documentation reconciliation, manifest regeneration, Git delivery and fresh Windows/Ubuntu CI remain active.

## 2026-09-12: Sprint 4 multi-GPU and Luna review checkpoint

**Multi-GPU requirement:** The user clarified that every offline/self-hosted GPU service must scale beyond the current one-GPU development and server profiles and should use all explicitly selected compatible GPUs. The synchronized working rules and `docs/gpu-execution.md` now state this as a project-wide requirement for VLM, segmentation, embedding and editing services.

**Implementation consequence:** Managed SAM and SDXL configuration now rejects a CUDA topology whose worker count does not equal the selected GPU count, and rejects a concurrency limit too small to admit every selected worker. This makes an accidentally ignored configured GPU a validation failure rather than a silent throughput loss. Qwen retains two explicit verified topology classes: one replica per selected GPU for independent-request throughput, or one backend-supported sharded server when a single model/request requires it.

**CPU evidence:** A new SAM scheduling regression uses two simulated device slots, proves that both slots execute work, observes two overlapping active batches and confirms unload after drain. This is scheduler evidence only; no multi-GPU hardware run occurred. The focused configuration/SAM/editor/Qwen service set passed 114 tests, and Ruff passed for the changed files.

**Luna review:** The single persistent GPT-5.6 Luna evaluation agent produced 14 context-valid V06 payloads after schema repair. Hidden expectation-ledger scoring found only C08 complete and route-safe; the other 13 plans omitted or misclassified at least one mandatory requirement. Those artifacts remain unreviewed, non-production evidence and are not authorized to invoke an editor. This prevents schema validity from being mistaken for semantic adequacy.

**Final Luna self-review:** One answer-key-blind semantic self-review produced another 14 context-valid v4 payloads. Hidden scoring accepted only C09; C08 regressed and no edit route passed the complete ledger. Further repair was stopped rather than tuning the VLM simulation against hidden expectations. The safe full-flow result is therefore no-op/review stopping, not an edited-output success claim.

**Safe full-flow execution:** The PM froze only the accepted C08 v3 and C09 v4 artifacts and passed the actual fixture bytes through production `ReviewedCorrectionComposer`. C08 terminated `no_op` with `reviewed_plan_no_op`; C09 terminated `needs_review` with `reviewed_plan_requires_review`. Both stopped at the plan stage with no editor result. This is positive evidence for conservative flow control, not successful edit quality.

**Gemini live attempt:** The first create-only qualification stopped before client creation because the user-created key file inherited broad Windows read principals; its report records zero calls. The exact file ACL was restricted to the current owner, SYSTEM and Administrators without opening or displaying the credential. The next run used only the minimum two logical A/B calls. Their provider intervals overlapped by 1.797 seconds and both clients closed, but both ended as `gemini_request_failed` without a candidate. No further application call was made. N009 later established that the report did not observe SDK-internal retries and the error classifier caught the wrong Interactions exception family, so zero transport retries and the provider status were not established. This remains failed cloud-live evidence and does not mint Gemini concurrency or quality capability.

**Final concurrency-test remediation:** A full coverage run exposed a real Windows sampling race, not merely a pytest warning. Concurrent monitors each created a new local `ctypes.Structure` class and reassigned the shared `GetProcessMemoryInfo.argtypes`, allowing one call to validate a pointer against another call's class identity. The structure now has one stable module-level identity. An eight-thread regression plus the formerly timing-sensitive scheduler failure test and SAM leaking-worker path passed ten repeated rounds (30 tests) with unhandled-thread warnings promoted to errors. The scheduler fixture also gained synchronized caller release and a bounded coalescing window to test its intended two-item failure propagation deterministically.

**Independent release-review repairs:** Qwen replica-pool reservations now cover the complete supervisor lease and selection never probes a supervisor lock while holding the pool lock, allowing cold per-GPU replicas to start concurrently. No-op support assembly verifies source provenance before returning without decoding. Replay keys include the job ID; evaluation replay imports compare trusted evidence-source, planner-provider/model and reviewer expectations instead of accepting artifact self-claims. Visual verification preserves reviewed `not_applicable` requirements. Correction API bindings are atomic one-shot execution authorizations: concurrent duplicates cannot start the same physical edit twice, and edit-runner failure invokes bounded cleanup before returning a redacted error. These are CPU/contract protections; they do not expand any live model, cloud or physical multi-GPU capability claim.

**Final local acceptance:** The complete suite passed 1,018 tests with three expected platform skips and 85.03% branch-aware coverage. Ruff check/format, Flake8, strict mypy across 61 source modules, compileall, `pip check`, offline bootstraps, rule synchronization and link validation pass. The independent reviewer reported no remaining P0/P1 blocker. A final formatting-only cleanup retained a focused 10-test pass; a subsequent attempt to repeat the complete local suite stopped during collection when Windows Smart App Control blocked the unchanged CUDA Torch DLL, so fresh clean Windows/Ubuntu CPU CI remains the delivery gate rather than misreporting that host-policy block as a test failure.

## 2026-09-12: Sprint 4 first CI remediation

**Observed failure:** Implementation commit `2004ee0bf420d644435d2520202840fb35a31962` was pushed normally. Actions run `34705053989` passed dependency installation, Flake8, Ruff and strict mypy on Windows and Ubuntu, then failed the CPU suite. Four strict-live evaluation tests depended on ignored development images that cannot exist in a clean checkout. The transient editor fixture allowed only one second for Python child cold start. Three Linux-only failures came from a test helper that created only `.venv/Scripts/python.exe`; one worker result was consequently a bounded setup failure rather than the expected fake result. These are test defects and do not justify weakening production path containment, deadlines or platform validation.

**Decision and evidence:** Strict-live tests now generate one deterministic PNG and complete hash/header metadata for every source/reference asset below their isolated test project. The normal transient child fixture has five seconds for cold start while the explicit hang case retains its 0.3-second deadline. The fake virtualenv helper chooses `Scripts/python.exe` on Windows and `bin/python` elsewhere. The focused evaluation/process/platform set passes 32 tests locally; Ruff, format, Flake8 and strict mypy remain clean. A fresh Windows/Ubuntu matrix is required before release completion.

**Second run:** Clean-fixture commit `c0c2592ad4069dadb914470b0b95ce5b6ee5904c` made every Ubuntu step green in run `34705507553`: 1,016 tests passed, five platform skips retained coverage, and compile/rule-sync completed. Windows passed install/lint/mypy and 1,019 tests with one platform skip, but a separate subprocess used only ten seconds to import the lightweight SAM service and prove Torch/Transformers were absent; under the full runner load it timed out before its assertion. Raise only that finite test-harness allowance to 30 seconds. This does not change a production request, shutdown or kill deadline.

**Coverage-enforcement finding:** Import-check commit `9381416ac20a7715b39837286b66913084bdef92` made the action appear green: Windows passed 1,020 tests with one skip at 85.01%, while Ubuntu passed 1,016 with five platform skips but its coverage report was 84.95%. Pytest-cov did not convert the configured report threshold into a failing exit without the explicit command option. Treat the Ubuntu result as false-green. Add `--cov-fail-under=85` to the workflow and add platform-neutral regressions for cross-candidate technical evidence, final decisions without technical evidence, redacted preflight/compiler/editor failures, invalid editor outputs and response-identity mismatches. This adds meaningful coverage buffer without lowering the threshold or excluding source. The focused pipeline set passes 31 tests and reports 95% for `correction_pipeline.py`; fresh CI is the authoritative aggregate gate.

## 2026-09-12: Sprint 4 final delivery

**Delivery:** Coverage-enforcement commit `afce027740763d68d9672816480311abcde92fbd` was pushed normally to `origin/main`. Actions run `34706328867` passed all enforced Windows and Ubuntu steps. Windows passed 1,022 tests with one platform skip at 85.08%; Ubuntu passed 1,018 tests with five platform skips at 85.02%. Both jobs also passed dependency integrity, Flake8, Ruff, strict mypy, compileall and synchronized AGENTS/CLAUDE checks. Node 24 actions ran without the deprecated Node 20 warning. Sprint 4 moved to `DONE`; Linux/H200, physical multi-GPU, successful Gemini output, autonomous C01-C14 edit quality and embeddings remain separate future evidence or milestone work.

## 2026-09-13: Sprint 5 recovery planning and Gemini diagnosis

**User clarification:** The supplied Gemini credential is associated with paid usage. Free-tier availability is not an explanation for the two failed Sprint 4 calls.

**Verified diagnosis:** At commit `150470b50aa7bb1c3f44761ef612a4125564cb32`, `gemini_editor.py` catches `google.genai.errors.APIError`. Exact installed-source inspection of Google GenAI 2.23.0 shows that the Interactions bridge raises a distinct NextGen compatibility `APIError`; it is not a subclass of the public type. The historical failures therefore fell through to `gemini_request_failed`, and their provider status cannot be reconstructed from the deliberately redacted report. The same bridge maps configured `HttpRetryOptions(attempts=1)` to `max_retries=1`, so the logical two-call report is not transport-level proof of zero retries. Offline request-model inspection found no separate defect in the current text/image blocks, 1K inline JPEG response format or minimal thinking fields. No credential was read and no cloud request occurred during the diagnosis. See [N009](docs/note/N009-sprint5-recovery-planning.md).

**Initial Sprint 5 proposal:** Repair the Gemini error/retry boundary and add durable call accounting; introduce a provider-neutral trusted requirement-ledger service before Qwen observation; bind Qwen evidence to pre-existing mandatory IDs; qualify SDXL only with tight operation-specific support and preservation evidence; and execute representative real edits through the existing final gate. The next section records the user's decisions and the expanded Flash-Lite/WeeLLM direction; it supersedes this paragraph's original open choices.

**Delivery boundary:** Sprint 5 should produce at least one real quality-reviewed accepted edit. Full reference-corpus retrieval/C01-C14 autonomy remains Sprint 6, while Linux/H200, physical multi-GPU, production load/security and SLA certification remain Sprint 7.

## 2026-09-13: Sprint 5 Qwen-first fallback and WeeLLM/FLUX.2 planning

**User decisions:** Qwen3.5-2B remains the main VLM. The user approved five logical Gemini image-edit calls, allowed sparse `gemini-3.1-flash-lite` planning with the same Gemini credential after bounded Qwen failure, retained GPT-5.6 Luna as a VLM simulation option and asked Sprint 5 to integrate WeeLLM/FLUX.2 Klein 4B. Implementation was explicitly deferred while research and planning are reviewed.

**Provider boundary:** Flash-Lite accepts image input and schema-constrained text output but cannot edit images. Production order is Qwen normal, at most one bounded Qwen repair/re-evaluation, then one explicitly admitted Flash-Lite fallback. Luna remains answer-key-blind evaluation replay rather than a deployable provider. Google quotas are project-scoped, so planner and editor roles use distinct logical ceilings within one durable accounting ledger.

**WeeLLM finding:** Exact revision `0a60b4d1335d4d79f11bc56d6c17d36be068dc5a` contains a real FLUX.2 layer-streaming implementation. Its 2 GB VRAM, 2.3 GB RAM and roughly 61-second RTX 3050 row is upstream self-report without a test suite, CI or raw benchmark artifact. The ordinary FLUX.2 path does not accept native mask/strength, while the WeeLLM wrapper silently filters unsupported kwargs. Its download helpers are not project-local by default, its mutable pipeline and non-waiting executor cleanup are not a production concurrency/lifecycle design, and the repository lacks a license text despite MIT metadata.

**Initial plan change:** Sprint 5 gained a disabled experimental FLUX adapter behind the delivered editor contract. It must pin source/artifact revisions, reject unsupported controls, prohibit runtime downloads, run in transient per-device children and retain raw candidates. Capacity one is allowed only during correctness qualification; without actual safe overlap or compatible batching, the provider remains disabled/unsupported and cannot be called a compliant project service. The next decision entry supersedes the original optional/no-native-mask boundary. See [N010](docs/note/N010-sprint5-gemini-fallback-weellm-flux2.md).

**Activity boundary:** Three research agents covered Gemini, Luna and WeeLLM independently. No code, dependency installation, model download, secret inspection, API call or GPU run occurred. The project remains `PLANNING`.

## 2026-09-13: Sprint 5 planning decisions completed

**Approved limits and artifacts:** The user approved at most three `gemini-3.1-flash-lite` planner fallback calls in addition to five Gemini image-edit calls. Both limits use one crash-safe provider ledger, each admitted planner case receives at most one fallback call, and automatic retries remain prohibited. The selected local artifact profile is FLUX Q4_K_M plus Qwen3-4B Q5_K_M, with only the required VAE, tokenizer, scheduler and configuration components acquired into project-local storage after implementation authorization.

**Editor decision:** FLUX.2 Klein native-mask is now the primary local backend requirement. SDXL Inpainting remains an optional backend selected explicitly through service configuration and is never a silent fallback. One service instance loads only the configured backend so incompatible heavy models do not remain resident together.

**Technical consequence:** The inspected WeeLLM revision does not expose native mask or strength and silently filters unsupported kwargs. Sprint 5 must therefore add an audited adapter/extension around the exact source-verified Diffusers native-inpaint capability, with strict mask polarity, geometry, strength, preservation, concurrency and teardown gates. If those semantics cannot be implemented truthfully, the workstream is blocked rather than relabeled as instruction-only editing.

**Start gate:** Product decisions are complete. This update changes documentation only; code, dependencies, artifacts, secrets, provider calls and GPU execution still require a separate explicit user command.

## 2026-09-13: Sprint 5 implementation authorized

**Authorization:** The user explicitly directed the PM and team to implement the approved Sprint 5 plan under the repository rules. Project state moved to `IMPLEMENTING`.

**Execution split:** Hard Gemini transport/accounting and Qwen-first planner work, hard WeeLLM/FLUX native-mask work, and bounded service/configuration QA are delegated separately. The PM owns integration, small fixes, context/state maintenance, final review and delivery. Each delegated result must use the required four-part handoff and must not expose secrets or repeat completed Sprint 1-4 work.

**Safety gates retained:** Authorization to implement does not turn call ceilings into spend targets or permit unverified downloads. Gemini remains diagnostic-first after zero-retry/accounting repair. FLUX acquisition requires an exact project-local allowlist with revision, size, hash and license evidence; existing Qwen, SAM and SDXL artifacts are not reacquired.

## 2026-09-13: Sprint 5 local-first model paths and live qualification

- User-approved rule: every self-hosted service accepts a configurable model file/directory under the project root, checks that local destination first, and uses only the pinned acquisition source when missing and explicitly permitted. Invalid local content and acquisition failures are setup errors; another model/path/cache is never substituted. `AGENTS.md` and `CLAUDE.md` release 0.12 contain the synchronized rule.
- The trusted requirement ledger, Qwen-first planner, one bounded Qwen repair/re-evaluation, sparse Flash-Lite planner fallback, deterministic audit reconciliation and reviewed pre-editor gate are implemented. Failed/incomplete ledger attempts remain visible evidence and cannot reach SAM/editor work.
- One project-local SQLite WAL ledger owns the five image-edit and three planner call ceilings. Reservations, transport claims and settlement are atomic; ambiguous calls remain charged. The Gemini bridge now uses one total attempt and retains no provider body, prompt or secret.
- Qwen GGUF/projector, SAM3, SDXL and the three FLUX groups accept configurable project-local destinations. Manifest relocation changes only destinations, not repository/revision/file/size/hash identity. Exact unmarked local allowlists may be adopted atomically. External profiles intentionally contain no local model paths.
- The Sprint 5 diagnostic plus overlapping A/B used three of five Gemini image-edit calls. One earlier fallback-planner case used one of three planner calls and failed; no automatic retry occurred. The three Gemini candidates are retained under `runs/sprint5-gemini-live/`. Visual review found natural badge edits but different output geometry and imperfect small text, so same-size, text fidelity and `pixel_exact` remain unqualified.
- The exact FLUX Q4_K_M, Qwen3-4B Q5_K_M and component allowlists were downloaded once through the authorized Python bootstrap, verified offline and retained under `models/`. Duplicate download cache directories were removed after verified promotion. Pinned WeeLLM/gguf packages were installed only in `.venv` with project-local cache/temp settings. Missing upstream WeeLLM license text restricts this to private evaluation.
- Two private FLUX runs loaded the model at 256x384 and 128x192. In both, the empty mask produced a black candidate and Diffusers reported NaN-to-uint8 conversion; the next full-mask call failed with the redacted `runtime_failed` code. Both subprocesses were reaped and observed board memory returned to 0 MiB. Review traced a high-confidence repeated-call defect to WeeLLM text-encoder eviction and a separate unresolved non-finite first-call path. This blocks native-mask correctness, repeated-call readiness, concurrency and production capability.
- A structured `entity:police officer, attribute:bright red cap` case built a complete ledger without spending a planner call, then reached Qwen audit. Qwen marked the visibly dark cap satisfied while describing a mismatch, repeated its note until JSON truncation and returned `needs_review`. The gate retained the ledger, started no SAM/editor work and stopped the owned server with GPU memory back at zero.
- Sprint 5 remains in `TESTING`: code/contract work is substantial, but its stated success criterion requires one reviewed real edit through the final gate. Gemini adapter candidates alone and safe Qwen/FLUX stops do not satisfy that criterion.

## 2026-09-13: FLUX.2 GGUF correction and multi-format package scope

**Root cause and correction:** Exact GGUF metadata comparison found 169 source and 169 required Diffusers transformer entries with two name mismatches. Pinned WeeLLM maps BFL `time_in` to FLUX.1 `time_text_embed`; Diffusers FLUX.2 requires `time_guidance_embed`. The two timestep matrices were never placed from `meta`, causing arbitrary mosaic output and non-finite transformer failures. The project adapter now loads those exact aliases and rejects any remaining missing or extra key before compute. It also retains the one-shot child lifecycle because the pinned text encoder is not safely reusable after eviction.

**Live evidence:** The final explicit-prompt 512x512 private run completed full, partial, empty and one true two-item batch. With the explicit 6 GiB total VRAM budget, 1 GiB reserve, 16 GiB process-tree RAM limit and disabled prefetch it sampled 4,868 MiB board use and 15,450,628,096 bytes process-tree RSS. All children were reaped and board use returned to 0 MiB. Empty-mask and partial outside-mask changes keep `pixel_exact` unsupported. A separate private service run proved two independent submissions coalesced into one batch and completed teardown; the missing WeeLLM license still blocks production.

**Resource-control correction:** Earlier monitoring sampled only the small virtual-environment launcher and understated RAM use. The process adapter and live harness now sum the owned process tree and enforce the configured RAM budget. Windows Job commit-memory limits were tested and rejected after they caused false CUDA allocation failures while board memory remained available; bounded process-tree RSS monitoring and forced teardown are the supported mechanism.

**User-confirmed scope addition:** Sprint 5 now includes a typed package registry/preflight for complete Diffusers snapshots and explicit Hugging Face/ComfyUI-style safetensors/GGUF components across supported FLUX.2 and Qwen Image adapters. Family, variant, task and format remain separate identities. Every concrete adapter requires its companion closure and exact key/name/shape coverage; unsupported combinations fail explicitly. Bulk acquisition/live qualification of every large variant is not implied. See [N011](docs/note/N011-multi-format-editor-model-loading.md).

**S5-05C implementation:** `editor_model_packages.py` now provides the typed package identity, explicit adapter registry and fail-closed preflight. Complete Diffusers snapshots and architecture-specific safetensors/GGUF components remain distinct layouts; immutable artifact identity, required companion closure and registered tensor key/shape metadata are checked without filename inference. The exact FLUX.2 Klein 4B distilled GGUF package is bound to its three approved manifests and private-only adapter. Other FLUX.2/Qwen Image identities remain explicit schema-only unsupported entries and cannot reach compute. Managed FLUX configuration declares the package identity fields; SDXL and external profiles declare them null.

## 2026-09-13: configuration audit promoted to a blocking agent gate

**User correction:** The user observed that operational editor settings had been hidden or hardcoded despite the existing general rule. A prose prohibition was not sufficient to make omissions visible during task assignment and handoff.

**Decision:** AGENTS.md and CLAUDE.md release 0.14 require a `Configuration impact` section before runtime implementation and a row-by-row `Configuration audit` table before handoff. Each changed operational value must identify its validated configuration path, example/profile, non-default override or failure test and retained-literal classification. An ignored configured field, hidden material default, platform-specific hidden value or unclassified runtime literal is release-blocking.

**Sprint consequence:** S5-09 audits the active code rather than treating the rule change as documentation-only. Findings are fixed in source/config/tests or retained as explicit blockers in status; the PM must include the same configuration impact in dependent agent assignments.

## 2026-09-13: configuration gate and private FLUX service overlap verified

**Configuration audit outcome:** Active editor and requirement-planner profiles now require every field explicitly; neither subsystem is silently activated. External backend identity is capability/request-bound, and Qwen external mode rejects managed-only values. Non-default/failure tests cover readiness, workers, Gemini limits, prompts, seed, shutdown and FLUX memory budgets. `tasks/archive/closed-20261231/SPRINT5_CONFIGURATION_AUDIT.md` is the persisted evidence table. Independent review found the planner material-default gap and it was repaired with optional absence plus complete active profiles. A subsequent PM formatting review found one private-qualification prompt embedded in source; the CLI/function now requires it as explicit bounded request input, with no fallback text.

**Agent-rule enforcement:** The synchronized rule files now open with a visible non-negotiable stop gate, every runtime assignment and handoff uses `tasks/AGENT_TASK_TEMPLATE.md`, and the delivery checklist rejects missing configuration evidence. Dual-platform CI verifies byte equality and the presence of the gate and template headings so a later documentation edit cannot silently remove the enforcement path. This mechanical check complements review; it cannot prove that runtime code actually consumes a field, so non-default behavior tests remain mandatory.

**Cancellation ownership repair:** Independent release review demonstrated that cancelling `asyncio.to_thread` did not stop the underlying Qwen lease or auditor thread. Blocking owned calls now use a shared non-abandonable thread bridge: cancellation is delayed until the bounded synchronous call exits, so Qwen client contexts release their leases and audit work finishes before the public coroutine reports cancellation or planner timeout. Tests prove direct cancellation waits for context exit, planner deadline returns only after Qwen lease exit and gate cancellation waits for auditor completion. This may extend the apparent planner timeout up to the already bounded inner transport timeout; it prevents a false terminal response while owned work is still resident.

**Private live evidence:** The stale prior FLUX report was rejected after implementation changes, so qualification was rerun rather than bypassing its implementation hash. The refreshed five-case native-mask/backend run passed, then two independent caller threads entered the actual managed editor service at the same monotonic instant and were coalesced into one two-item batch. Both raw candidates were retained, scheduler counters were admitted/completed 2/2 with zero rejection, the worker was reaped, the service closed and GPU memory returned to 0 MiB. The run used no cloud or credential. This remains private evaluation evidence and cannot enable production while the WeeLLM license ambiguity remains.

## 2026-09-19: Resource-envelope and OpenAI-compatible service expansion

**User requirement:** Resume Sprint 5, add configurable lower and upper RAM/VRAM boundaries for the managed diffusion editor, stop before model loading when the host is below the physical minimum, and default the upper capacity fraction to 85%. The proposed physical defaults are 1 GiB VRAM and 4 GiB RAM. VLM, embedding and diffusion editor deployments should also interoperate with compatible remote services such as vLLM/vLLM-Omni or SGLang through OpenAI-shaped APIs.

**Research result and plan:** OpenAI compatibility is task-specific rather than one universal payload: Chat Completions for VLM, Embeddings for embedding services and Images Edit for diffusion editing. Official vLLM-Omni documentation warns that unsupported diffusion parameters can be ignored, so a valid HTTP/image response cannot advertise native-mask or reference capability. The project will retain its richer native editor protocol and add explicit external protocol profiles plus capability probes. External services own their models/resources/lifecycle; this project owns only bounded transport and project-local request/output artifacts. See [N012](docs/note/N012-resource-envelope-and-openai-compatible-services.md).

**Approved lower-bound policy:** The user selected option A. A host or requested budget below its configured physical minimum fails readiness before model load and is never increased implicitly. A requested budget above the configured detected-capacity fraction may clamp downward with structured warning evidence; insufficient currently available capacity remains a readiness failure. S5-13 and S5-14 moved to `IMPLEMENTING` with separate configuration-impact task briefs.

**Maximum-fraction clarification:** The 0.85 RAM/VRAM fractions are profile defaults, not hard maxima. If a user configures either maximum fraction above 1.0, admission emits structured warning evidence and normalizes it to 1.0 (100%). Non-positive or non-finite fractions remain invalid. This normalization does not override the physical-minimum or currently-available-capacity failure gates.

**S5-13 implementation:** The managed editor now discovers host RAM through bounded injectable Windows/Linux adapters and per-device NVIDIA memory through a finite-timeout, no-shell prerequisite probe. Admission happens before artifact verification and registry/model construction. It rejects missing/asymmetric devices, physical or requested values below configured minimums, capacity-fraction ceilings that cannot retain the minimum, and insufficient current availability. Above-ceiling FLUX requests clamp down with immutable redacted evidence; fractions above 1.0 normalize to 1.0 with separate warning codes. The smallest per-device effective VRAM budget and effective host budget feed the FLUX adapter and process-tree watchdog. CPU mode skips GPU discovery and external profiles perform no local resource probe. CPU tests use injected inventories only; no model, GPU, network, provider or secret was used. A startup snapshot cannot reserve capacity or eliminate post-probe TOCTOU pressure, so child allocation failures and teardown remain required runtime defenses.

**Post-repair verification:** The semantic validator now requires each provider binding to own exactly one matching cue without absorbing unrelated content; valid bounded count/negative target spans remain supported. The Qwen planner reserves cleanup inside one admitted deadline and bounds queue wait, provider work and retry/fallback dispatch by the work cutoff. Independent QA found no remaining P0/P1 issue in either repair. The later full Sprint 5 release command passes 1,530 tests with four expected Windows platform skips at 85.09% coverage. Repository-wide Ruff check/format, Flake8, strict mypy across 80 source files, compileall and `pip check` pass. The authoritative category breakdown is in `tests/SPRINT5_TEST_REPORT.md`.

## 2026-09-19: Systematic resource and external-protocol QA complete

**Scope:** S5-13 implements managed editor startup admission and effective RAM/VRAM budgets. S5-14 implements separate OpenAI Embeddings and Images Edit adapters. S5-15 independently reviews the integrated changed surface rather than treating the initial edge-case examples as a closed list.

**Decisions:** Managed host RAM is one aggregate budget divided across model workers; VRAM remains a per-device budget derived from the smallest selected device. Ambiguous CUDA visibility remapping fails closed until the project has an explicit physical/logical identity contract. NVIDIA inventory output is captured with a hard byte ceiling and every acquisition, read, wait, timeout and cleanup failure kills/reaps the owned process and suppresses raw exception chains. External OpenAI transports eagerly load the selected opaque credential once at construction, reject ambient SDK configuration, admit before expensive validation and keep cancelled or timeout-suppressing work owned until it exits. The configured request timeout is a provider-transport wait bound; bounded local validation is off-loop and lifecycle-owned but is not part of that deadline.

**Adversarial evidence:** Review expanded through exact and one-unit resource boundaries, non-finite values, huge/malformed probe data, aggregate worker overcommit, asymmetric GPUs, hostile finite/infinite collection implementations, unexpected response accessors, ambient environment leakage, overload, true overlap, transport timeout, cancellation suppression, close races and one-shot validation-thread exit. Every reproduced P0-P2 defect was repaired and rechecked. The focused resource/OpenAI safety suite passes 138 cases and the full branch-aware CPU suite passes 1,530 tests with four expected Windows platform skips at 85.09% coverage; static/type/package gates pass across 80 source files. No network, credential, model or GPU was used.

**Residual boundary:** Real vLLM/vLLM-Omni/SGLang compatibility, Linux/H200 probes, physical multi-GPU identity/capacity, production load/security/SLA and edit quality remain `not_run`. The QA claim is systematic coverage of changed contracts and state transitions, not mathematical proof of every imaginable input.

## 2026-09-19: Sprint 5 clean-host CI remediation

**Observed failure:** Delivery commit `56743dc1c10cabe1df87c5eb9bd876fea68cce42` triggered Actions run `35444105178`. Both Windows and Ubuntu passed installation, Flake8, Ruff and strict mypy. Ubuntu then exposed three runtime-composition tests that injected only the synchronous Qwen context, causing the asynchronous planner path to construct a platform-specific managed pool. Windows exposed the same clean-checkout artifact dependency plus a 20 ms deadline fixture that could reach its work cutoff before the intended outer-timeout branch.

**Correction and delivery evidence:** Runtime-composition tests now inject both inert client contexts whenever managed construction is outside their scope, so they neither require ignored model artifacts nor depend on the host OS. The outer-timeout regression retains the same production assertion but uses a finite 0.5-second test deadline with a 0.1-second cleanup reserve, avoiding scheduler-load races without changing runtime defaults. Six consecutive timeout reproductions, the 15-case runtime file, the full 1,530-test Windows suite and every local static/type/package gate pass. Hotfix commit `5209eca01cd37445749a5af9ead06272c53df60e` was pushed normally. Enforced Actions run `35444662362` passed install, Flake8, Ruff, strict mypy, CPU coverage, compileall and synchronized-rule checks on both operating systems: Windows passed 1,533 tests/one skip at 85.05%, and Ubuntu passed 1,529 tests/five skips at 85.02%.

**Follow-up runner and timing stabilization:** Documentation-evidence commit `49091186adbe24ee5e071450a9fe8beb11ed663f` left runtime code unchanged. Run `35444996563` passed Ubuntu completely, while Windows passed 1,532 tests before the managed-Qwen absolute-deadline fixture exhausted its 10 ms client-close margin under hosted-runner scheduling. S5-16 increases only the test-owned timing envelope while preserving the close/release/deadline assertions. GitHub also announced that `ubuntu-latest` will migrate to Ubuntu 26.04 beginning 2026-10-19; N013 records the official evidence and the workflow now pins `ubuntu-24.04`. Commit `511e92141fe06f012746bfcadbf8f823d1c86875` passed enforced run `35445799752`: Windows passed 1,533 tests/one skip at 85.05%, Ubuntu 24.04 passed 1,529 tests/five skips at 85.02%, every static/type/compile/rule check passed and the migration annotation was absent. No production timeout, provider, dependency or runtime behavior changed.

## 2026-09-19: Sprint 5 C06 closure and Sprint 6 implementation

**C06 result:** The pre-registered daylight-to-twilight closure used Qwen first, one Qwen schema repair, the final available Flash-Lite planner reservation, the configured SDXL editor and one separately authorized zero-retry Gemini image call. Qwen remained schema-invalid and the cloud planner attempt failed with redacted provider evidence. SDXL retained the 1536x1024 canvas but replaced the house, mountain geometry and composition. Gemini produced the more natural scene-preserving result but returned 1264x843. Neither candidate passed both deterministic and human review; raw outputs were not patched or resized, every owned resource was released, the planner ledger is 3/3 and image-edit usage is 4/5. Sprint 5 therefore remains `TESTING`.

**Knowledge data boundary:** Sprint 6 adds ten immutable `knowledge-v1` record kinds for publisher/source/provenance/applicability/concept/relationship/assertion/asset/rights/transfer evidence. Imports are versioned JSONL or validated asset bundles and fail closed on traversal, link escape, archive expansion, invalid media, digest mismatch, duplicate identity, stale revision, graph cycle and incompatible joins. SQLite WAL owns immutable versions, heads, optimistic concurrency, idempotency and append-only audit events; asset blobs are content-addressed below the configured project-local root.

**Embedding and retrieval boundary:** The managed candidate is the exact Qwen3-Embedding-0.6B revision recorded in N014/N015. Its verifier and Transformers backend are offline-only, separate query instructions from document inputs, apply last-token pooling, configured Matryoshka truncation and normalization, and are owned by lazy per-device workers with compatible micro-batching and unload-on-idle. External mode uses an evidence-bound HTTPS OpenAI-compatible embedding transport and never claims remote resources. Hybrid retrieval uses SQLite FTS5 plus exact cosine, one query per trusted requirement and atomic immutable snapshots. Scores only nominate candidates; applicability, identity, version, provenance, negation and rights remain deterministic gates.

**Managed embedding HTTP boundary:** The managed scheduler is exposed through a strict `POST /v1/embeddings` adapter and `embedding-serve` command. Server bind, default query/document role, bytes, admission, deadlines and Uvicorn lifecycle are explicit in `knowledge.embedding_service`; the external-provider profile disables the managed server rather than falling back. The versioned `X-Image-Correction-Input-Kind: query-v1|document-v1` extension preserves Qwen instruction semantics without changing the OpenAI body. Responses include exact tokenizer-derived OpenAI usage and fail if a backend omits it. Composition is model-free, the first admitted request performs the existing offline backend load, and app shutdown closes the scheduler. CPU doubles and pinned OpenAI 3.13.0 response parsing verified both input roles, ordered responses, compatible concurrent micro-batching, redacted failures and queue-drain cleanup, but do not qualify the real checkpoint, GPU memory or network load.

**Frozen correction evidence:** A `reference_bundle_v1` freezes accepted, rejected and review decisions with exact snapshot/version/hash evidence and separate editor, cloud-editor and verifier projections. Missing cloud-transfer permission excludes evidence from Gemini. Application wire schema 0.5 remains unchanged; additive schema 0.6 binds redacted prompt evidence and an optional frozen bundle identity. Explicit user references bypass search only, never applicability or rights.

**Curator delivery boundary:** `knowledge-v1` exposes bounded import, records/versions, review/rights, graph, index, retrieval, frozen-bundle and audit contracts with ETag/idempotency semantics. The checked-in runnable composition enables only the durable store/audit subset on numeric loopback with an explicit development actor. Trusted-gateway deployments require an injected authorizer. Retrieval/bundle, region and conflict features remain publicly disabled until their production adapters exist. The React/TypeScript/Vite curator consumes one same-origin public runtime document, contains no browser secret or hardcoded remote endpoint and includes component, mapping, transport, accessibility and Playwright coverage.

**Truthful release state:** Component CPU/browser evidence does not create the requested corpus or prove embedding quality. No source record has been fabricated or promoted to production-active. The 300–800-record curator-reviewed Vietnamese-uniform/Hanoi-landmark pilot, multilingual/hard-negative benchmark, real managed embedding lifecycle/GPU evidence, live external provider, Linux/H200 and physical multi-GPU certification remain open. Sprint 6 is `TESTING`, not `DONE`.

**Final lifecycle review:** Managed embedding requests now schedule caller expiry at admission, so a queued request fails at its own deadline even when the selected device worker is draining non-killable startup, inference or backend-close thread work. Expired queue placeholders remain owned until one worker accounts for them, and a device slot is never recycled before the physical operation exits. Independent review found no remaining P0/P1/P2 after this repair; the focused embedding/service/backend suite passes 45 tests.

**Final local evidence:** The complete Python suite passes 1,784 tests with seven expected Windows platform skips at 85.10% branch-aware coverage. Flake8, Ruff check/format across 202 files, strict mypy across 94 source files, compileall, `pip check`, synchronized rules and diff validation pass. Frontend typecheck, ESLint, 40 Vitest tests, production build and five mocked-route Playwright workflows pass. One third-party Starlette/AnyIO deprecation warning and frontend Node/React Router warnings remain non-fatal. No model, GPU, credential or paid provider was used for these final gates.

**CI false-green correction:** Sprint 6 implementation commit `d48e83f6dc17ab98ca0ec08551ec44e681072edd` produced green Actions run `35456012659`, but the Ubuntu log reported 84.99% and explicitly printed that the 85% threshold was not reached after 1,780 tests/five skips. Pytest-cov 7.1.0 nevertheless returned status zero. This run is not accepted. The workflow now executes `coverage report --fail-under=85` as a separate authoritative process, and managed-embedding invalid-settings, invalid-input, constructor and context-manager regressions add platform-neutral coverage rather than lowering the threshold or omitting source.

**Enforced rerun and deterministic concurrency repair:** Coverage-enforcement commit `c8f68106ca2112995cfe8be1c06f6e2de356a461` produced Actions run `35456504075`. Both frontend jobs and Windows Python passed. Ubuntu passed the independent coverage process at 85.06% after 1,785 tests/five skips, then failed only `test_shared_budget_is_atomic_while_two_provider_calls_overlap`: its fixed sleep allowed hosted-runner scheduling to finish one fake provider call before the second became active. The test double now waits on an explicit two-caller event before either provider call can finish. This preserves the atomic shared-budget and true-overlap assertions without changing a production timeout, provider, scheduler or configuration value. The focused test passed 30 consecutive repetitions and the full local suite passed at 85.10%; the required fresh CI evidence is recorded below.

**Accepted cross-platform delivery:** Barrier hotfix `bd4c966ac23c8339ecf50867eda05540df599d73` was pushed normally and passed Actions run `35457184807`. Ubuntu passed 1,786 tests/five skips at 85.06%; Windows passed 1,790 tests/one skip at 85.11%. Both Node 24 jobs passed 40 Vitest tests, the production build and five Playwright workflows. Dependency integrity, Flake8, Ruff check/format across 202 files, strict mypy across 94 source files, compileall and synchronized rules passed on both operating systems. Log inspection found neither a Node 20 deprecation nor an Ubuntu runner-migration annotation. This closes implementation CI delivery only; the reviewed corpus, retrieval benchmark, real managed/external embedding and real cross-stack gates remain open, so Sprint 6 stays `TESTING`.

## 2026-09-20: Correction and Gemini store rollback detection

**Observed defect:** File-parent and inode checks rejected ordinary SQLite replacement but could not detect an older snapshot copied back into the same database file. That rollback could reset correction state or Gemini call accounting while preserving the path, inode and store identity. A naive strict observation after each writer's own commit could also false-fail when concurrent writer A committed generation N, writer B committed and observed N+1, then A recorded N.

**Decision and implementation:** Correction-store schema v5 and Gemini-ledger schema v3 add a persistent random store-instance ID plus an in-database monotonic commit generation. Every project-owned write transaction increments the generation before COMMIT. Connection-open and final at-use validation reject a lower generation than the process high-water; post-COMMIT recording uses a monotonic maximum because the committing connection already owns the exact generation and a later writer may have advanced it. Both stores also require a regular, non-link database with stable parent/file identity. Explicit v4-to-v5 and v1/v2-to-v3 migrations preserve state, while newer schemas fail closed so an older runtime cannot silently bypass the identity contract.

**Correction (2026-09-25):** comparing a read with the process high-water *at check time* was racy: a concurrent commit recorded between the read and the check made an older, valid snapshot look like a rollback. The correction store, the Gemini ledger and the knowledge store now capture the floor before the read starts. See the 2026-09-25 entry "R2 sibling store generation races".

**Evidence and boundary:** Same-inode/same-instance SQLite backup rollback, atomic empty-store replacement, disappearance/open races, non-regular paths, at-use identity tampering, migration/downgrade and reversed post-COMMIT observation regressions pass for both stores. The expanded focused suite passed 616 tests with two Windows link-privilege skips; strict mypy for both stores, focused Ruff and diff validation passed. Store identities and generations are storage-protocol security invariants rather than deployment settings. No provider, model, GPU, network or credential was used.

**Artifact publication follow-up:** A same-parent regular file could replace a closed staging path before `os.replace`, allowing bytes other than the already hashed input to be published before later read-time detection. Publication now preserves the staging handle identity through final size/fsync validation, revalidates the path identity after close and immediately before replacement, and reads the published file through a no-follow stable handle to verify the same identity, exact size and digest before committing artifact metadata. Cleanup only unlinks the exact staging identity originally opened; a substituted path is left untouched and the operation fails closed. A deterministic same-size replacement-after-close regression proves no target or metadata record is created and no unowned replacement is deleted. The updated expanded suite passed 618 tests with two expected link-privilege skips; the focused correction suite passed 71 tests with one skip, and Ruff, strict mypy and diff checks passed.

## 2026-09-23: R1 private FLUX evaluation service boundary

**Decision and implementation:** The exact pinned WeeLLM/FLUX.2 Klein GGUF editor now has a separate named managed evaluation path. A route must explicitly enable private evaluation and acknowledge license ambiguity, remain local/evaluation-only/non-production, and bind the approved package, service ID, endpoint and resource domain. The private loader verifies the configured hashes and both existing report validators, requires `private_gpu_live` for the native-mask and independent two-caller reports, then derives one route-bound `EditorCapabilities` with native mask, source canvas, two-request microbatch and no pixel-exact/reference claim. The service factory accepts only a route ID and runs that loader itself before resource admission and transient worker construction. The ordinary SDXL capability loader, normal FLUX missing-license guard and external private-provider rejection remain intact. See `tasks/archive/closed-20261231/R1_PRIVATE_FLUX_EVAL_TASK.md`, `src/image_correction/private_flux_evaluation.py` and `configs/r1-private-flux-evaluation.example.yaml`.

**Evidence and limit:** CPU contract tests use synthetic typed reports and backends to cover default-deny policy, report failure, automatic-review rejection, evaluation-only `service-info`, two independent callers, raw candidate provenance, deadline cancellation, restart and unload. The final Windows CPU suite passed 2,219 tests/13 expected platform skips at exact 85.1005000961723% branch-aware coverage; the separate 85% report exited zero. One upstream Starlette/AnyIO deprecation warning was observed. Ruff check/format, Flake8, strict source mypy, compileall, `pip check` and diff validation passed. The historical independent service report hashes `editor_service.py`, which changed, and its test exercised an in-process qualification service rather than the new ASGI endpoint. It must remain historical; a new bounded GPU qualification and a distinct two-HTTP-caller service test are required before a live private correction candidate. Linux/H200, physical multi-GPU and product quality are untested, and WeeLLM's missing license text still blocks production. No model, GPU, paid provider, secret or old report was accessed for this CPU implementation.

## 2026-09-23: R1 reviewed Gemini evaluation candidate route

**Decision and implementation:** An explicit `gemini_interactions` route now composes through the existing hosted adapter only when selected as evaluation-only, cloud policy is enabled, a reviewed authorization names the exact service/capability, and the destination reference projection is current. Source bytes and frozen reference rights are rechecked before support and again before the paid transport. The route replaces the plan-derived edit ID with a deterministic hash of job, service and candidate ordinal, then uses the shared five-image-call SQLite ledger. A request-owned async task runs inside the candidate worker; a thread-safe capacity gate is held until provider close and ledger settlement drain. Cancellation wakes capacity waiters and closes owned SAM/visual clients. The C06 example fixes route order SDXL, private FLUX, Gemini, one transport attempt and a 1536x1024 expected canvas.

**Accounting and technical truth:** Gemini ledger settlement exceptions now propagate as an unsafe failure. A support-union mask is retained for technical leakage diagnostics in both instruction-only and soft-guide modes; it is not transmitted as a native mask or proof of editor hard-mask preservation. Raw image bytes and provider provenance remain unmodified, including a wrong-size candidate. The prelive hosted capability still advertises capacity one; higher overlap requires exact hash-bound live evidence. The older C06 Gemini output remains a failed-canvas case, and the remaining approved paid image call was not spent.

**Evidence and remaining gates:** Focused CPU tests cover explicit profile and override validation, cloud-rights rejection before transport, stable route ledger ID, cancellation/overload wake-up, async drain, diagnostic mask, SDK settlement failure and existing SDXL compatibility. The pinned `.venv` contains `google-genai==2.23.0`; local API introspection confirmed the `Client`/`Interactions.create` arguments and retry option fields used by the adapter. See `tasks/archive/closed-20261231/R1_GEMINI_ROUTE_TASK.md` for the row-by-row configuration audit and exact test results. Current local SDXL/FLUX qualification evidence remains stale, so the three-route live flow has not been run. Independent QA, integrated CI and real image review remain PM gates.

## 2026-09-23: R1 Gemini independent-QA defect closure

**Findings and correction:** Independent QA reproduced a rights expiry interval after the last route check and before Gemini SDK dispatch, an A-to-B concurrency-report second read, and silent dual close failures. The route now injects an exact destination validator into the adapter. It runs after secret/ledger/SDK/input preparation and immediately before `interactions.create`; a denied check sends no bytes, leaves the already claimed logical attempt charged and returns a redacted failure. The final parsed concurrency report digest must equal the configured route digest, so path substitution cannot mint a two-request capability. The adapter attempts both SDK close paths; any unverified close makes the result failed while retaining validated raw candidate bytes and provenance.

**SDK evidence and tradeoff:** Local `google-genai==2.23.0` source explicitly says `Client.close()` closes only its sync client and `Client.aio.aclose()` only its async client. They cannot serve as fallbacks for each other; a single close failure blocks a clean candidate. This is a fixed ownership invariant, not a new user-controlled retry. The last application-level rights check is adjacent to the SDK send, but remote receipt and local cancellation remain inherently non-atomic.

**Verification and remaining work:** Eight affected CPU modules passed 234 tests, including expiry after claim with zero provider sends, same-ID no-retry accounting, injected report substitution, one/both close failures, raw retention and cancellation during close/settlement. Focused Ruff/format, Flake8, strict mypy on the two Gemini source files and diff check passed. The concurrently in-progress FLUX HTTP files made the full source mypy temporarily red and are outside this slice. See `tasks/archive/closed-20261231/R1_GEMINI_QA_FIX_TASK.md` for the configuration audit and independent review handoff. No real key, paid call, model, GPU or C06 image was used; stale local evidence and live image quality remain open.

## 2026-09-23: Real reference-image limits and overflow policy

**Question and decision:** The user clarified that `n` extra references is chosen per request and all diffusion-service/API capability claims must reflect genuine model use, not merely a successful multipart/SDK call. The user also confirmed a per-route hard/soft policy: above a proven model/runtime/config/resource hard bound always returns `unsupported`; above a lower configurable soft limit, `strict` returns `unsupported` while `warning` warns and sends all `n` images unchanged. No hidden truncation or image omission is allowed. This is an approved requirement; exact adapter changes remain unimplemented.

**Evidence and tradeoff:** [N018](docs/note/N018-editor-reference-limits-and-evidence.md) and [the source-backed task matrix](tasks/archive/closed-20261231/EDITOR_REFERENCE_LIMIT_RESEARCH_TASK.md) distinguish upstream model/API maxima, current adapter consumption and live qualification. Current managed SDXL and private FLUX adapters reject extra references; Qwen-Image-2.1 has no project route yet; Gemini is configured for four extra references without a live reference case; external endpoint maxima are not inheritable from protocol labels. No route has live-tested `n>0`. A generic 64-binding schema safety ceiling is not a model capability. The user decided native SDXL inpainting may remain `unsupported` for `n>0` and asked for exact FLUX.2 Klein verification. [The pinned-source FLUX audit](tasks/archive/closed-20261231/FLUX2_KLEIN_MULTIREF_SOURCE_AUDIT_TASK.md) found that installed Diffusers 0.40.0 accepts `image_reference` alongside source and mask and WeeLLM forwards a supported parameter, but the project adapter omits it and the selected GGUF has no reference-bearing live test. The BFL guide's up-to-four images do not settle source-inclusive counting. FLUX therefore stays at zero advertised extras until the adapter, configuration and real-image evidence are complete. No model, dependency, GPU, cloud call or runtime configuration changed for this research.

## 2026-09-23: R1 private FLUX HTTP correction gate (CPU implementation; live gate pending)

Independent QA found that the existing native-mask and in-process two-caller reports did not certify the new ASGI/HTTP route, while durable correction could use their evaluation capability. The private route now has a third, correction-only `private_http_gpu_live` gate. The named managed service still starts with the two component reports to allow qualification. The new runner uses the existing project editor client for two real concurrent multipart calls, verifies an actual two-request batch through private-only bounded service observations, rejects a foreign capability before scheduler admission, retains raw candidate and provenance bytes, and requires owned process-tree/RAM/GPU cleanup before atomic report publication. This report remains evaluation-only, human-review-gated and non-pixel-exact.

The report binds exact route/service/endpoint/package/capability identity, component report hashes, input/mask/prompt/seed identities, ASGI/wire/correction source content, selected route/local configuration, service capacity and transport configuration. The route configuration digest excludes only its own HTTP evidence path/hash, so adding the final report reference cannot invalidate itself. The old component reports are preserved as historical but stale where source hashes changed. No live model, GPU, cloud or credential operation was run in this CPU implementation. The first usable report requires a fresh bounded Windows/RTX base/in-process/HTTP sequence approved by the PM; Linux/H200 and physical multi-GPU remain not run. See [HTTP task](tasks/archive/closed-20261231/R1_PRIVATE_FLUX_HTTP_GATE_TASK.md), [configuration](configs/README.md), [editor boundary](docs/editors.md) and [CPU tests](tests/unit/test_flux2_private_http.py).

PM review found two file-race defects before handoff: candidate/provenance/input stat-then-read could race a path swap or oversized replacement, and bare staging `os.replace` could publish substituted bytes. The HTTP path now uses the existing bounded same-open project-artifact reader, rechecks raw files before publishing, and validates owned staging identity/content both before replacement and after atomic publication with owned-only cleanup. CPU tests deterministically substitute inputs, candidates and staging files and reject oversized provenance; they do not mint a live report. The published report's own hash is still assigned only by the reviewed route configuration after a future live run.

Independent HTTP QA then found three release blockers: an unassigned Windows child could survive Job assignment failure, a Linux new-session compute child was omitted from process-group RAM/teardown evidence, and HTTPX buffered the readiness body before its size check. Windows cleanup now tracks successful assignment, uses direct bounded terminate/kill/reap on pre-assignment failure or Job-termination failure, and closes the Job/log independently on errors. Readiness streams raw bytes with `Accept-Encoding: identity` and a fixed 4 MiB cap plus one bounded 64 KiB chunk. A Linux PID/starttime descendant tracker can measure and retain observed detached children for CPU diagnostics, but periodic procfs traversal cannot prove completeness against fork/reparent between samples. The production Linux HTTP qualification path therefore fails closed before model/GPU setup; Windows remains the only schedulable live target pending PM-approved testing. No historical report is relabelled or rewritten.

**PM integration and test stability:** A planner queue-deadline test used a free-running first provider sleep, so aggregate scheduling could complete it before the second caller entered the queue and make a relative 20 ms timing assertion false. PM replaced that fixture with an explicit first-call release event, observed second admission, and compared the second provider's remaining absolute budget against its own configured test deadline. Production planner timeouts and runtime code were not changed. The focused regression passed 20 consecutive runs. A fresh Windows project-venv suite passed 2,274 tests with 16 expected skips and one upstream warning at exact 85.059775% branch-aware coverage; the separate 85% gate exited zero. Full Ruff check/format (236 files), Flake8, strict mypy (108 source files), compileall, pip check, synchronized rules and diff checks passed after PM formatted three unrelated Gemini/candidate lines. Independent HTTP QA rechecked the Windows cleanup and readiness fixes with 36 focused passes/three Linux-only skips and no new P0-P2; Ubuntu CI and all live GPU/image gates are still pending. No model, GPU, cloud or real secret was used.

## 2026-09-23: FLUX ordered-reference CPU slice and CI truth

The user-confirmed hard/soft policy now has a real, versioned private FLUX CPU path. An explicit evaluation-only profile sets a provisional source-inclusive total of four conditioned images (SOURCE plus at most three extras), soft count one and warning overflow; native SDXL and normal FLUX/C06 keep zero extras. Editor request schema `0.2` carries ordered reference parts and ID/role/hash metadata; v0.1 cannot carry them. The adapter passes every decoded reference as `image_reference` beside source and native mask. A raw HTTP request with four extras against hard three returns `unsupported` before scheduler/model admission. The candidate's byte-free ordered reference manifest is checked at client, service and replay boundaries. This is CPU/source evidence, not proof the GGUF model visibly used every image.

The exact Diffusers 0.40.0 latent preparation treats a reference count equal to prompt batch size as per-sample images. Rather than silently lose reference conditioning, the private service admits at most one positive-reference call per worker and rejects excess with capacity status; a multi-GPU worker pool may run independent calls without claiming live multi-GPU evidence. The positive mode remains loopback/private/evaluation-only and blocked from durable correction routing. Direct caller property scope is self-attested; empty `allowed_transfers` is valid and does not prove or deny `USE_AS_EDITOR_INPUT`. Server-verified unexpired bundle authorization remains a production blocker. Mixed-aspect cropping, resource headroom, naturalness and the numeric maximum remain unqualified until real reference-bearing trials. Historical base/service/HTTP reports become stale because code/config hashes changed.

Independent QA caught the property-rights conflation, editor role gap and missing durable manifest before acceptance. The owner fixed role filtering to match the frozen editor projection and retained empty property-copy scope. PM's first integrated full suite exposed one resolved-settings validation-order failure; PM fixed it without relaxing the test. The final Windows project `.venv` suite passed 2,295 tests/16 expected skips at exact 85.078467% branch-aware coverage; full Ruff/format, Flake8, strict mypy (108 source files), compileall, pip check, synchronized rules and diff check passed. The accepted *pre-reference* R1 baseline is `cbed79a`, Actions `35833645485`, all four jobs green. The feature diff has not yet run cross-platform CI or any live model/GPU/cloud test. See [the task and row-by-row audit](tasks/archive/closed-20261231/R1_FLUX_MULTIREFERENCE_IMPLEMENTATION_TASK.md), [reference limits](docs/note/N018-editor-reference-limits-and-evidence.md) and [the test report](tests/R1_TEST_REPORT.md).

## 2026-09-25: R2 WP1 editor dependency migration (WeeLLM + Diffusers)

**Question and decision:** R2 needs Diffusers classes for Qwen-Image-2.1 and `Flux2KleinInpaintPipeline`, plus a current WeeLLM. PyPI's latest Diffusers is still 0.40.0, so the shared `.venv` now uses:
- Diffusers `0.41.0.dev0` at exact commit `e0118ade2f60` (Git);
- WeeLLM at `df785ea5ed87`;
- huggingface-hub 1.32.0, which also moves the foundation `requirements.txt` pin;
- torchao 0.18.0 and av 18.1.0, for WeeLLM.

Torch 2.14.0+cu130 and Transformers 5.17.0 are unchanged. peft is deliberately not installed: it is absent from WeeLLM's package metadata and imports.

**Implementation:** `runtime_pins.py` binds the installed Diffusers distribution. It checks the version, the PEP 610 `direct_url.json` Git URL and commit, and the imported module file. The SDXL loader, the FLUX loader and both smoke identity captures call it before any model construction. The SDXL and FLUX runtime labels and the report `Literal` schemas now name both commits, so reports produced on the old stack are stale by construction. `config.WEELLM_REVISION` and the three FLUX profiles name `df785ea5`. The FLUX tensor contract ID is unchanged because `transformer_flux2.py` is byte-identical to v0.40.0.

**Risks and findings for later packages:**
- WeeLLM `df785ea5` maps BFL `time_in` directly to `time_guidance_embed`, so the existing FLUX alias bridge fails closed (`unsupported_runtime`) until WP3 re-qualifies it.
- The SDXL inpaint and FLUX Klein inpaint sources changed device placement for offloaded modules, so WP2 and WP3 must regenerate live evidence.
- Installing torchao makes every Diffusers pipeline import load torchao and extend `torch.load` safe globals.
- WeeLLM's unpinned `diffusers @ git+` dependency forces a `--no-deps` install.
- `qwen21_artifacts.QWEN21_WEELLM_REVISION` (WP4, unused) is stale. Resolved later: WP4 removed it in `cfca8a0`, and R2 decision 39 added a guard test (`tests/unit/test_weellm_runtime_pin.py`).

**Evidence:** evidence is in [N031](docs/note/N031-r2-editor-runtime-pins.md), `runs/r2-wp1/` (ignored) and [the task](tasks/archive/closed-20261231/R2_WP1_DEPENDENCY_MIGRATION_TASK.md). No model load, GPU inference or Linux run happened. This is agent work under user delegation, not human review.

## 2026-09-25: R2 WP2 SDXL/SAM re-qualification on the WP1 stack

**Question and decision:** WP1 pinned a new Diffusers (`0.41.0.dev0`@`e0118ade2f60`) and WeeLLM (`df785ea5ed87`), which staled every pre-existing SDXL evidence report by construction (the schema's `runtime_revision` `Literal` changed). WP2 regenerated real SDXL capability and service-concurrency evidence and real SAM 3 live-smoke evidence on the RTX 5070 8 GB Windows host, then rebound every profile that references SDXL evidence to the new reports.

**Implementation:** `editor-live-smoke` (capability) and `editor_concurrency_smoke.run_sdxl_editor_service_concurrency_smoke` (two-request concurrency, called directly — no CLI wrapper exists for it) both passed and confirmed `runtime_revision: diffusers-0.41.0.dev0-e0118ade2f60`, board GPU returning to 0 MiB baseline, and clean process teardown. `sam3-live-smoke` against the existing real `runs/sprint3-fixtures/` images passed all 7 cases with a concurrent-pair proof; SAM parity was deliberately not re-run because Transformers stayed at `5.17.0` and `sam3_adapter.py` imports none of `diffusers`/`torchao`/`weellm`. `editor-serve --service-id sdxl-editor --config configs/dev.yaml` was proven to compose with the new evidence (health check, service-info showing the new evidence hashes bound into the served capability, then a clean graceful shutdown) using an in-process `uvicorn.Server` driver rather than OS signal delivery.

Eight profiles now bind the fresh evidence: `configs/dev.yaml`, `configs/r1-c06-three-route-evaluation.example.yaml`, `configs/r1-private-flux-evaluation.example.yaml`, `configs/r1-gemini-planner-e2e.example.yaml`, `configs/r1-white-mug-e2e.example.yaml`, and the ignored `configs/evaluation/r1-claude-greedy.local.yaml`, `configs/evaluation/r1-qwen-5120-c06.local.yaml`, `configs/evaluation/r1-qwen-official-vl-c06.local.yaml`. `configs/linux-h200.yaml` deliberately keeps a non-matching placeholder (path plus an all-zero digest) rather than the Windows evidence or `null` — `RuntimeSettings` rejects `null` for a managed-local editor, and binding Windows evidence to the Linux/H200 profile would misrepresent which host qualified it. It stays loadable and fails closed at composition time until a Linux operator regenerates real evidence there.

**Risks and findings:** a full-suite run raced against a mid-edit `configs/linux-h200.yaml` and produced 6 false failures; the clean rerun passed 2721/2722 with one confirmed timing flake (`test_managed_embeddings.py::test_blocking_backend_close_retains_device_slot_before_reuse`, passes alone) alongside the two already-known flakes, both also confirmed to pass alone. A pre-existing, out-of-scope `runs/` leak in `test_correction_runtime.py::test_configuration_factories_consume_non_default_operational_values` grew from 149 to 151 leaked `runs/test-config-*` directories across the two full-suite runs in this task; not fixed here.

**Evidence:** `runs/r2-wp2-sdxl-requal/`, `runs/r2-wp2-sam3-live/` and `runs/r2-wp2-gates/` (all ignored); [the task and row-by-row audit](tasks/archive/closed-20261231/R2_WP2_REQUALIFY_SDXL_SAM_TASK.md). No FLUX, Qwen-Image-2.1 or Linux/GPU-on-Linux evidence was produced; WP3/WP4/the Ubuntu job remain open. This is agent work under user delegation, not human review.

## 2026-09-25: R2 WP3 FLUX.2 Klein as a normal, default editor route

**Question and decision:** make the private-evaluation FLUX.2 Klein route a normal managed `project_editor_v1` route that production composition selects when its evidence is current (user decisions 2 and 6). Applied user decision 2 (2026-09-24, WeeLLM accepted as MIT): removed `private_license_ambiguity_acknowledged` and `private_evaluation_enabled` from code and profiles, and deleted the `--confirm-private-evaluation`/`--acknowledge-license-ambiguity` CLI flags. The loader still requires the installed WeeLLM metadata to declare MIT and fails closed otherwise. `production_eligible` and `evaluation_only` are explicit profile decisions (both true is invalid). `private_reference_evaluation_enabled` became `reference_evaluation_enabled`, which must equal the local value, and `private_http_evidence_*` became `http_evidence_*`. All three and the evidence pair must be declared explicitly on every FLUX route.

**Decisions not fixed by the brief (PM/user to confirm):**
- `dev.yaml` and the three ignored local evaluation profiles mark FLUX `production_eligible: true`, `evaluation_only: false`, mirroring SDXL.
- `execution.max_edit_rounds` went from 1 to 2 so the two-route order `[flux2-klein, sdxl]` passes the existing budget rule.
- The FLUX example and C06 three-route example keep FLUX evaluation-only, and the reference example stays evaluation-only.
- Durable correction still refuses reference-enabled FLUX routes because the reference-rights gate is open.
- Module names `flux2_private_http.py` and `private_flux_evaluation.py` are kept as naming debt to limit churn.

**Key map:** WeeLLM `df785ea5` selects `Flux2KeyMap` and maps `time_in` directly, so the `time_in` alias bridge was removed rather than kept. The loader now proves an exact cover before compute, using pinned `GGUFSeeker` metadata and a header-only `gguf.GGUFReader` read. It checks the key-map class and 169 exact names and shapes; fused `slice_info` splits must be complete. It also checks weight map == tensor metadata and that every one of the 149 header tensors is consumed exactly once, which catches silently overwritten duplicate targets. The tensor contract ID was bumped to `...-transformer-169-bfl-weellm-flux2keymap-v2`, and `QualificationStatus.EVIDENCE_BOUND` replaced `PRIVATE_EVALUATION_ONLY`. Evidence: `runs/r2-wp3-keymap/` ([N031](docs/note/N031-r2-editor-runtime-pins.md)).

**Evidence and HTTP runner:**
- Provider `weellm_diffusers`; base/service evidence type `gpu_live`; HTTP evidence `http_gpu_live` with schema `0.2`, binding the route's eligibility flags and the exercised reference count.
- The HTTP runner sends one sequential reference request after the two-caller batch when the route enables references. It is sequential because a worker admits only one reference-bearing caller, so references cannot join the batch. The request carries exactly `reference_hard_limit` distinct test-owned derivations of the source, and the runner re-verifies the ordered provenance manifest.
- `editor-serve` requires current HTTP evidence for a reference-enabled route. The only exception is the HTTP qualification's own owned child (`http_qualification_child`).
- The runner now polls `service-info` for idle, bounded by `http_qualification.teardown_timeout_seconds`, before its strict idle checks.
- Its failure record includes the module's fixed `FluxHttpError` reason.

**Alternatives rejected:**
- Keeping the bridge "just in case": it maps nothing on `df785ea5`, and the rules forbid unverified mapping.
- Minting reference capability from CPU tests.
- Loosening the SDXL hash check after `editor_service.py` changed: SDXL service concurrency was re-qualified live instead (`runs/r2-wp3-sdxl-service-requal/`).

**Evidence (Windows 11, RTX 5070 Laptop 8 GB, driver 616.92, ignored `runs/`):**
- Base `runs/r2-wp3-flux-base/flux2-qualification.json` (`d4d9df77…`): 159 s wall time, cases 21.0/19.5/19.3 s, two-item batch 12.1 s per image, peak 4,718 MiB, child RSS 2.95 GB.
- Service `runs/r2-wp3-flux-service/` (`e1aaf4ca…`) and reference service `runs/r2-wp3-flux-service-reference/` (`b5747b12…`).
- HTTP dev (`31786c6a…`), eval (`c5c17c3c…`) and reference with three references (`e2c1859a…`).
- Serve check `runs/r2-wp3-flux-serve-check/`.
- The GPU was at 0 MiB before and after every run.
- The failed and superseded dev HTTP attempts are kept as `runs/r2-wp3-flux-http-dev-failed-1/` and `-superseded-2/`.

The row-by-row configuration audit and the handoff are in [the task](tasks/archive/closed-20261231/R2_WP3_FLUX_DEFAULT_ROUTE_TASK.md).

**Risks:** FLUX preservation and reference-conditioning quality are unmeasured. `configs/linux-h200.yaml` SDXL evidence also hashes the changed `editor_service.py` and needs H200 re-qualification (`not_run`). Linux FLUX live qualification remains unsupported by design.

## 2026-09-25: R2 WP3 PM E2E defect - FLUX source-geometry rejection surfaced as HTTP 500

**Problem:** in the PM durable E2E, a 1536x1024 tags-mug source reached the default FLUX route. The route returned 500 `runtime_failed` with an empty worker log, and the job stopped without trying SDXL.

**Root cause:** reproduced through the real managed service and worker child after adding a worker diagnostic. The FLUX adapter rejected the geometry with `invalid_image`, because 1,572,864 pixels exceeds its configured and qualified cap of 1,048,576. The rejection ran only inside the compute child. The worker collapsed the code to `runtime_failed`, the service mapped that to 500, and the correction layer could not tell that it was a safe pre-call rejection.

**Decisions:**
- **Diagnostic:** a failed worker generation writes one bounded, redacted JSON line to its project-local log before the error frame. It holds the chain types and codes, messages of at most 240 characters with request text replaced, and innermost frames.
- **Parent-side admission:** the managed editor service runs the backend's own non-loading validator in the parent, so deterministic rejections return their real code (422/429). The client recognizes `invalid_image` and `unsupported` on 422.
- **Route preflight:** the correction service preflights each managed route against that route's configured envelope and records `source_geometry_unsupported` at `PREFLIGHT`. The ordered candidate policy advances past it.
- **External routes:** they get no geometry preflight, because the profile does not describe their envelope.

**Rejected alternatives:**
- Raising the FLUX cap: that is only a PM/user decision, and it needs a qualification at 1536x1024.
- Resizing the source for FLUX: canvas mode is `source_size` and the policy requires the same size.
- Adding geometry to `EditorCapabilities`: `editor_contracts.py` is hashed by the Gemini evidence, which cannot be re-qualified without cloud calls.
- Adding the new code to `EditorSupportCode`: rejected for the same reason.
- Treating any editor 4xx as retry-safe: it weakens the proven pre-call rule.

**Evidence:**
- FLUX service, reference service, SDXL service and the three FLUX HTTP reports were re-qualified live, in `-v2` directories. The FLUX and SDXL base reports are unchanged.
- The tags-mug rerun (`r2-tags-mug-20260925023919`, Gemini planner fallback disabled in a copied profile) skipped FLUX at preflight with zero FLUX edit calls. After a second route authorization it ran SDXL, whose candidate failed only `outside_support_changes` and was retained.
- Details are in [the WP3 task](tasks/archive/closed-20261231/R2_WP3_FLUX_DEFAULT_ROUTE_TASK.md#pm-e2e-defect-tags-mug-2026-09-25).

**Consequences:**
- FLUX cannot edit the upstream generator's 1536x1024 output on this profile. Such jobs fall through to SDXL.
- The operator must register a second route authorization when the job pauses in `awaiting_route_authorization`.
- `configs/linux-h200.yaml` SDXL service evidence remains stale (`not_run`).

## 2026-09-25: R2 WP4 Qwen-Image-2.1 WeeLLM editor route

**Task:** [R2 WP4](tasks/archive/closed-20261231/R2_WP4_QWEN_IMAGE_21_BACKEND_TASK.md). Delegated Opus 5.5 implementer; nothing is committed or pushed. Research: [N033](docs/note/N033-qwen21-weellm-runtime-closure.md), updating N016 and N020.

**Decisions:**
- **Official F32 VAE:** the package uses the official `Qwen/Qwen-Image-2.1` VAE file at the pinned revision instead of the community BF16 VAE. The community file shares no tensor names with the official class and would need a structural remap plus 76 kernel squeezes (N020). Choosing the official file avoids a silent conversion and a precision downgrade.
- **Closure before compute, bound into evidence:** `prove_qwen21_closure` meta-instantiates the pinned Diffusers/Transformers classes and requires exact name, shape and dtype coverage from the local files (297 transformer, 748 of 750 encoder with the two unused names fixed, 238 VAE; every `comfy_quant` marker parsed). The base qualification now records that closure, and its validator rejects any count that differs from the pinned package. At load time the adapter repeats the checks against the live WeeLLM seekers.
- **No native mask claim:** the pinned `QwenImage21Pipeline.__call__` has no `mask_image` or `strength`, so the backend advertises only instruction/reference editing with `mask_transport=none`. A configured `guidance_scale` or `strength` is rejected. Outside-support preservation depends on WP11 `deterministic_composite`. Until then, strict correction verification is expected to reject most Qwen full-image regenerations, and those candidates are retained for review.
- **Ready point:** the child writes the WP5 `ready` frame when `backend.load()` returns (streamed pipeline built, components verified, signature audited, finite guards installed), before the first denoising step. Inside the child, the tokenizer loads lazily during the batch's CPU-side validation, after `ready`; the parent's admission tokenizer is loaded at service construction (below).
- **KV cache off on 8 GB:** diagnostics showed that the KV cache costs about 3 GB of VRAM per batch item. A two-item batch with it enabled peaked at 7,754 MiB of board memory. The dev route sets `use_kv_cache: false` and keeps `max_batch_size: 2`.
- **References bounded by evidence:** the dev route has references disabled. The example profile enables exactly one ordered reference, which its own base, service and HTTP reports exercise. Durable correction refuses a reference-enabled Qwen route, as it does for FLUX (reference-rights gate).
- **Budgets:** the WP5 carry-over (a) rule `job_timeout_seconds >= planning_timeout_seconds + len(ordered) x candidate_timeout_seconds` is enforced at load. With three ordered routes in dev (`[flux2-klein, sdxl, qwen-image]`), the dev profile uses candidate 1,100 s (support 300 + the Qwen end-to-end 180 + 600 + cleanup 20) and job 3,600 s (240 + 3 x 1,100 = 3,540). `max_edit_rounds` becomes 3, because the edit-round rule must cover every explicit candidate route. The C06 three-route example moves to 2,940 s.
- **Acquisition deadlines (P2 closed):** package profile schema v2 requires HEAD, read-idle, whole-operation, lock, stale-lock, poll and teardown values. The whole acquisition runs in a parent-owned child that is killed at the operation deadline.
- **Admission tokenizer loaded at service construction:** the first live service qualification (`runs/r2-wp4-qwen-service/`, failed, kept and bound nowhere) ran the two callers as two separate batches. Parent-side admission counts prompt tokens, and the tokenizer loaded lazily inside the first caller's admission. That load took 4.7 s on this machine, while a warm admission check takes 1-2 ms, so the second caller missed the 10 ms batch window. `EditorManagedService` now calls `EditorProcessAdapter.prepare_admission()` at construction. For Qwen this loads only the CPU tokenizer (no model, no child), and a lock makes concurrent loads happen once. This costs a few seconds at service startup and keeps a small tokenizer in the parent for the service lifetime. It is a no-op for FLUX and SDXL. The fix changed `qwen21_editor.py`, `editor_process.py` and `editor_service.py`, so the first Qwen base report (`runs/r2-wp4-qwen-base/`) is stale and was replaced by `runs/r2-wp4-qwen-base-v2/`.
- **Eager bundle verification:** `qwen21_service_from_settings` verifies every component by size and SHA-256 before it builds the service, which takes about 12-17 s on this machine. The cost is accepted for managed serving; CPU tests replace that boundary with a labelled double.
- **FLUX HTTP diagnostics (WP5 carry-over b):** a failed settle check now names each unmet idle condition.

**Rejected alternatives:**
- The community BF16 VAE, for the conversion and precision reasons above.
- Diffusers pipeline-level GGUF loading: the pinned runtime supports GGUF only at component level.
- Keeping the KV cache on with batch size 1: it halves service throughput and does not show two-request coalescing.
- Widening `batch_window_milliseconds` to cover the 4.7 s cold tokenizer load: it would delay every batch and still depend on timing.
- A native-mask claim based on the SGLang/vLLM-Omni `mask` fields: N030 found them unwired or no-op.

**Evidence and tests:** all reports are listed with their SHA-256 values, timings and peaks in the [WP4 completion report](tasks/archive/closed-20261231/R2_WP4_QWEN_IMAGE_21_BACKEND_TASK.md#completion-report). Qwen dev: `runs/r2-wp4-qwen-{base-v2,service-v2,http-dev}/`. Qwen example: `runs/r2-wp4-qwen-{base-reference,service-reference,http-reference}/`. Superseded and bound nowhere: `runs/r2-wp4-qwen-base/` (stale after the admission fix) and `runs/r2-wp4-qwen-service/` (the failed attempt). Full suite: 2,940 passed, 17 skipped, 85.10% coverage; all static gates clean.

**Consequences:**
- The Qwen route is last in dev order and is reached only after FLUX and SDXL have both been tried.
- The shared-file edits made the FLUX service/HTTP and SDXL service evidence stale, so they were re-qualified and rebound in this change set. The FLUX base, FLUX reference base and SDXL base reports were still current and were not rerun.
- `configs/linux-h200.yaml` has no Qwen route. Linux live qualification remains `not_run`.

## 2026-09-25: R2 WP4 independent-QA fixes (APPROVE WITH FIXES)

**Task:** the QA batch in [R2 WP4](tasks/archive/closed-20261231/R2_WP4_QWEN_IMAGE_21_BACKEND_TASK.md#qa-fixes). Delegated Opus 5.5 implementer; nothing is committed or pushed. Research: [N033](docs/note/N033-qwen21-weellm-runtime-closure.md) (revised).

**Decisions:**
- **Admission tokenizer on `tokenizers` (P2-1):** the parent now loads `processor/tokenizer.json` with `tokenizers.Tokenizer.from_file` and wraps it in `_PinnedPromptTokenizer`, which exposes only the two calls admission uses and refuses `add_special_tokens=True`. Measured in a fresh interpreter: `AutoTokenizer` cost +678.7 MiB parent RSS, 4.53 s, imported Torch and Transformers and created `torchinductor_ADMIN` in TEMP; `tokenizers` costs +33.7 MiB, 0.46 s, imports neither and writes nothing to TEMP. Parity against the pinned `AutoTokenizer` is tested at the token-limit boundary, the RoPE frame boundary, the system-token drop (14) and literal special-token rejection. `tokenizers==0.23.2` is now pinned in `requirements-editor.txt` (already in both Windows locks). The served process tree peak RSS fell from 5,478,842,368 B to 4,756,717,568 B in the dev HTTP qualification.
- **Qualification commands are project-local (P2-1):** the three Qwen qualification entry points run inside `qualification_environment`, which applies the route's `managed_runtime_environment`, resets `tempfile`'s cached directory and fails if `tempfile.gettempdir()` is outside the project root.
- **Dev production order (P2-2), PM decision pending user confirmation:** option (b) was chosen. `qwen-image` is removed from dev `ordered_service_ids` but stays defined, enabled, `production_eligible: true`, bound to current evidence and servable. Option (a), flipping `production_eligible`/`evaluation_only`, was rejected for two reasons. The capability identity includes both flags, so flipping them changes the capability ID and stales the HTTP evidence, and reversing would need a re-qualification. And the coordinator still runs a listed evaluation-only route (it only refuses to accept it), so (a) would still spend about 6-7 minutes of GPU time per job. With two ordered routes, dev returns to `max_edit_rounds: 2`, candidate 900 s and job 2,400 s (margin 360 s). Reversal is configuration only: the four values in `tests/unit/test_qwen21_routes.py::_with_qwen_ordered`. The four ignored local evaluation profiles keep Qwen third, because they exist to evaluate it.
- **Budget rule scope (P3-10):** the load-time job rule is documented as necessary but not sufficient, because it does not bound queue waits, resource-domain gate or lease waits, or teardown overlap. The C06 three-route example moves from 2,940 s (zero margin) to 3,000 s.
- **Acquisition hardening (P3-1 to P3-5, P3-11):**
  - `.tmp/qwen21-acquisition` is classified safety-bound (the mandated project `.tmp` root), with a source comment. Per-run directories are removed on success; a failed run keeps only its log. 36 leftover run directories that no process was using were deleted.
  - `_reap` maps `TimeoutExpired` and `ProcessOwnershipError`/`OSError` to `Qwen21AcquisitionError("teardown_failed")`, and the job and process handles are still closed.
  - A destination that has content but fails verification is reported as `invalid_local_artifact` ("present but corrupt or unverified"), not as missing.
  - `lock_timeout_seconds >= stale_lock_seconds` is validated. Both package examples move `stale_lock_seconds` from 120 s to 30 s (lock timeout 60 s), so a retry after a killed child can reclaim its stale lock.
  - `ensure_qwen21_metadata` is removed; component acquisition is child-only.
  - Credentials load only with the explicit `qwen21-bootstrap --use-hf-token` flag and a token-authenticated profile. The flag without `--download`, or a flag/profile mismatch, fails with `credential_not_authorized`.
- **Hash scope (P3-7):** `local_editor.py` and `runtime_pins.py` are added to the Qwen base implementation files.
- **N033 references (P3-6):** the three N038 comments now point to N033. `config.py` is in the FLUX HTTP hash scope, but `cli.py` (the P3-11 flag) already forced the FLUX HTTP re-run, so the comment fix was applied rather than deferred.
- **Deferred as instructed:** P3-8. `editor_service.py` and `editor_process.py` were not edited; the unchanged FLUX service hash confirms it.

**Re-qualification:**
- Qwen dev: `runs/r2-wp4-qwen-{base-v3,service-v3,http-dev-v2}/`.
- Qwen example: `runs/r2-wp4-qwen-{base-reference-v2,service-reference-v2,http-reference-v3}/`.
- FLUX HTTP dev, eval and reference: `runs/r2-wp4-flux-http-{dev,eval,reference}-v2/`. These re-runs were forced because `cli.py` and `config.py` are in `flux2_private_http.IMPLEMENTATION_FILES`.
- Every other FLUX and SDXL report was checked offline against the current implementation hashes and is still current, so none was rerun.
- The re-qualified Qwen candidates are byte-identical to the earlier runs for the same seeds and batch composition.
- The first example HTTP attempt (`runs/r2-wp4-qwen-http-reference-v2/`, kept, bound nowhere) failed closed with "scheduler or idle cleanup differs: max_batch_size". Its two callers ran as two single-item batches: the candidate bytes differ from every batched run, and the reference case is identical. An immediate rerun passed. The 10 ms batch window over HTTP multipart admission is a timing race (one failure in five Qwen HTTP runs on this host); it is recorded as an open risk and not changed here, because the window is part of the qualified local configuration.

**Consequences:**
- Dev correction no longer reaches Qwen until the user confirms or reverses the PM decision.
- The parent editor service no longer imports Torch for Qwen admission.

## 2026-09-25: R2 WP11 transparent `deterministic_composite` preservation (PX-01)

**Task:** [tasks/archive/closed-20261231/PIXEL_EXACT_TASK.md](tasks/archive/closed-20261231/PIXEL_EXACT_TASK.md). Implemented by the delegated Opus 5.5 agent. The state is `REVIEWING`, independent QA is pending, and nothing is committed.

**Requirement (user decisions of 2026-09-25):**
- The strategy is explicit per route (`native_only | deterministic_composite`), with no fallback.
- The final takes candidate pixels only inside the reviewed binary support mask. The raw candidate stays immutable.
- Source, mask, raw and final hashes are bound, and outside-mask mismatch is zero on canonical EXIF-corrected RGBA8.
- The final is a lossless PNG, and the composite never claims that the editor preserved the outside pixels.
- The edge is hard by default, with an optional `inner_feather_px` band that stays inside the mask.
- Global edits keep the raw candidate (`tasks/STATUS.md` item 19).
- Every dev local route composites with feather 0 (item 19).

**Chosen design:**
- **Primitive:** a new, pure-Pillow `deterministic_composite.py`. Pipeline steps: a composite pre-call check (canvas, source and mask facts; the empty mask as a no-op), then the editor, raw technical verification, the composite, and final technical verification with zero tolerance. The visual verifier judges the final, and the result gate follows.
- **Editor request:** the editor receives `preservation_mode: semantic` under the composite, because `editor_contracts.py` (evidence-hashed) cannot be changed and the editor must not certify what it cannot prove. The job policy mode is enforced on the final.
- **Storage:** the final is a new `composite_candidate` artifact, linked from the hash-bound final report. There is no new DB column.
- **Receipts:** the API receipt gains `composite_final_sha256`.
- **Coordinator:** it treats the composite pre-call capability refusals (full mask, canvas, ambiguous source) as advanceable, zero-call rejections. Mask-binding defects are not advanceable.

**Deviation:** the brief said a composite request for a global edit is "refused". User item 19 superseded that: a global edit on a composite route keeps the raw candidate, with semantic preservation and no refusal.

**Rejected alternatives:**
- Dilating or thresholding the mask. This would widen edit permission.
- Feathering outward. This would change outside pixels.
- Reusing `PixelExactEvidence` for the composite. That would be a false backend claim.
- Storing the mask in the job store. The hash binding plus SAM determinism was enough for this task; see the PM question below.

**Evidence** ([N035](docs/note/N035-deterministic-composite-real-raster-review.md), artifacts in `runs/r2-wp11-live/`):
- **tags-mug, `gpu_live`:** in-process production composer, SDXL and FLUX. All 12 finals (hard edge and feather 4/8 on 4 cases) have zero outside mismatch on three independent measures.
- **C07 umbrella, `gpu_live`:** direct `editor-serve` calls, SDXL and FLUX.
- **Determinism:** the SAM mask and the seed-1729 raw candidates are byte-identical to the stored PM E2E candidates.
- **Outcomes:** SDXL on tags-mug was `not_completed` (the handle stayed white). FLUX on tags-mug was `needs_review` (the handle is red; Qwen raised one uncertain new issue).
- **Not run:** Qwen-Image (geometry envelope 1,048,576 < 1536x1024) and durable `correction-serve` through the composite.

**Stale evidence:**
- `flux2_private_http.IMPLEMENTATION_FILES` and `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` include `config.py`, `correction_composition.py` and `candidate_coordinator.py`, which changed again. Both reports were already stale from WP7; WP12 must re-qualify them after WP11 lands.
- Nothing else changed:
  - `qwen21` base/service, `embedding_live_smoke`, the SDXL `editor_smoke`/`editor_concurrency_smoke` and the FLUX service lists contain no changed file.
  - `doctor` is ok, and the SDXL durable route plus the FLUX and Qwen service capabilities load.

**PM decisions pending user review (item 18, conservative choices):**
1. **Empty mask.** An empty support mask on a composite route returns NO_OP before the editor, and the coordinator then pauses the job in `needs_review` rather than advancing. The QA fixes below give it its own reason code.
2. **Mask artifact.** Superseded by the QA fixes below: the support mask is now stored as a `support_mask` artifact.
3. **Review evidence gate.** Composite routes do not yet require a bound PM review-evidence file before they are production-eligible. The dev profile uses the composite on the user's decision alone.

**Tests:**
- New files: `test_deterministic_composite.py`, `test_composite_pipeline.py` and `test_config_preservation.py`.
- Updated: the coordinator, API, pipeline, production, route and assembly tests.
- Full suite: 3,208 passed, 17 skipped and 1 xfailed (the known deadline-rounding defect), with 85.99% coverage.

## 2026-09-25: R2 WP11 independent-QA fixes

**Trigger:** independent QA (Opus, agent review under user delegation) returned APPROVE WITH FIXES with no P0 or P1. The PM applied the conservative fix for each item under the user's away policy (`tasks/STATUS.md` item 18). Nothing is committed.

**Fixes:**
- **P2-1, 16-bit PNG.** Pillow 12.3.0 opens a 16-bit PNG silently as 8-bit `RGB`/`RGBA` (rawmode `RGB;16B`, high byte only; confirmed with a probe). `canonical_rgba8` now reads the IHDR bit depth itself and refuses any PNG source or candidate whose depth is not 8 with `composite_source_pixel_format_unsupported` or `composite_candidate_pixel_format_unsupported`.
- **P3-1, stored mask.** The exact support mask (at most `MAX_MASK_IMAGE_BYTES`) is stored as a new `support_mask` artifact kind. `CompositeRecord` carries it and checks its SHA-256 against the provenance. The final report links it as `composite.support_mask_artifact_id`. The new `verify_stored_composite` re-measures a stored composite from the job's source, raw, mask and final artifacts alone.
- **P3-2, automatic review.** User decision 114 (2026-10-02) permits `correction.review.mode: automatic` with `deterministic_composite` behind the D6 runtime gate: explicit existing measured verification, final-bound automated reports and persisted source/mask/raw/final/provenance binding. Missing or mismatched evidence pauses with `composite_evidence_unbound` only with exactly one reviewable stored candidate; persistence failures or absent/unreviewable records settle in terminal `needs_review`. This is composite-final preservation evidence, never editor preservation evidence.
- **P3-3, empty mask.** The coordinator pauses the empty-mask no-op in `needs_review` with its own reason `candidate_support_mask_empty` instead of `candidate_outcome_not_retry_safe`. The no-op must be exactly the zero-call PREFLIGHT shape with the single code `composite_support_mask_empty`. PM decision pending user review.
- **P3-4, mixed strategies.** User decision 114 (2026-10-02) approves the existing refusal of an `ordered_service_ids` list whose routes use different strategies, so a fallback never changes preservation semantics mid-job. A route outside the ordered list may differ. The validation is unchanged. Superseded by R-025 (decisions 156 and 203a, task R3-NATIVE-ONLY): an ordered list may mix strategies and each route is validated alone.
- **P3-5, colour metadata.**
  - The final carries the source's ICC profile and its `gAMA`, `cHRM` and `sRGB` chunks unchanged.
  - A candidate whose colour signature differs from the source's is refused with `composite_candidate_color_mismatch`. Absence counts as part of the signature, and the composite never converts colour spaces.
  - A PNG with `cICP`, `mDCV`, `cLLI` or `sBIT`, with a duplicated colour chunk, or with `iCCP` together with `sRGB` is refused as colour-ambiguous. Pillow drops `sRGB` when it writes an ICC profile, so that pair cannot be carried faithfully.
  - Provenance records `color_chunks` and `color_signature_sha256`, and re-verification checks both the candidate and the final against the source.
  - The real fixtures and candidates are 8-bit with no colour chunks (only `caBX`, which is not carried), so their outputs are unchanged.
- **P3-6, cost and cancellation.**
  - The feather loop checks a stop predicate before each MinFilter pass, and the composite checks it between steps. The pipeline predicate is true on cancellation, a passed work deadline, a non-boolean result, a bad clock or any error.
  - An interrupted composite reports `cancelled` or `timed_out`. If the stage check then sees neither, it fails as `composite_interrupted`, never a success.
  - The band is now computed once per composite instead of twice.
  - Measured on this host: about 17.4 ns per pixel per pass; 963 MiB peak RSS at 16 MP, independent of the feather. QA measured 16 MP at about 1.1 GB, 2.9 s at feather 0 and 40.5 s at feather 64.
  - At 67,108,864 px and feather 64 the band alone would take about 75 s, so a new required per-route `max_feather_pixel_passes` bounds `inner_feather_px × max_image_pixels`. The profiles use 2^30, which admits feather ≤ 16 at the dev pixel bound. RAM is governed by `max_image_pixels`, not by the feather.
- **P3-8, candidate binding.** `CorrectionJobStore.record_candidate` reads the hash-bound final report and, for a composite, checks that the raw, composite and mask artifacts belong to the job, have the right kind and have the SHA-256 values in the provenance. There is no DB schema change.
- **P3-7, settings hash.** The new required `correction.preservation` block, and now `max_feather_pixel_passes`, change the full-settings hash. Existing reviewed authorizations, support evidence and R1 manifests bound to the old hash are therefore stale, including the stored authorization of job `r2-tags-mug-20260925044605`. This is the expected fail-closed behaviour: they must be re-reviewed under the new profile, not rebound silently.

**Unchanged:** editor-serving evidence is not affected. The FLUX and Qwen HTTP reports were already stale through `config.py`, `correction_composition.py` and `candidate_coordinator.py` and still need WP12 re-qualification. The live artifacts under `runs/r2-wp11-live/` predate the colour fields, so their stored provenance is historical evidence (N035).

**Tests added:** 16-bit source and candidate, colour-ambiguity and colour-mismatch refusals, colour carry into the final, dropped colour metadata on re-verification, feather-loop stops, pipeline cancellation, deadline and transient-stop paths, the stored mask binding, `verify_stored_composite` from the store, `record_candidate` kind, job and digest forgeries, the empty-mask job reason, and the three new configuration rules. Two FLUX tests in `test_private_flux_evaluation.py` that set dev `review.mode: automatic` now switch the ordered routes to `native_only` first.

**Gates (CPU only):** 3,238 passed, 17 skipped and 1 xfailed (the known deadline-rounding defect), with 86.03% coverage. ruff, `ruff format --check`, flake8, bare mypy (126 files), compileall, `cmp AGENTS.md CLAUDE.md`, `git diff --check` and `doctor` are clean. The `runs/` count is unchanged at 161. No live run was repeated.

## 2026-09-26: R2 WP10 provider-aware VLM runtime settings

**Task:** [tasks/archive/closed-20261231/R2_WP10_VLM_RUNTIME_SETTINGS_TASK.md](tasks/archive/closed-20261231/R2_WP10_VLM_RUNTIME_SETTINGS_TASK.md). Implementer: Claude Opus 5.5 (`opus-implementer-high`). Research basis: N030 Part A plus the new Addendum D.

**What changed:**
- `src/image_correction/vlm_runtime.py` (new) owns the neutral `VlmRequestParameters` and one `VlmRuntimeAdapter` per runtime. Each adapter maps settings only to N030 field names for its researched pin, refuses undocumented fields before sending, and reads reasoning and usage from that runtime's own fields.
- `src/image_correction/vlm_evidence.py` (new) writes one metadata record per completion under `vision.reasoning_evidence.output_directory` (below `runs/`), plus the reasoning text only when `persist_reasoning_text` is true.
- `config.py` adds `vision.runtime`, the per-request thinking, budget, penalty, seed and stop fields, `stage_overrides` and `reasoning_evidence`. It renames the managed launch controls to `server_reasoning`/`server_reasoning_budget_tokens`, requires a researched pin in every mode, limits managed-local to llama.cpp, and checks the context guard against the largest stage output cap.
- `qwen_client.py` binds a client to one stage (`stage_role` plus `request`), sends `chat_template_kwargs.enable_thinking` on every request, and keeps reasoning apart from the answer. Empty content, a foreign reasoning field and reasoning returned while thinking is off all fail closed. It records evidence before any answer check and rejects the completion if that write fails.
- The callers now pass explicit stages: requirement planner (`planner`), audits (`audit`), visual verifier (`verification`), smoke image/concurrency (`base`), Sprint 4 (`audit`).
- All 14 tracked vision profiles and the four ignored local ones were updated, plus three new `configs/vlm-*.example.yaml`. Test-only `tests/support/vlm_chat_mocks.py` emulates vLLM and SGLang chat completions.

**Decisions not fixed by the brief (PM decision pending user review):**
1. **Budget required when thinking on llama.cpp and vLLM.** Omitting it would fall back to the llama.cpp server default or to unlimited on vLLM.
2. **Evidence metadata is always written; the write-failure policy is configurable** (superseded by the QA round below). The brief requires token counts to be recorded always. Every tracked profile sets `on_write_failure: fail`.
3. **Reasoning-field mismatches fail.** A vLLM-shaped `reasoning` field on llama.cpp or SGLang (or the reverse) fails as `runtime_response_mismatch`, and reasoning returned while thinking is off fails as `unexpected_reasoning_output`.
4. **External vLLM and SGLang profiles keep the approved GGUF 2-bit identity.** Serving another weight format needs a user decision.
5. **External runtimes also require the exact pin**, as the declared server identity. Nothing can verify it remotely.
6. **Stage overrides live under `vision.stage_overrides`** rather than in `requirement_planner`, so one validator covers the planner, audit and verifier.
7. **Seed is limited to 0..2^31-1** (deterministic on all three runtimes). There are at most four stop sequences of 1-64 characters, and whitespace-padded stops are rejected because the config model strips whitespace.

**Rejected alternatives:**
- One shared set of field names (N030 shows three different sets).
- Silently dropping a field a runtime does not document (all three accept unknown JSON without an error).
- Parsing reasoning text when content is empty.
- Turning thinking on in any tracked profile (user decision 21).

**Evidence:**
- **Tests.** `tests/unit/test_vlm_runtime.py` covers exact payloads per runtime and stage, startup failures, stage-override semantics, reasoning separation, usage parsing and the evidence sink. `tests/unit/test_vlm_chat_mock_contract.py` (`mock_contract`) runs the real OpenAI SDK against the vLLM and SGLang mocks. The isolation test now also covers the chat mocks and the VLM profiles.
- **`gpu_live` requalification on 2026-09-26.** Managed llama.cpp b10883 on the RTX 5070 with thinking off, under `runs/r2-wp10-live/`: image-dependence smoke (startup 2.8 s, 3.4/0.7 s calls), audit smoke (pass), concurrency smoke (overlap 3.9 s of 3.9 s wall), and one planner, audit and verifier pass through the production seams on the stored tags-mug request and WP11 SDXL final: planner complete, audit `awaiting_review`, verifier `reject`, 20.1 s. Peak board VRAM was 2,190-2,340 MiB and returned to 0 MiB.
- **Bounded thinking-on probe** (ignored local profile, budget 1,024 per stage). A request-level `enable_thinking: true` overrides the dev launch `--reasoning off`. All four calls returned separated reasoning and valid JSON: planner complete with the same ledger digest, audit `needs_review` (`observation_unresolved`) and verifier `reject`. It took 31.4 s and 117-1,159 completion tokens per call. llama.cpp reports no reasoning-token counter.
- `runs/r2-wp10-live/evidence-manifest.json` binds this evidence to the implementation and profile digests.
- vLLM and SGLang live: `not_run`.

**Stale evidence:**
- **Implementation-hash lists.** `config.py`, `qwen_client.py` and `qwen_smoke.py` changed, and all three are in `flux2_private_http.IMPLEMENTATION_FILES`; `config.py` is also in `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`. Both reports were already stale and still need WP12 re-qualification. No other implementation-hash list (`embedding_live_smoke`, editor smoke/concurrency, Qwen21 base/service) contains a changed file.
- **Full-settings hashes.** Every vision profile changed, so `runtime_config_sha256`, `runtime_settings_sha256` and the Gemini and embedding config digests change for those profiles. Reviewed authorizations and R1 manifests were already stale after WP11 P3-7 and still fail closed; the embedding report's digest is informational.
- **Qwen VLM live evidence.** Older Qwen VLM live evidence (Sprint 2/3 smokes) is historical; the WP10 runs above are the current managed evidence.

**Risks:**
- The 2B 2-bit quality limits in `docs/qwen-vlm.md` are unchanged.
- The thinking-on probe is one run, not a quality or latency qualification.
- The vLLM and SGLang mocks emulate only N030-recorded behavior.
- The external pin is declarative.
- The concurrency smoke evidence does not yet echo `runtime`/`request_settings` (image and audit smokes do).

### R2 WP10 QA fixes (APPROVE WITH FIXES round, 2026-09-26)

**What changed:**
- **P2-1 evidence policy and retention.** `vision.reasoning_evidence` now requires `on_write_failure` (`fail` or `record_in_result`), `retention_seconds` (1..31,536,000) and `max_records` (1..1,000,000). There are no defaults.
  - `record_in_result` keeps the completion and sets `OwnedRawResponse.evidence_write_failed`. It logs `vlm_evidence_write_failed` with stage role, runtime, completion tokens and a reasoning-present flag, never text.
  - After each write the sink prunes its own records oldest-first beyond `max_records` or older than `retention_seconds`, together with their `.reasoning.txt`. It also removes aged orphan text files and idle owner directories.
  - Pruning matches only the names the sink creates (owner `<fragment>-<12 hex>`, record `<stage fragment>-<16 hex>-<12 hex>`). It uses `scandir` without following links, skips symlinks and junctions (`os.path.isjunction`), and checks `realpath` containment before each unlink. A pruning error is logged and never fails the completion.
  - Every tracked, example and local profile sets `fail`, `604800` (equal to `correction.store.retention_seconds` where present) and `10000`.
- **P3-1.** `AsyncQwenClient` runs response normalization, and with it the evidence lock, write, fsync and prune, through `resources.run_non_abandonable_thread` whenever a sink exists. The loop keeps running, and cancellation waits for the write.
- **P3-2.** A reported reasoning count of `0` next to non-empty reasoning is recorded as `null` with the new source `runtime_usage_inconsistent`, on any runtime. A missing count stays `not_reported_by_runtime`.
- **P3-3.** In `managed_local`, a stage override that sets `sampling_top_k` or `sampling_min_p` to `null` fails at profile load. The same override remains valid on external runtimes.
- **P3-4.**
  - Each smoke invocation adds a 12-hex run token to its owner IDs (`qwen-smoke-<token>-<n>`, `qwen-concurrency-smoke-<token>-<n>`, `qwen-audit-smoke-<token>`), and the smoke evidence echoes `evidence_write_failed` per response.
  - The live driver moved to the tracked `scripts/wp10_vlm_live_requalification.py`, which has three subcommands:
    - `profile` writes an ignored per-run profile with its own evidence directory;
    - `stages` (requires `--confirm-live`) rebinds the stored request and edit IDs with `-wp10-<token>`;
    - `manifest` binds every evidence file plus every per-call record and reasoning-text file by path and SHA-256.
- **P3-5 and P3-6.**
  - New tests cover a profile load with `persist_reasoning_text: true` and a non-default `output_directory` reaching `vlm_evidence_sink_from_settings`.
  - `docs/qwen-vlm.md` gained a vLLM/SGLang live qualification checklist.

**Decisions (PM decision pending user review):**
- The async offload applies only when a sink is configured. Without a sink, normalization stays inline, because it does no I/O.
- Superseded phase-1 WP10 evidence was moved, not deleted, to `runs/r2-wp10-live/superseded/phase1-20260926/`. That covers `runs/vlm-evidence/` and the earlier run outputs, driver and manifest.
- The stage driver rebinds `request_id` so each run owns its identifiers. As a result, the planner ledger digest differs from the stored run: it now binds the new request ID. The audit-plan digest is unchanged.

**Evidence:**
- **CPU.** New and changed tests cover each fix:
  - `test_vlm_runtime.py`:
    - evidence policy: profile-load overrides, invalid values, missing fields, both write-failure policies;
    - pruning: by count, by age with orphans, and with foreign files, links, junctions and a linked root;
    - P3-2 counts, P3-3 overrides and the async loop-not-blocked test.
  - `test_wp10_requalification_script.py`: the driver helpers.
- **`gpu_live` rerun on 2026-09-26.** Managed llama.cpp b10883 on the RTX 5070, one heavy model at a time, under per-run labels in `runs/r2-wp10-live/`:
  - image smoke: 10 s;
  - audit smoke: 10 s, `unchanged`;
  - concurrency smoke: 9 s, overlap 3.72 of 3.79 s;
  - stages, thinking off: 18.8 s; gate `awaiting_review`; verifier `reject`;
  - bounded thinking-on probe: 30.2 s; reasoning in all 4 calls; gate `needs_review`; verifier `reject`.

  Peak board memory was 2,190-2,340 MiB, and the board read 0 MiB before and after every run. `runs/r2-wp10-live/evidence-manifest.json` (schema v2) binds 13 per-call records.

## 2026-09-26: R2 WP12-A0 store and test hardening

**Task:** WP12-A0 in [tasks/archive/closed-20261231/R2_WP12_INDEPENDENT_SERVICES_TASK.md](tasks/archive/closed-20261231/R2_WP12_INDEPENDENT_SERVICES_TASK.md). Implementer: Claude Opus 5.5 (`opus-implementer-high`). CPU only; nothing committed.

**What changed:**
- **P3-B, artifact lock heartbeat** (`model_artifacts.py`).
  - A transient `OSError`, `UnicodeError` or `ValueError` while the heartbeat reads or touches the lock no longer stops refreshes. The heartbeat retries every interval within a refresh budget of `stale_after - interval`, derived from the existing stale-age and interval values.
  - When the budget runs out, or the lock file is removed or shows another token, the lock is marked lost. `ensure_held()` runs just before promotion, and the bootstrap then raises `ArtifactLockLostError`. It does not promote, and it keeps the shared download cache, which a new owner may now be using.
  - Refreshes use `os.utime`, which never recreates a removed lock file.
- **P3-C, planning store I/O off the event loop** (`correction_runtime.py`).
  - Root cause: `DurableCorrectionRuntime.execute_planning` ran synchronous SQLite work on the event loop. A watchdog sampler under 16 CPU burners caught `store.add_artifact` holding the loop for 0.25-0.28 s, which delayed the API's `asyncio.timeout` for an unrelated request.
  - The begin (stale check, deadline, PLANNING transition), the failure and cancel settlement, and the post-gate persistence now run in worker threads through `run_non_abandonable_thread`.
  - A cancellation that arrives while the PLANNING transition is running is deferred until that thread finishes. The job it started is then settled like a cancelled gate: CANCELLED if cancellation was requested, otherwise `planning_outcome_ambiguous`.
  - The flaky test and its 0.15 s bound are unchanged.
- **P3-1, per-commit tokens** (`commit_identity.py`, new; `correction_jobs.py`, `gemini_call_ledger.py`, `knowledge_store.py`).
  - Every write inserts one immutable `(generation, random 16-byte token)` row. Triggers forbid UPDATE and DELETE on these rows.
  - Validation reads the current generation, its token and the stored token at the generation this process last saw, all in one SQL statement. A missing or different token at a seen generation fails closed with "commit generation was reused". A lower generation is still reported as a rollback.
  - Schemas: correction 5 to 6, ledger 3 to 4, knowledge 2 to 3.
  - The migration is additive. Existing rows are untouched; only the schema version changes, and the knowledge store seeds a token at its current generation. A current-schema file without its token fails with "commit token is missing". In the knowledge store, a pre-token schema that already holds a token row fails with "commit tokens conflict with its schema version". In the other two stores, a leftover token row at the next generation fails as a reused generation. None of these files is rewritten.
  - Older code refuses the newer schemas.
- **WP11 P3-A, colour pre-check** (`deterministic_composite.py`, `correction_pipeline.py`, `correction_composition.py`, `config.py`, nine tracked profiles).
  - The new required route field `correction.preservation.<route>.candidate_color_metadata` is `untagged` or `undeclared` for a composite and `null` for `native_only`. There is no default.
  - For an `untagged` route, a source carrying an ICC profile or a `gAMA`, `cHRM` or `sRGB` chunk is refused before the editor call. The refusal is `composite_route_output_color_mismatch`, which is in `COMPOSITE_PRECALL_REFUSALS`, so the ordered policy advances.
  - The post-call `composite_candidate_color_mismatch` check is unchanged.
- **WP10 QA follow-ups.**
  - P3-1: the WP10 driver rebuilds the edit request from `edit_request.json` plus `source.png` and `mask.png`, whose SHA-256 and byte counts are checked. It refuses references and region guides that have no stored bytes, and `pickle` is gone. A scratch check showed the JSON rebuild equals the earlier pickled request for `runs/r2-wp11-live/sdxl-tags-mug`.
  - P3-2: `vlm_evidence._contained` treats a `commonpath` `ValueError` as outside.
  - P3-3: `record_in_result` is renamed to `warn_and_continue`, and the old name is rejected. Profiles keep `fail`.
  - P3-4: new public seams `correction_runtime.planning_request` and `RequirementAuditRuntime.managed_clients`.
  - P3-5: the whole-root pruning behaviour is documented in the `vlm_evidence` docstring and `docs/qwen-vlm.md`.

**Decisions (PM decision pending user review):**
- The route colour declaration is a required field, not an inferred default. `configs/dev.yaml` declares its managed SDXL, FLUX.2 and Qwen-Image routes `untagged`. Evidence: code inspection shows the adapters save a fresh Pillow image as PNG without colour options, and N035 records that the real raw candidates carry no colour chunks. The external vLLM-Omni and SGLang examples declare `undeclared`.
- The pre-check runs after the empty-mask no-op check, so an empty mask is still reported as a no-op.
- The knowledge store, which does not commit when it opens, seeds a token at its current generation during migration. The correction store and the ledger commit when they open, so their migrating startup commit carries the first token. Generations before the migration stay unverifiable in all three stores.

**Rejected alternatives:**
- Widening the P3-C bound, which would hide the loop blocking.
- Hashing whole rows per commit, which is costly and unnecessary: the random token already identifies each commit.
- Treating an untagged candidate as sRGB.
- Deleting the shared download cache when the lock is lost, since a new owner may be using it.

**Evidence (unit, CPU):**
- **Repetition runs.** Each regression was run 200 times on HEAD `9f68930` code (a scratch copy) and on the new code:
  - P3-B lock test: HEAD 200/200 failed; new 200/200 passed.
  - P3-1 ABA tests: HEAD 1200/1200 failed (`DID NOT RAISE`); new 1200/1200 passed.
  - P3-C loop-thread test: HEAD 800/800 failed; new 800/800 passed, plus 200/200 for the begin-cancellation test.
- **The original flaky test under 16 CPU burners:** HEAD failed 4 of 400 runs (0.20-0.31 s); new code passed 600 of 600.
- Full gates are listed in the WP12-A0 completion report.

**Stale evidence:**
- The WP10 manifest `runs/r2-wp10-live/evidence-manifest.json` is stale. It hashes `config.py`, `qwen_client.py`, `requirement_runtime.py`, `vlm_evidence.py` and the driver script. WP12-B re-runs it.
- The FLUX private HTTP and Qwen21 HTTP qualification hash lists include `config.py`, `qwen_client.py` and `correction_composition.py`. Those reports were already stale.
- Every profile with a `correction` section changed, so its full-settings hash changed.

**Risks:**
- `run_candidates`, the interrupt paths and `candidate_coordinator` still do synchronous store I/O on the loop; these are open items.
- ~~`DurableCorrectionRuntime.request_cancel` runs in a worker thread and calls `Task.cancel()` there, which asyncio does not make thread-safe.~~ Fixed in the QA fix round below (P2-4).
- Ignored `configs/evaluation/*.local.yaml` profiles fail to load until they add `candidate_color_metadata`.

### QA fix round (QA verdict APPROVE WITH FIXES)

**What changed:**
- **Knowledge migration race** (P2-1, `knowledge_store.py`). The schema version is read again after `BEGIN IMMEDIATE`, and the store acts only on that value. A concurrent opener that already migrated the file is seen there, so the file is neither updated nor re-seeded. Before, the second opener failed with "commit tokens conflict".
- **Lost-lock cache** (P2-2, `model_artifacts.py`). The new `still_held()` never raises. The bootstrap removes the shared cache only while the lock is provably held, whatever the error. An unreadable lock file counts as not held: an orphaned cache is harmless, while removing a cache the new owner is using is not.
- **Planning cancellation window** (P2-3, P2-4, P3-5, `correction_runtime.py`).
  - `_planning_tasks` now means "cancellable". It is registered before the begin thread and released before any settle or persist await. `_planning_owners` stays until planning returns, so the drain paths still wait for an in-flight settle.
  - `request_cancel` cancels through a loop-thread check (`call_soon_threadsafe` when called off-loop). A late request therefore never cancels a settling task or the dispatcher's later work.
  - The settle retries once after a stale ETag. The persist path absorbs only a concurrent cancel request, and never writes an artifact twice.
- **Pre-DDL schema check** (P3-1, `correction_jobs.py`). An unknown or newer schema, or schema 6 without its token table, is refused before the autocommitting DDL.
- **Named generations** (P3-2). All three stores name the generation in missing-token and reused-generation errors. The upgrade rule "stop every older process before upgrading" is in `docs/architecture.md`.
- **Minimum lock stale age** (P3-3). A stale age below 0.03 s (three minimum heartbeat intervals) is rejected, so the refresh budget is always positive.
- **Lock clock assumption** (P3-4). Stated in the lock docstring and `docs/model-storage.md`: waiters use wall-clock mtimes, and the owner uses a monotonic budget, so both need one shared host clock.
- **WP10 driver** (P3-6). `_inside_project` treats a `commonpath` `ValueError` (another Windows drive) as not contained.
- **Colour evidence** (P3-7, `docs/editors.md`). The per-route evidence for `untagged` is now separate. SDXL and FLUX.2 rest on code inspection plus the chunk-free raw candidates in `runs/r2-wp11-live`; Qwen-Image rests on code inspection only. The page also records the consequence: any colour-chunked PNG source, including one with only `sRGB`, is refused before the call on every dev route.

**Correction to the decision above:** the earlier text credited N035 for the colour evidence. The raw candidates actually checked are the four in `runs/r2-wp11-live` (SDXL and FLUX.2). No Qwen-Image raw candidate was checked.

**Rejected alternatives:**
- Clamping the refresh budget to a positive floor. A silent clamp would make the configured stale age mean something else; validation fails clearly instead.
- Popping the only planning registry before the settle, as literally suggested. The drain paths (`request_cancel_and_interrupt`, `interrupt_cancelled`) would then return before the settle finished, so a separate owner registry keeps them.
- Retrying the whole persist on conflict, which could write the review bundle twice.

**Evidence (unit, CPU).** Every probe in `.tmp/qa-a0/` became a deterministic test:
- On a pre-fix copy of the tree (`.tmp/wp12a0/preqa/`): 19 changed cases failed 190/190 over 10 runs each, and the WP10 path test failed once.
- On the new code, 21 cases (including one control) passed 1,260/1,260 over 60 runs each. The concurrency subset also passed 420/420 under 16 CPU burners.
- Full suite: 3,415 passed, 17 skipped, 1 xfailed; coverage 86.22%.

## 2026-09-26: R2 WP12-A1 service independence

**Task:** WP12-A1 (steps 2-6) in [tasks/archive/closed-20261231/R2_WP12_INDEPENDENT_SERVICES_TASK.md](tasks/archive/closed-20261231/R2_WP12_INDEPENDENT_SERVICES_TASK.md). Implementer: Claude Opus 5.5 (`opus-implementer-high`). CPU only; nothing committed. Research: [N036](docs/note/N036-wp12-service-independence-audit.md) and [N037](docs/note/N037-wp12-service-boundary-libraries.md).

**What changed:**
- **Standalone profiles** (`config.py`, `configs/services/*.example.yaml`, `cli.py`).
  - The new `service_profile` must be declared in every YAML profile. It is `null` for a full single-host profile, or one of `sam3`, `editor`, `vlm`, `knowledge`, `embedding` or `correction`.
  - A standalone profile validates only its own sections. `load_service_settings` refuses a profile of another kind.
  - The correction example reaches the VLM, SAM, editors and embedding only through HTTPS endpoints with their own keys and identities.
- **Inbound boundary** (`service_boundary.py`, new).
  - Keys are loaded through `SecretLoader` and must have at least 32 printable ASCII characters.
  - One `Authorization` header is compared with `hmac.compare_digest`. A failure returns a fixed 401 with `WWW-Authenticate: Bearer`, and the key is never logged.
  - Header formats: SAM 3 and the editor keep their raw-header wire format (their existing `authorization_value` is now wired from the key file); the other services use Bearer.
  - `/health` is public; for correction the public route is `/health/live`.
  - Knowledge and correction map the key to one configured `gateway_actor_id` through `GatewayKeyActorAuthorizer` and `gateway_key_request_authorizer`.
  - Embedding gained `/health` and `/v1/service-info`; knowledge gained `/health`.
- **TLS.**
  - `tls.mode: service` preflights `load_cert_chain` and passes `ssl_certfile` and `ssl_keyfile` to uvicorn.
  - uvicorn `proxy_headers` is always `False`, because its `FORWARDED_ALLOW_IPS` environment fallback is hidden configuration. `tls.mode: proxy` wraps the app in `ProxyHeadersMiddleware` with the explicit loopback proxy list.
  - Remote client URLs must be HTTPS, and managed client URLs follow their service's TLS mode.
- **VLM gateway** (`vlm_gateway.py`, new; `vlm-serve`). This is an authenticated front for the managed llama.cpp replicas, which stay on loopback without `--api-key`. It provides:
  - bounded admission (429) and request and response byte bounds (413 and 502);
  - a deadline (504);
  - non-streaming chat only, for the configured alias only;
  - `trust_env=False` on the upstream call;
  - a per-replica GPU lease reported in service-info.
- **GPU sharing** (`gpu_lease.py`, `host_service_set.py`, new).
  - Every managed GPU section requires a `gpu_sharing` block.
  - Leases are OS file locks per CUDA index, taken all-or-nothing, with a bounded wait (`host_lease`) or no wait (`dedicated`).
  - Hooks:
    - SAM and editor slots take the lease before creating an adapter and release it after unload;
    - the Qwen supervisor takes it before spawning and releases it after a stop;
    - the managed embedding factory takes it per backend, including the knowledge curator's in-process embedding.
  - A failed unload or stop keeps the lease until process exit.
  - The host service set enforces that no `dedicated` GPU is claimed twice, and that the server is a member.
- **Carried P3 items:**
  - reused-generation errors name the generation;
  - the new `CorrectionPlanningAlreadyActiveError` is not recorded as a background failure;
  - the drains use `asyncio.wait`;
  - `model_setup.bootstrap_stale_lock_seconds` configures `ArtifactBootstrapper.stale_lock_seconds`.

**Decisions (PM decision pending user review):** these are listed in the WP12-A1 completion report. The main ones:
- the VLM gateway instead of llama.cpp `--api-key` or TLS;
- proxy mode is loopback-only and requires a key;
- the key length minimum is 32;
- the health routes are public;
- the development lease timeouts are SAM 60, editor 120, VLM 60 and embedding 30 seconds;
- `dedicated` is allowed only in standalone profiles;
- an embedding lease timeout returns 503.

**Rejected alternatives:**
- Relying on llama.cpp `--api-key`, which uses a non-constant-time comparison and partial key logging.
- Enabling uvicorn `proxy_headers`, which has a hidden environment fallback.
- PID-file leases, which a crash would strand.
- Reading `CUDA_VISIBLE_DEVICES` to translate indices, which is hidden state. The host set compares configured indices, and that requirement is documented.

**Evidence (unit, CPU, Windows):**
- 99 new tests.
- The lease, concurrency and boundary files passed 50 of 50 fresh-process runs.
- Full suite: 3,516 passed, 17 skipped, 1 xfailed; coverage 86.51%.

See the completion report for details. It includes a real loopback uvicorn TLS round trip and a killed-child lock release. Linux lock behaviour relies on documentation and CI, and live TLS or remote runs are `not_run`.

**Stale evidence (do not re-bind):**
- `flux2_private_http.IMPLEMENTATION_FILES`;
- `qwen21_qualification.SERVICE_IMPLEMENTATION_FILES` and `HTTP_IMPLEMENTATION_FILES`;
- `editor_concurrency_smoke._service_implementation_sha256`;
- the `flux2_service_concurrency_smoke` service list;
- `embedding_live_smoke._IMPLEMENTATION_FILES`;
- `scripts/wp10_vlm_live_requalification.IMPLEMENTATION_SOURCES`;
- the full-settings hashes of every profile.

## 2026-09-26: R2 WP12-A1 QA fix round

**Task:** the WP12-A1 QA and security review returned APPROVE WITH FIXES (P1-1, P2-1, P2-2, P3-1 to P3-13). Same implementer and constraints; CPU only; nothing committed. The completion report, Configuration audit and Handoff are in [the WP12 task file](tasks/archive/closed-20261231/R2_WP12_INDEPENDENT_SERVICES_TASK.md#wp12-a1-qa-fix-round-2026-09-26). Library evidence: [N037](docs/note/N037-wp12-service-boundary-libraries.md) (revised).

**What changed:**
- **Outbound CA trust (P1-1).** New `outbound_tls.py`. Every outbound binding declares `tls_ca_bundle_file`. A bundle is a project-relative PEM outside `.secrets/`, at most 4 MiB, preflighted with `ssl.create_default_context(cafile=...)` and passed as `verify=<context>` to httpx and to the OpenAI SDK's `http_client`. `null` keeps certifi (every client has `trust_env=False`, so `SSL_CERT_FILE` cannot change it). No client can disable verification, and a source test enforces that.
- **VLM gateway request contract (P2-1).** `validate_gateway_request` accepts only the WP10 fields, inline PNG/JPEG/WebP data URLs within the image budgets, `n = 1`, no streaming and a required max-tokens field capped at the largest stage `max_output_tokens`. It rejects duplicate JSON keys and non-finite numbers and forwards canonical JSON.
- **Lock-free lease snapshot (P2-2).** `QwenServerSupervisor.gpu_lease_snapshot` reads a separate small lock, so `/health` and service-info stay prompt while a replica start holds the supervisor lock.
- **P3 items:** raw-byte key comparison in SAM and the editor (non-ASCII header is 401); no docs routes on any service app; encrypted TLS keys refused by a failing password callback; one key grammar at load; `GpuLeaseConflictError` mapped to 503 `gpu_lease_conflict` everywhere; the lease closes its descriptor on an unexpected lock error; `security` required in `_run_composition`; `model_setup.bootstrap_lock_timeout_seconds` in every profile; `vision.service.max_open_connections` as uvicorn's guard; a per-service key test for the correction example; `cryptography==50.0.1` declared in `requirements-dev.txt`; the embedding service reports unhealthy after a failed close.
- **Extra fix found while testing P3-13:** the embedding HTTP layer mapped `managed_embedding_cleanup_failed` to 400. It is now 503, and `/health` reports `backend_cleanup_failed` for that state.

**Decisions (PM decision pending user review):**
- A loopback HTTPS endpoint must name a CA bundle; a CA bundle may not be under `.secrets/`; `null` means certifi.
- The gateway max-tokens cap is the largest stage `max_output_tokens`; roles are `system`, `user` and `assistant`; an absent `n` or `stream` is forwarded as `1` and `false`.
- P3-10: admission keeps 429; a new required `max_open_connections` (greater than admission) is the uvicorn guard and returns uvicorn's 503. The guard counts unauthenticated and idle connections, so a remote bind needs a proxy or ACL.
- Docs routes are also disabled on the legacy `api.py` and `correction_api.py` apps.
- The embedding `/health` 503 exposes a public reason code (`gpu_lease_stranded` or `backend_cleanup_failed`).
- P3-11: the three editor bindings in the correction example name one editor host and share its one key; no key is shared between two services. This is enforced by a test rather than changed.

**Rejected alternatives:** `verify=False` or a custom unverified context (never allowed); making uvicorn return 429 by patching its flow control (private API); a CA bundle under `.secrets/` (agents may not read that root); a `lock_timeout_seconds` default in source.

**Open items:** the knowledge API's in-process embedding path refuses loads after a stranded lease, but its `/health` does not yet report it; the qualification harnesses (`flux2_private_http`, `qwen21_qualification`) still build loopback plain-HTTP `httpx.Client`s without a CA setting, which is correct only while they stay on loopback HTTP. (Both closed in QA round 2 below.)

## 2026-09-26: R2 WP12-A1 QA round 2

**Task:** QA round 2 returned APPROVE WITH FIXES with P3 items 1-8 and finding 9 to record. Same implementer and constraints; CPU only; nothing committed. Report, Configuration audit and Handoff: [the WP12 task file](tasks/archive/closed-20261231/R2_WP12_INDEPENDENT_SERVICES_TASK.md#wp12-a1-qa-round-2-2026-09-26). Library evidence: [N037](docs/note/N037-wp12-service-boundary-libraries.md) (revised).

**What changed:**
- **CA bundle containment (item 1).** `.secrets` is compared with `casefold()`, and `resolve_ca_bundle` refuses a resolved path under `<root>/.secrets`, so a junction or symlink cannot reach it.
- **Gateway images (items 2-3).** The declared `data:image/<type>` must match the magic bytes read by `image_headers.read_encoded_image_header` (`image_type_mismatch`); an undecodable image or one over `max_image_pixels` is `invalid_image`; images are counted across messages against `max_images_per_request` before decoding (`image_count_exceeded`).
- **Gateway schema caps (item 3).** `max_json_schema_bytes` (compact UTF-8 of `json_schema`, at most `max_request_bytes`) and `max_json_schema_depth` (dict and list nesting, root = 1, measured iteratively). The four new `vision.service` fields are required, validated and set in `configs/services/vlm.example.yaml` (66 images, 67,108,864 pixels, 12,582,912 bytes, depth 16). Measured real-client schemas: at most 0.3 MB and depth 7; the contract maximum is about 9.7 MB (`.tmp/wp12a1/measure_schemas.py`). The QA probe's 32 real client bodies all pass.
- **Gateway samplers (item 4).** WP10 ranges: seed up to `MAX_SEED` (2,147,483,647, inside uint32), `top_k` up to `MAX_TOP_K`, the float ranges of `VisionStageOverrides`, and the WP10 stop contract (`validate_stop_sequences`: at most four unique, non-empty sequences of 64 characters). The old gateway-only limit of 16 stop sequences is gone.
- **Knowledge `/health` (item 5).** Shared `managed_embeddings.managed_embedding_health_reason`; the knowledge app takes a `health_reason` callable, wired by `compose_curator_service` for an owned in-process embedding.
- **Outbound key files (item 6).** A `RuntimeSettings` validator refuses one `service_api_key_file` shared by bindings to different `(scheme, host, port)` listeners; one listener may share. `configs/README.md` also says each `editor-serve --service-id` process has its own inbound key file.
- **Handshake tests (item 7).** Real loopback TLS round trips for Images Edit (sync and async), async embeddings and async Qwen: CA A succeeds, CA B fails with `CERTIFICATE_VERIFY_FAILED`.
- **Harness preflight (item 8).** The FLUX and Qwen HTTP qualification harnesses refuse a listener whose TLS mode is not `none` before any process starts. They also refuse a listener with an inbound key, because their loopback calls send none (PM decision pending user review).
- **Finding 9 accepted:** the uvicorn connection guard can be filled before authentication; a remote gateway bind must sit behind a proxy or network ACL. Documented in `configs/README.md` and `docs/architecture.md`.

**Decisions (PM decision pending user review):** the example caps above; key-path comparison is case-insensitive (fails closed on case-sensitive hosts); the harness also refuses an inbound key; the gateway float ranges are mirrored in `vlm_gateway.py` (pinned to config by a test) so the hash-bound `vlm_runtime.py` stays unchanged; a pixel-bound failure reports `invalid_image` rather than a separate code.

**Rejected alternatives:** editing `vlm_runtime.py` to export the float ranges (would stale WP10 evidence); decoding images fully to check type (header read is enough); a separate schema-size field outside `vision.service`.

**Open item:** the gateway still forwards a schema `$ref` string unchanged (the QA probe case `json_schema_remote_ref`); whether llama.cpp's grammar conversion can fetch a remote reference is not verified here.

## 2026-09-26: R2 WP12-A1 QA round 3

**Task:** QA round 3 returned APPROVE WITH FIXES with three P3 items. Same implementer and constraints; CPU only; nothing committed. Report and Configuration audit: [the WP12 task file](tasks/archive/closed-20261231/R2_WP12_INDEPENDENT_SERVICES_TASK.md#wp12-a1-qa-round-3-fixes-2026-09-26).

**What changed:**
- **Gateway float overflow (P3-A).** `vlm_gateway._in_float_range` catches `OverflowError` and `ValueError` from `float(value)`. A JSON integer such as `10**400` for `temperature`, `top_p`, `min_p`, `presence_penalty` or the repetition field is now `invalid_request`, not a 500.
- **Key ownership (P3-B).** `RuntimeSettings.validate_outbound_service_key_files` now gives every key file in a profile exactly one owner. Owners are an outbound `(scheme, host, port)` listener, one inbound listener section (`segmentation.service` and each managed editor `service` per `service_id`, `vision.service`, `knowledge.api`, `knowledge.embedding_service`, `correction.service`), or the Gemini provider (`editor.gemini.api_key_file`). The comparison is still separator- and case-normalized. Managed deployments cannot set `service_api_key_file`, so a service's own client never needs to reuse its inbound key. All 36 tracked runtime profiles and examples still load.
- **Windows bootstrap lock race (P3-C, pre-existing since `c07bc6a4`).** On Windows, the exclusive create of a lock file that another holder has just unlinked, while it is still open, fails with `PermissionError` (EACCES) until the delete completes. `model_artifacts._EXCLUSIVE_CREATE_BUSY_ERRORS` is `(FileExistsError, PermissionError)` on Windows and `(FileExistsError,)` elsewhere. `InterProcessArtifactLock.__enter__` retries both within the same deadline. The lock is held only after a successful `O_EXCL` create, so it cannot be double-held; a persistent permission error still ends in `ArtifactLockTimeoutError`. Before the fix, a 4-thread × 300-round stress leaked 15-17 `PermissionError`s per 1,200 acquisitions; after the fix it leaked none, and there was never more than one holder (`.tmp/wp12a1/r3_stress_compare.py`). This closes the follow-up flagged in QA round 2 (chip `task_ffa5140f`).

**Decisions (PM decision pending user review):** an inbound key file and the Gemini key file may not also be used as an outbound key file in the same profile, even if their contents would be a different key; two managed editor runners with different `service_id` values may not share an inbound key file; a `PermissionError` from the lock create is treated as busy only on Windows.

**Test adjusted:** `test_wp12_service_boundary.py::test_knowledge_and_embedding_fail_closed_without_their_key_file` had given one absent key path to two inbound listeners. P3-B now refuses that, so each listener names its own absent file; the fail-closed assertion is unchanged.

**Evidence:** full suite 3,667 passed, 17 skipped, 1 xfailed, coverage 86.62%. The four touched test files passed 20 of 20 fresh-process runs. 10 of 10 round-3 mutants and 21 of 21 round-2 mutants behave as expected. Nothing is newly stale.

**Rejected alternatives:** retrying `PermissionError` on every platform (on POSIX it is a real setup error and should fail at once); a separate retry budget for `PermissionError` (the one deadline keeps the fail-closed timeout).

## 2026-09-26: R2 WP12-A2 served Images Edit and user decisions 25, 26 and 30-35

**Task:** the WP12-A2 brief in [the WP12 task file](tasks/archive/closed-20261231/R2_WP12_INDEPENDENT_SERVICES_TASK.md#wp12-a2-brief-editor-images-edit-endpoint-and-user-decisions-25-26-and-30-35-dispatch-after-the-a1-commit). Claude Code, Claude Opus 5.5, `opus-implementer-high`, effort high, skills config-audit and handoff-report. CPU only; no GPU, network, paid call or `.secrets/` access; nothing committed. The completion report and Configuration audit are in the task file under "WP12-A2 completion report". Library evidence: [N039](docs/note/N039-wp12-a2-served-images-edit-and-composite-transforms.md) and [N038](docs/note/N038-vllm-sglang-gguf-multimodal.md).

**What changed:**
- **Served endpoint.** `editor-serve` exposes `POST /v1/images/edits` for SDXL, FLUX.2 Klein and Qwen-Image-2.1 (`images_edit_endpoint.py`, `create_editor_app`). It shares admission, deadline, key and error mapping with `/v1/edit`, parses multipart as a bounded stream, decodes the route's declared mask encoding strictly and passes the prompt verbatim through the new optional `EditRequest.transport_prompt`. `EditRequest.strength` is a per-request override; both new fields are dropped from serialization when unset, so no earlier request hash changes.
- **Correction switch.** Correction reaches the managed editors only through per-route `editor.openai_images_routes` bindings and the WP7 executor; ordered managed `project_editor_v1` routes are refused before any store opens. Loading cross-checks a binding against the managed listener with the same URL. `prompt_projection` (`edit_instruction_v06` or `sdxl_clip_v1`) keeps SDXL's CLIP-sized prompt.
- **QA findings:** P2-B clamp on both endpoints (xfail removed, 2,040.0 s control); P2-A per-caller admission times in the service observation and both HTTP runners; P3-8 named Qwen reference ceiling; P3-A Qwen template control tokens are the input rejection `prompt_reserved_token`.
- **Decisions 25 and 26:** an `sRGB`-chunk-only source composites with an untagged candidate (`candidate_color_interpretation: untagged_as_srgb` in provenance); `linux-h200.yaml` sets `on_write_failure: warn_and_continue`.
- **Decisions 31-33:** `vlm_identity.py` pins `Qwen/Qwen3.5-2B`@`15852e8c…` with the N038 file table; vLLM and SGLang refuse the GGUF identity; `weight_quantization` (`none`/`fp8`) maps to the launch flags (vLLM `fp8_per_tensor` with a `visual.*` ignore list).
- **Decisions 30 and 35:** optional per-route `mask_dilation_px` and `max_resolution` in `correction.preservation`, composite routes only. `composite_transport.plan_sent_edit` builds the request actually sent (dilated mask, BICUBIC source and reference downscale, NEAREST mask), the pipeline preflights that canvas, and the composite restores the candidate with BICUBIC and composites inside the reviewed-or-dilated mask. Provenance and `verify_stored_composite` bind and recheck the reviewed mask, band counts, sizes, scales and hashes.
- **Decision 34:** `enable_model_cpu_offload: true` is refused on FLUX.2 and Qwen-Image routes; the WeeLLM budgets remain the memory control.

**Defect found and fixed during the work:** the Images Edit and Gemini route callbacks revalidated the durable store against the sent source's digest. On a downscaling route that digest differs from the reviewed one, so every such edit would have failed with `editor_execution_failed`. Both callbacks now revalidate against the reviewed digest and accept a different sent source only when `max_resolution` is set. The executor-level test found it; a Gemini test now covers the same guard.

**Decisions (PM decisions pending user review):** the `*-images-edit` route IDs; keeping the dev routes' production posture with all-zero evidence digests, so composition fails closed until WP12-B; client bindings allowlist only `seed`; the R1 examples and the ignored local profiles stay on project routes, so durable correction with them is refused at composition until they are migrated; a missing mask on a masked route is refused (`mask_required`) rather than read as "edit everything"; multipart text parts may not carry a content type; the binding cross-check rules; decision 25 based on the candidate's actual colour facts; `weight_quantization` as an optional key; dilation and resolution as optional keys that require `deterministic_composite`; dilation counted twice in the cost bound; a global edit that needs a downscale is refused as advanceable `unsupported`; the size multiple comes from the route's geometry, else 1; preflight is deferred onto the sent canvas; the reviewed mask is a second `support_mask` artifact; re-verification re-derives the sent source (same Pillow build assumed); decision 34 implemented as a refusal because the pinned stack cannot support it.

**Rejected alternatives:** calling Diffusers offload on WeeLLM pipelines (it would re-home meta-tensor streamers without an error); treating a missing mask as a full-canvas edit (widens permission implicitly); Lanczos restoration (excluded by decision 35); resizing a global edit's candidate back to the source (not restorable exactly, so no exact outside-mask guarantee exists).

**Evidence:** full suite 3,857 passed, 28 skipped, coverage 86.78%; 55 of 55 mutant runs (50 mutants) fail without their fix; the endpoint, transport and editor-service test files passed 50 of 50 fresh-process runs; all static gates pass. All of this is CPU contract evidence; no served endpoint has run on GPU. Every editor base, service and HTTP report, the Gemini smoke evidence and the WP10 VLM requalification are stale by hash scope; nothing was re-bound.

## 2026-09-26: R2 WP12-A2 QA fix round (APPROVE WITH FIXES)

**Task:** apply the independent-QA fixes to the uncommitted WP12-A2 tree. Claude Code, Claude Opus 5.5, `opus-implementer-high`, effort high, skills config-audit and handoff-report. CPU only; nothing committed; no evidence re-bound. The round-2 report and Configuration audit are in [the WP12 task file](tasks/archive/closed-20261231/R2_WP12_INDEPENDENT_SERVICES_TASK.md) under "WP12-A2 QA fix round 2". Library facts: the round-2 addendum of [N039](docs/note/N039-wp12-a2-served-images-edit-and-composite-transforms.md).

**What changed:**
- **P2-1 masks.** Both served mask encodings require an 8-bit, single-frame PNG. `image_headers.read_png_structure` walks the chunks to IEND and reports the IHDR bit depth and any APNG chunk, because Pillow narrows 16-bit colour PNGs to 8-bit modes and reports a one-frame APNG as `n_frames == 1`. `binary` now accepts only mode `L`.
- **P3-8 sources.** `canonical_rgba8` refuses an APNG source by the same chunk scan (`composite_source_multiframe`).
- **P2-2 FLUX prompt length.** The pinned Diffusers pipeline truncates the templated prompt at `max_sequence_length` (512). The adapter now passes 512 explicitly and refuses a longer prompt (`prompt_too_long`) after counting it with the pipeline's own tokenizer and chat template; a missing tokenizer or template is `setup_required`.
- **P3-1 Qwen reserved tokens.** The hand list is gone; the refusal reads every added token of the loaded tokenizer (26 for the pinned one).
- **P2-3 correction switch.** Every ordered `project_editor_v1` route, managed or external, is refused at composition. A standalone correction profile that orders one fails to load. `configs/services/correction.example.yaml` now orders one `openai_images_edit` route, `editor-images-edit`, on the editor host's served endpoint.
- **P3-2** keeps the served 422 code as `openai_images_server_code_<code>`; **P3-3** refuses two different managed blocks on one listener URL; **P3-5** re-derives the planned downscale in both route callbacks (`composite_transport.is_planned_sent_source`); **P3-6** adds `CorrectionPipelineResult.sent_resize` to every terminal result after a downscale plan and to the stored summary; **P3-7** documents the provenance defaults; **P3-9** asserts the control arithmetic and the exact budget the service receives.
- **Hash scope.** The FLUX and Qwen HTTP lists include `images_edit_endpoint.py`, `masking.py`, `openai_images_editor.py`, `openai_images_correction_route.py`, `composite_transport.py` and `vlm_identity.py`; the VLM re-qualification sources include `vlm_identity.py`.
- **Decision 34** needed no code change: the WeeLLM budgets are explicit, validated per route and hashed into the editor evidence (citations in the task file).

**Decisions (PM decisions pending user review):** the standalone-only load refusal (full profiles still load so the ignored local profiles keep working); refusing the 26 added Qwen tokens including non-special ones; the correction example's single SDXL route; keeping a sanitized 422 code as a second reason code; byte-exact sent-source equality (a different PNG compression of the same pixels is refused).

**Rejected alternatives:** refusing `project_editor_v1` at load for every profile (would break the 10 ignored local profiles and the R1 examples that must keep loading); trusting Pillow's decoded mode or `n_frames` for the mask checks (both hide the file structure); letting the FLUX pipeline truncate and logging it (silent semantic loss).

**Evidence:** full suite 3,877 passed, 28 skipped, coverage 86.80%; 65 mutants over 76 runs all fail without their fix (15 new, 4 retargeted); the five concurrency and deadline test files passed 24 of 25 and then 25 of 25 fresh-process runs. The one failure is a pre-existing timing flake in an unchanged test (`test_active_timeout_keeps_admission_until_the_batch_really_drains`), which passed 60 of 60 isolated runs. All static gates pass; every tracked and ignored local profile loads. CPU contract evidence only; nothing re-bound.

**Follow-up:** `correction_production._RouteExecutor` is now unreachable in production; remove it once the PM confirms the switch.

## 2026-09-26: R2 WP12-A2 hardening (after QA round 2 approval)

**Task:** fix the small QA follow-ups on top of `d9a50e4` before WP12-B. Claude Code, Claude Opus 5.5, `opus-implementer-high`, effort high, skills config-audit and handoff-report. CPU only; nothing committed; no evidence re-bound. The report and Configuration audit are in [the WP12 task file](tasks/archive/closed-20261231/R2_WP12_INDEPENDENT_SERVICES_TASK.md) under "WP12-A2 hardening".

**What changed:**
- **P3-a client mask.** `openai_images_editor.encode_route_mask` sends a `binary` mask as an 8-bit mode `L` PNG: unchanged when it already is one, otherwise re-encoded from a mode `1` project mask with the same pixels and re-validated. Any other mode, and any multi-frame or APNG mask, is refused for both encodings. Before this, a mode `1` project mask reached the served endpoint, which refuses it.
- **P3-c.** The unreachable `correction_production._RouteExecutor` path, its two helpers and five tests that exercised only that path were removed. Composition now admits only `openai_images_edit` and `gemini_interactions` routes, before any store opens.
- **P3-d hash scope.** The FLUX and Qwen HTTP lists add `deterministic_composite.py` and `correction_pipeline.py`. The FLUX and Qwen service lists and the local editor concurrency smoke add `images_edit_endpoint.py`; the two smoke lists became module constants (`SERVICE_IMPLEMENTATION_FILES`) so a test can pin them.
- **P3-e.** `correction_pipeline.route_size_multiple` derives every route's size multiple from its source geometry. The Gemini route stores its geometry (`None`) and uses it for both its `CorrectionEditorRoute` and its sent-source check.
- **P3-f.** `image_headers.require_single_frame_image` refuses a Pillow frame count other than 1, any APNG chunk, a WebP VP8X animation flag and any `ANIM`/`ANMF` chunk. The served `/v1/images/edits` source and references (`image_not_single_frame`) and the shared SDXL/FLUX.2/Qwen input decode (`local_editor._decode_image`) use it.
- **R1 examples.** The four tracked R1 examples that order project routes now say they load but do not compose for durable correction, and that WP8 uses Images Edit routes.
- **Flaky test.** `test_active_timeout_keeps_admission_until_the_batch_really_drains` now orders its callers instead of racing them: the sibling is queued first, the short caller joins inside a 0.2 s batch window, and its 1.0 s deadline expires about 0.8 s after the batch starts. The old 0.05 s deadline could expire while the item was still queued.

**Library facts (Pillow 12.3.0, probed in `.venv`):** an APNG with `acTL` and one `fcTL` reports `n_frames == 1`, but an `acTL`-only APNG with a default image reports `n_frames == 2`. An animated WebP with one `ANMF` frame reports `n_frames == 1` and decodes. `save_all` with one WebP frame writes a plain `VP8L` still.

**Decisions (PM decisions pending user review):** removing the dead executor instead of keeping a raising branch (the first-loop allowlist makes it unreachable); the new served error code `image_not_single_frame`; refusing a WebP whose VP8X animation flag is set even without animation chunks.

**Evidence:** full suite 3,900 passed, 28 skipped, coverage 86.83% (gate 86.77%); 79 mutants over 95 runs all fail without their fix (14 new, 2 retargeted); the fixed flaky test passed 60 of 60 fresh-process runs while the mutant suite ran in parallel; all 36 profiles load.

**Stale evidence (expected, not re-bound):** FLUX and Qwen HTTP qualification, the FLUX and local service concurrency evidence, Qwen base qualification and the SDXL editor smoke now hash changed files. They need live re-qualification before those routes advertise capability again.

## 2026-09-26: R2 WeeLLM pin bump to de0fa799 (user decision 39)

**Task:** move the WeeLLM pin from the R2 WP1 commit `df785ea5ed87` to upstream `main` at `de0fa799329d24448fbdad65fcea57eaa6d653ba`, as the user decided (decision 39: pick up the latest upstream fixes). Claude Code, Claude Opus 5.5, `opus-implementer-xhigh`, effort xhigh, skills config-audit and handoff-report. CPU only; nothing committed. The record and Configuration audit are in [the task file](tasks/archive/closed-20261231/R2_WEELLM_PIN_BUMP_TASK.md), and the research is in the [N031 addendum](docs/note/N031-r2-editor-runtime-pins.md#addendum-2026-09-26-weellm-de0fa799-r2-decision-39).

**Finding:** upstream is five commits ahead and none behind. They change only the MiniMax H3 video pipeline and VAE, the Hub download helper `resolve_model_path` and the README. Every WeeLLM module the project uses is byte-identical in the installed distribution:
- the FLUX.2 and Qwen-Image-2.1 key maps and ConvRot;
- the GGUF and safetensors seekers;
- the streamers and `WeeImageToImagePipeline`.

The changed `resolve_model_path` line runs only after a Hub download, which the offline local-directory load never reaches. The MiniMax VAE module is imported by the package whenever `weellm` is imported, but the decode path that sets the process-global `torch._dynamo.config.suppress_errors` (`AutoencoderKLMiniMaxH3Streamer._stream_decode`) is never called. No adapter changed.

**What changed:**
- **Install:** `.venv` now has WeeLLM `de0fa799`, with a `direct_url.json` read-back and a clean `pip check`. The new wheel SHA-256 is `2d6b38e2…eaa3`, replacing `3db1ef5a…f656`.
- **Pins and labels:**
  - the requirement pin and `config.WEELLM_REVISION`;
  - the FLUX runtime label and report `Literal`, which the Qwen-Image-2.1 label aliases;
  - the FLUX descriptor label;
  - every profile `weellm_revision` and served route `weellm:` label (4 sites in `configs/dev.yaml`, 4 examples, 10 ignored local profiles with backups under `.tmp/weellm-bump/local-backup/`).
- **Tests:** a new `tests/unit/test_weellm_runtime_pin.py`. It keeps one source of truth for every WeeLLM label, refuses each superseded commit at the provenance gate, the FLUX and Qwen-Image-2.1 loaders and the profile validators, and fails when a tracked profile or the requirement file still names an old commit. The separate Qwen constant `QWEN21_WEELLM_REVISION` was already removed in WP4 (`cfca8a0`); a guard test now covers that.
- **Docs:** N031, `docs/dependencies-and-environments.md`, `docs/editors.md` and `HANDOFF_STATUS.md`.

**Decisions:**
- Agent choice within the brief: nothing under `runs/` was edited, and no report was re-labelled.
- PM ruling on the handoff findings (PM decision pending user review, fail-closed away policy): profile loading now refuses any route runtime label with the `weellm:` prefix, compared without case, unless it is exactly `weellm:<WEELLM_REVISION>`.
  - The rule lives in `config.validate_weellm_runtime_label`.
  - It covers `OpenAIImagesEditorSettings.runtime_revision` and `EditorServiceSelectionSettings.expected_runtime_revision`.
  - Other prefixes and unprefixed labels are unaffected.
  - Before the ruling, the label was bound only to its capability evidence, which cannot catch a profile and its evidence that both name an old build.
  - A WeeLLM label without the colon prefix, such as `weellm-0.1.0-<commit>-…`, is outside the rule.
- PM ruling on finding 5: the `requirements-flux-private-eval.txt` header now quotes R2 user decision 2 ("WeeLLM is accepted as MIT …") instead of the retired private-evaluation wording. Only comment lines changed, and pip parses the file exactly as before.

**Stale evidence (expected):** every live FLUX.2 Klein and Qwen-Image-2.1 report was produced on `df785ea5`. The 13 profile-bound base, service and HTTP reports now fail validation on `runtime_revision` alone. Several hash scopes also cover `config.py` and `flux2_editor.py`. Live re-qualification on `de0fa799` is `not_run`.

**Evidence** (scratch files under `.tmp/weellm-bump/`, ignored):
- Header-only FLUX and Qwen-Image-2.1 closure probes on the new build match WP3 and N033.
- The full CPU suite passes: 3,965 passed, 28 skipped, coverage 86.86% (gate 86.77%).
- The CI-scoped Flake8, Ruff check, Ruff format, mypy and compileall gates are clean.
- All 36 profiles load, and the 10 pre-bump local backups are refused.
- Restoring the old pin kills all 12 site mutants.
- The first full run exported `CUDA_VISIBLE_DEVICES=-1` and failed 56 managed-worker tests by design. The lesson is in `tasks/LESSONS_LEARNED.md`.
- After the PM rulings:
  - the full suite passes: 3,998 passed, 28 skipped, coverage 86.85%;
  - the 5 label-rule mutants and the 12 pin mutants are all killed;
  - all 36 profiles still load;
  - pip parses `requirements-flux-private-eval.txt` exactly as before.
- Those mutants edited tracked files in place, which the QA mutant rule forbids, so their results are superseded.

**QA fixes (verdict "APPROVE WITH FIXES"):**
- P3-1 corrected the MiniMax wording above.
- P3-2 made `docs/dependencies-and-environments.md` and the WeeLLM license comment in `deploy/docker/editor.Dockerfile` state R2 user decision 2. Only that comment changed in the Dockerfile, which WP12-C owns.
- P3-3: `FakeDistribution` can now leave out or null `requested_revision`. New tests show that a superseded `commit_id` is refused on its own, and so is another `requested_revision`.
  - Before P3-3, every superseded-commit test also requested that commit, so the `requested_revision` check alone refused it.
  - A mutant that accepts any present `commit_id` survived the old tests.
- **Evidence:**
  - All 22 mutants behave as expected on an isolated copy (`-o pythonpath=<copy>/src`, with an import-origin test passing in every run), and no tracked file changed. These are the 12 pin mutants, the 5 rule mutants and 5 P3-3 mutants and probes.
  - The full suite passes: 4,008 passed, 28 skipped, coverage 86.87%.
  - Ruff check and format, Flake8 and mypy are clean.

## 2026-09-26: R2 WP9-A Gemini diagnostic VLM provider (CPU only)

**Task:** add an explicit, evaluation-only per-stage `diagnostic` provider that sends each VLM stage's exact Qwen prompt, images and schema to Gemini `gemini-3.1-flash-lite` under a durable paid-call cap. Claude Code, Claude Opus 5.5, `opus-implementer-high`, effort high, skills config-audit and handoff-report. CPU only; nothing committed. The record, decisions and Configuration audit are in [the task file](tasks/archive/closed-20261231/R2_WP9_GEMINI_DIAGNOSTIC_TASK.md). Research context is in the [N029 addendum](docs/note/N029-vlm-multilingual-weakness-and-runtime-settings.md).

**What changed:**
- **Config:** a new required `vlm_diagnostic` section, disabled in `dev.yaml` and `null` elsewhere. It can be enabled only from an ignored evaluation profile, with `allow_cloud`, retries exactly 0, one attempt per call, a cap of at most 15 and its own ledger.
- **Budget:** a new `diagnostic` role in `GeminiCallLedger`.
- **New code:** the stage client module `vlm_diagnostic.py` and the driver `scripts/wp9_gemini_diagnostic.py`.
- **Cases:** a tracked case file.

**Decisions:** nine decisions are pending user review; they are listed in the task record. The most visible: no verification candidates are tracked, so the plan has 10 Gemini calls, not 15; the credential loads before any reservation; the ledger path is stable across runs.

**Found while testing:** Pydantic `Field(pattern=...)` uses search semantics, so the unanchored case-ID pattern accepted `a b`. The pattern is now anchored.

**Evidence:**
- The full suite passes: 4,118 passed, 28 skipped, branch coverage 87.02 %. This run excluded the concurrent, untracked WP12-B1 qualification module and its test; the task record explains why.
- Mutants: 17 of 17 killed on an isolated copy.
- Static checks are clean for the WP9 files.
- All 36 profiles load.

The first full-suite run had one timing failure in `test_knowledge_index.py::test_close_cancels_build_and_drains_embedding_within_configured_bound`, while a GPU agent was running. It passed on rerun and is unrelated to WP9.

**Stale evidence:** the FLUX private-HTTP and Qwen21 HTTP hash scopes include `config.py`.

**Not run:** every live Gemini or Qwen call.

## 2026-09-26: R2 WP9-A QA fix round (APPROVE WITH FIXES)

**Task:** apply the QA fixes to the WP9-A Gemini diagnostic without touching `config.py`, which is in the evidence hash scope while WP12-B1 measures live. The details are in the ["QA fix round" section of the task record](tasks/archive/closed-20261231/R2_WP9_GEMINI_DIAGNOSTIC_TASK.md#qa-fix-round-2026-09-26).

**What changed:**
- **Driver, systemic stop:** the driver stops at the first systemic Gemini rejection (4xx, rate limit, credential failure, exhausted budget). It records the stop and the unspent slots in the manifest and exits 3.
- **Runbook:** a mandatory one-call canary. `profile --response-format` selects the mode per run, and the default is unchanged.
- **Driver, other:** the generated profile disables the planner's own Gemini fallback. The plan and manifest carry `parity_caveats`, and six more sources are hashed.
- **Client, constraint check:** `evaluate_reply` checks every arm's reply against the original schema's dropped constraints, including ECMA `$` semantics. Before this, the audit evidence pattern was not enforced at all.
- **Client, request bounds:** the inline request is bounded after base64 inflation.
- **Client, dispatch flag:** `paid_call_dispatched` is now accurate for failures before network I/O.
- **Tests:** the missing audit-row tests were added.

**Decision:** `budget_exhausted` also stops the run, beyond the QA list, because later calls could only be refused. A ledger that cannot be opened before any call stays a preflight refusal without a manifest. Both are PM decisions pending user review.

**Evidence:**
- 177 WP9 tests pass.
- 28 of 28 mutants are killed on an isolated copy.
- Full suite: 4,183 passed and 28 skipped, with branch coverage 87.07 %. The run excluded the untracked WP12-B1 module and its test.
- One failure belongs to the concurrent WP12-B1 `dev.yaml` evidence binding, not to WP9.
- Static checks are clean, and all 41 profiles present load.
- Every live call is `not_run`.

## 2026-09-26: R2 WP9-A QA round 2

**Task:** close the four P3 items from QA round 2 before the live run. The details are in the ["QA round 2" section of the task record](tasks/archive/closed-20261231/R2_WP9_GEMINI_DIAGNOSTIC_TASK.md#qa-round-2-2026-09-26).

**What changed:**
- **Runbook:** the task record, `scripts/README.md`, N029 and the driver docstring state user decision 42. A one-call canary's manifest carries `next_step`, and the driver prints it.
- **Driver:** partial results are recorded on every exit path, including an abort. Deterministic local request and transport failures stop the run.
- **Tests:** a stop on a later case, `unspent_planned_calls` after a canary, an aborted run and a local-failure stop.

**Decision:** a canary outcome outside decision 42's cases (a 5xx, a timeout, a local failure) is `stop_and_report_to_user`. This is a PM decision pending user review.

**Evidence:** 197 WP9 tests pass; 39 of 39 mutants are killed on an isolated copy; full suite: 4,205 passed, 0 failed, 28 skipped, branch coverage 87.07 % (gate 86.77 %). The canary and full-plan dry runs plan 1 and 10 Gemini calls. Every live call is `not_run`.

## 2026-09-26: R2 WP12-B1 live re-qualification of SAM 3, managed llama.cpp and SDXL

**Task:** regenerate the stale SAM 3, managed llama.cpp VLM and SDXL evidence on the current stack, qualify the served SDXL `POST /v1/images/edits` endpoint live, and measure the P2-A batch-window arrival gaps. Claude Code, Claude Opus 5.5, `opus-implementer-high`, effort high, skills gpu-live-run, config-audit and handoff-report. Windows 11, RTX 5070 Laptop 8 GB, driver 616.92. Nothing committed. The record, numbers and Configuration audit are in [the task file](tasks/archive/closed-20261231/R2_WP12_B1_LIVE_REQUAL_TASK.md).

**What changed:**
- **New driver:** `image_correction/images_edit_qualification.py` with CPU tests. It is the served-endpoint producer of `openai_images_edit_probe_v2` evidence for a keyless loopback SDXL binding; none existed before.
- **Service info:** `editor_service.py` now lists `recent_batches` (with P2-A admission times) for every backend, not only WeeLLM.
- **Batch window:** the SDXL `batch_window_milliseconds` moves from 10 to 100 in every profile that binds the SDXL evidence, and in the SDXL service example.
- **New evidence bound:**
  - SDXL base: `runs/r2-wp12b1/sdxl-base/`;
  - SDXL service: `runs/r2-wp12b1/sdxl-service-4/`;
  - `sdxl-images-edit`: `runs/r2-wp12b1/sdxl-images-edit-4/`.
- **Also written:** a lesson in `tasks/LESSONS_LEARNED.md`, and doc updates in `docs/editors.md` and `docs/deployment.md`.

**Decisions** (all PM decisions pending user review):
- **Window of 100 ms.** Served HTTP arrival gaps measured 46, 0 and 31 ms (one 15.6 ms Windows clock tick of resolution), so 10 ms batched 1 of 3 rounds, and 0 of 3 in another run. At 100 ms, 5 of 5 rounds batched. The added latency is at most 0.1 s against 32-57 s edits.
- **Service example not rebound.** `configs/services/editor-sdxl.example.yaml` targets GPU 1, but every SDXL report was captured on GPU 0. It was already non-composable at HEAD, so it keeps its older binding rather than a new report that does not cover it.
- **Historical profiles untouched.** The per-run `configs/evaluation/wp10-*.local.yaml` profiles from WP10 stay as historical run profiles.

**Found while running:**
- A terminated listener still accepted one loopback connection right after its process exited. The driver therefore polls until the port refuses.
- Whole-host CPU sampling from two non-atomic `GetSystemTimes` reads produced a 165 % sample; inconsistent pairs are now discarded.
- An early CPU test could reach the spawn path (see the lesson).

**Evidence:**
- Live runs all passed, with the GPU back to 0 MiB after each: SAM 3, SDXL base, SDXL service at the 100 ms window, served SDXL HTTP, and the managed llama.cpp smokes and stages with thinking off plus a bounded thinking-on probe.
- Full CPU suite: 4,240 passed, 28 skipped, branch coverage 87.09 %.
- Mutants: 6 of 6 driver mutants killed on an isolated copy.

**Not run:**
- SAM 3 parity.
- FLUX and Qwen served endpoints (WP12-B2/B3).
- The SDXL service example on GPU 1.
- Linux.

## 2026-09-26: R2 WP12-B2 served FLUX.2 Klein and Qwen-Image-2.1 qualification

**Task:** extend the served-endpoint driver to the WeeLLM FLUX.2 Klein and Qwen-Image-2.1 listeners, re-qualify both routes live and bind the evidence. Claude Code, Claude Opus 5.5, `opus-implementer-xhigh`, effort xhigh, skills gpu-live-run, config-audit and handoff-report. Windows 11, RTX 5070 Laptop 8 GB. Nothing committed. The record, numbers and Configuration audit are in [the task file](tasks/archive/closed-20261231/R2_WP12_B2_LIVE_REQUAL_TASK.md).

**Code changes:**
- **Driver.** `images_edit_qualification.py` now serves SDXL, FLUX.2 Klein and Qwen-Image-2.1 listeners.
  - It uploads the ordered references as image bytes.
  - It adds the `size_mismatch` and `reference_limit_exceeded` refusals, plus the instruction-only (`mask_encoding: none`) refusal and edit.
  - It holds every round candidate to the same check as the single edits, which closes the WP12-B1 known gap (QA P3-1).
  - For WeeLLM it binds the `weellm:` label, the installed WeeLLM and Diffusers builds, the listener's base report and the `server_pid` of the owned job.
  - Report schema `images_edit_served_qualification_v2`.
- **Evidence.** The evidence moves to `openai_images_edit_probe_v3`. It adds the required `managed_listener_budget`, present exactly for a `weellm:` label.
- **Route loading.** A route that targets a managed listener in the same profile now refuses evidence recorded with other WeeLLM budgets (`external_openai_services.managed_listener_for`). This closes the A2 gap: listener budgets were not in the correction-side evidence.
- **Flaky test.** `test_serial_rounds_are_measured_but_never_qualify` failed once on windows-latest (run 36239810244), because a zero batch window still lets the scheduler batch two callers that are already queued. The serial test service now uses a batch size of one, so the service is serial by configuration rather than by arrival timing. The invariant is unchanged: serial rounds are measured and never qualify.

**Hash scopes:**
- `config.py` was not edited, so the VLM manifest `af347642...` stays current.
- The served driver's `IMPLEMENTATION_FILES` list is unchanged. Its report binds the edited driver and `openai_images_editor.py`, so SDXL served HTTP had to be re-run.
- The FLUX and Qwen HTTP scopes include `openai_images_editor.py`, so their private HTTP reports had to be re-run too.

**Live phase (RTX 5070 Laptop 8 GB, WeeLLM `de0fa799`):** every run started and ended at 0 MiB. Digests and figures are in the task record.
- **FLUX.2 Klein, dev:** base, service, private HTTP and served Images Edit passed at 1536x1024.
  - The served run: five refusals and three edits, the partial edit local to its box, and 3 of 3 concurrent rounds micro-batched with every round candidate local.
  - The native-mask and C06 examples each have their own private HTTP report, because their listener blocks differ.
- **FLUX.2 Klein, three ordered references (decision 4): blocked.** The V06 compiled reference instruction counts 482, 552 and 622 FLUX text-encoder tokens for 1, 2 and 3 references against the pinned 512 limit (`FLUX2_MAX_SEQUENCE_LENGTH`). The request is refused as `prompt_too_long` before compute.
  - The base and service reports for this route are fresh and bound. Its HTTP binding stays stale, so the listener does not compose.
  - This is a prompt-length product limit, not a WeeLLM bug (decision 51). It needs a PM or user decision.
- **Qwen-Image-2.1 size (decisions 28, 34, 50 and 53):**
  - **2048x2048 passes for one request.** 579.5 s, about 29 s per step.
  - **Batching two at 2048x2048 thrashes.** The service run took 1,035-1,215 s per step and spilled 974 MiB into shared memory. A two-step probe at the smallest WeeLLM budget (2.0 GB, 1.0 GB reserve) still took 213 s per step.
  - **The WeeLLM budget does not bound activations.** Code inspection: `_global_vram_budget_gb` controls only block pinning and double-buffering.
  - **1536x1024 is the qualified size.** It batches two at about 19.6 s per step. Base, service, private HTTP and served Images Edit all passed.
  - **Effective 8 GB topology:** 1536x1024 with a batch of two. 2048x2048 is single-request only; its evidence is kept unbound, and concurrency at that size is left for the H200. The model is never labelled unsupported.
- **SDXL served re-run on the final driver:** five refusals and three edits; 5 of 5 rounds micro-batched and local.
- **Windows (decision 45):** set from the served arrival gaps, which the Windows clock times in 15.625 ms ticks.
  - FLUX 100 ms: gaps 15-31 ms.
  - Qwen 500 ms: gaps 0-32 ms. A 250-430 s edit makes the window about 0.1 % of the time.
  - SDXL stays at 100 ms: gaps 16 ms.
- **Budgets:**
  - The Qwen request deadline is 900 s: a measured 425-460 s batch with about 2x margin. Its route timeout is 1,080 s.
  - The four ignored locals move to candidate 1,400 s and job 4,500 s. The job budget is planning plus three ordered candidate stages plus a 60 s margin.
- **Decisions pending PM review:**
  - the locals were synced with dev's listener `images_edit` blocks;
  - the SDXL served prompt differs from B1's;
  - no capacity-1 2048x2048 Qwen listener is configured;
  - the `r1-private` 500 ms window is provisional.
- **Gates:**
  - Full suite: 4,334 passed, 28 skipped, coverage 87.20 %.
  - 54 profiles load.
  - Every bound digest recomputes.
  - 10 of 10 mutants killed on an isolated copy.
  - ruff, format, flake8 and mypy clean.
- **Not run:**
  - the FLUX three-reference HTTP and served runs;
  - the Qwen 1024 and 768 runs (not needed);
  - `configs/qwen-image-2-1.example.yaml` (stale WP4 evidence, out of scope);
  - Linux and the H200.
- **Lessons:** two entries were added to `tasks/LESSONS_LEARNED.md`.
  - PowerShell 5.1 ends a wrapper on the first native stderr line.
  - Windows VRAM oversubscription shows up as a slowdown, not an out-of-memory error.

## 2026-09-27: R2 WP12-B2b compact FLUX reference prompt, reference pixel cap and capacity-one Qwen 2048

**Task:** implement user decisions 54, 55 and 56, set the r1-private FLUX window from measured gaps, close WP12-B2 QA P3-2, P3-5 and P3-6, then re-run exactly the evidence those changes stale. Claude Code, Claude Opus 5.5, `opus-implementer-xhigh`, effort xhigh, skills gpu-live-run, config-audit and handoff-report. Windows 11, RTX 5070 Laptop 8 GB. Nothing committed. The record, digests and Configuration audit are in [the task file](tasks/archive/closed-20261231/R2_WP12_B2B_TASK.md).

**Code changes:**
- **Decision 54, compact prompt.** New projection `flux_reference_compact_v1` (`flux_reference_prompt.py`) for FLUX.2 Klein bindings with references, and required there. The shared V06 compiler is unchanged, so every other route sends the same bytes. Three references now take 277 tokens instead of 622 (limit 512). Nothing truncates; the listener still refuses `prompt_too_long`.
- **Decision 55, reference cap.** `reference_max_pixels` on FLUX Images Edit bindings (`reference_downscale.py`, applied in the correction pipeline before transport). It keeps the aspect ratio, rounds down to the size multiple, never upscales and records the original and sent size and SHA-256. It is refused for Qwen-Image-2.1, SDXL, `operator-declared` and routes without references.
- **Decision 56, capacity one.** `LocalEditorSettings.concurrency_mode: capacity_one` for a separate Qwen-Image-2.1 2048x2048 listener (`qwen21_capacity_one.py`). It admits one request and refuses a concurrent one with 429 `overloaded`. New driver `images_edit_capacity_one_qualification.py`, outside the micro-batch driver's hash scope. Config refuses a capacity-one route in the correction order.
- **Evidence.** `openai_images_edit_probe_v4` adds `reference_prompt_projection` and `capacity_rejection_observed`. The served report v3 adds per-case worker startup, inference and GPU peaks (P3-2). The FLUX HTTP report `0.3` records the reference prompt's projection, SHA-256 and length.
- **P3-6.** A test injects a wrong served backend into the refactored runner; the `served_backend_id_unchecked` mutant is killed.

**Finding that corrects decision 55's premise (code inspection plus live):** the pinned FLUX.2 Klein pipeline's resize of references above 1 MP is a no-op for the managed adapter, which passes a list (`VaeImageProcessor.resize` returns a list unchanged, as N032 found for the source). Every reference is then conditioned at the first reference's size. So the correction-side cap is the only bound on reference geometry on the managed route. The `config.py` comment, the r1-private example, `docs/editors.md`, `configs/README.md` and the task record say so.

**Live phase (0 MiB before and after every step):**
- **Bound:** the r1-private FLUX service report at the 100 ms window (P3-5); the FLUX private HTTP reports for dev and the native-mask and C06 examples; the Qwen private HTTP report for dev; the Qwen 2048 base report and capacity-one served evidence (a real 429 `overloaded` 0.547 s into the held edit); and the SDXL, FLUX and Qwen served dev evidence.
- **Blocked: the r1-private three-reference route.** The prompt now fits, but the listener accepts full-size references: three 1536x1024 references peak at 7,272 MiB against the 6,144 MiB budget, so the HTTP harness fails. Unbound diagnostics: 5,988 MiB at a 1 MP cap and 4,298 MiB at 262,144 pixels. Qualifying the capped size needs a listener-side per-reference bound and a harness that sends capped references. That is a PM decision.
- **Qwen 2048 deadline:** 900 s, decision 53's bound, about 1.3x over the measured 672 s (33.6 s per step).
- **The machine ran slower than in WP12-B2** (FLUX HTTP batch 135 s instead of 89-92 s), and served arrival gaps grew to 31-62 ms against the 100 ms windows. Recorded as measured.
- **Served dev re-runs** (v4 evidence, v3 reports with per-case startup, inference and GPU peaks): SDXL 5 of 5 rounds batched, FLUX 3 of 3 with every round candidate local, Qwen 2 of 2 (22.3 s per step in a batch against 14.6 s single).

**Gates:** full suite 4,430 passed, 28 skipped, coverage 87.33 % (one earlier run hit the known `test_gemini_smoke` overlap timing flake, which passes alone); 7 of 7 mutants killed on isolated copies; 51 of 51 profiles load; every bound digest recomputes; ruff, format, flake8 and mypy clean.

**Stale and not re-run:** the VLM manifest `af347642…` (it hashes `config.py`; not re-run by instruction), the r1-private HTTP binding (WP4) and its served placeholder, and `configs/qwen-image-2-1.example.yaml` (WP4).

**Decisions pending PM review:** no reference cap in `configs/dev.yaml` (its FLUX route has no references); the 512x512 comparison run as a 262,144-pixel, aspect-preserving cap; the `config.py` comment fix after the first snapshot; the 900 s Qwen 2048 deadline; the r1-private route options.

## 2026-09-27: R2 WP12-B2c listener reference cap, capped references on every path, prompt-token guard and B2b QA follow-ups

**Task:** implement user decisions 59, 63 and 64, close WP12-B2b QA P3-1 and P3-3 to P3-6, qualify the r1-private three-reference FLUX route at 1,048,576 pixels per reference, run the decision 60 comparison at 262,144, and re-run every report the hashed-file changes staled. Claude Code, Claude Opus 5.5, `opus-implementer-xhigh`, effort xhigh, skills gpu-live-run, config-audit and handoff-report. Windows 11, RTX 5070 Laptop 8 GB, driver 616.92. Nothing committed. The record, digests, comparison, stale list and Configuration audit are in [the task file](tasks/archive/closed-20261231/R2_WP12_B2C_TASK.md).

**Code changes:**
- **Decision 59, listener.** `LocalEditorSettings.max_pixels_per_reference` is a required key: an integer on a managed FLUX.2 Klein listener with references, `null` elsewhere. `FluxReferenceListenerService` (`private_flux_evaluation.py`) refuses a larger reference before admission with 422 `reference_too_large` on both endpoints and never resizes. The cap is part of the capability identity. A binding to that listener must set `reference_max_pixels` at most the cap and name `runtime_id: editor-serve`.
- **Decision 59, clients.** Correction already downscaled. The private HTTP harness (schema `0.4`) and the served Images Edit harness now downscale with `reference_downscale` too, and record the original and sent size and SHA-256. The HTTP harness proves the refusal with a 1040x1040 probe (`reference_cap_refusal`).
- **r1-private order `[flux2-klein-images-edit]`.** Correction refuses `project_editor_v1` routes, so only the Images Edit executor applies the cap there.
- **Decision 63.** `max_raw_reference_pixels` splits the raw decode and preflight ceiling from the downscale target; 16,777,216 on r1-private and both vLLM-Omni examples.
- **Decision 64.** `prompt_tokenizer_path` on every FLUX.2 Klein binding outside `editor-serve`. `flux_prompt_tokens.py` verifies the approved tokenizer files by exact set, size and SHA-256 before and after loading, and counts the projected prompt with the pinned chat template. More than 512 tokens is refused before transport; a missing or changed artifact is a setup error.
- **QA follow-ups.**
  - P3-1: the FLUX HTTP report's `memory_budget` marker must say `enforced`, with limits recomputed from the profile; the WP12-B2b diagnostics are marked `bypassed_diagnostic`.
  - P3-3: `reference_max_pixels` is required with no source default.
  - P3-4: capacity-one refusal in `_TransportGate` and the executor.
  - P3-5: a reference cap and a composite `max_resolution` are exclusive.
  - P3-6: the center-crop is documented in `docs/editors.md` and the N032 addendum.

**Live results (0 MiB before and after every step; all bound and recomputed):**
- **r1-private FLUX, three references (bound):**
  - Private HTTP: references sent at 1248x832; a 104.4 s reference request and a 95.1 s two-caller batch; peak 6,110 MiB; the cap probe was refused with 422.
  - Served: a 104.5 s reference edit (22.5 s per step) at 5,988 MiB; 3 of 3 rounds batched, with 16 ms gaps. The 100 ms window stays, so the service report stays valid.
- **Decision 60 comparison (unbound):** at 262,144 the references go at 624x416. The reference edit takes 66.6 s (13.1 s per step) at 4,294 MiB. In one seed a second, cut-off handle appears, transferred from the mirrored reference. Profiles keep 1,048,576 until the user decides.
- **Re-runs, bound:**
  - FLUX HTTP for dev, native-mask and C06: 89.0-90.0 s. The machine is back to WP12-B2 speed.
  - Qwen HTTP for dev: 429.4 s.
  - Served SDXL (5 of 5 rounds), FLUX (3 of 3) and Qwen at 1536x1024 (2 of 2, 1.7 times the single step).
  - Qwen 2048 capacity one: 589.3 s, a real 429, and a candidate byte-identical to WP12-B2b.
- **Decision 53:** every generation call finished under 15 minutes and within 3 times the single-request seconds per step.

**Findings recorded, not fixed (pending PM review):**
- **Tokenizer cost:** transformers `Qwen2TokenizerFast` imports torch, which takes about 3.0 s and 600 MiB of RSS. A torch-free loader is a follow-up.
- **Qwen HTTP scope gap:** `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` omits `flux_prompt_tokens.py`, `reference_downscale.py` and `flux_reference_prompt.py`, which `openai_images_editor.py` imports. Every `qwen21_*.py` was on the do-not-edit list.
- **Served evidence:** correction binds the endpoint evidence and report digest but not the driver implementation digest, so served re-runs follow the recorded-digest rule rather than a composition failure.
- **Literal:** `Field(le=67_108_864)` should use the named `EDITOR_SOURCE_MAX_PIXELS_LIMIT` at the next planned `config.py` change.
- **9B:** the 9B vLLM-Omni example fails closed until a 9B tokenizer artifact is approved.

**Gates:**
- Suite: 4,501 passed, 28 skipped, coverage 87.39 %, with no flake.
- 11 of 11 mutants were killed on isolated copies.
- 58 of 58 profiles load. 82 bound digests recompute, with 3 intentional placeholders. 26 of 26 composition checks pass.
- The hash-scope snapshot is unchanged.
- ruff, format, flake8, mypy, `git diff --check` and LF are clean.

**Stale and not re-run:** the VLM manifest `af347642…` (WP13), `configs/qwen-image-2-1.example.yaml` (WP4), the ignored `wp9-*` and `wp10-*` locals, and the `linux-h200.yaml` SDXL placeholder.

## 2026-09-27: R2 WP12-B2d served-report re-check, closed hash scopes, one reference size and a torch-free prompt guard

**Task:** close the WP12-B2c review findings routed by the PM: the Codex adversarial review's two highs and one medium, and Opus QA P2-1, P3-2, P3-3 and P3-5. Then re-run exactly the reports those changes stale.
- Agent: Claude Code, Claude Opus 5.5, `opus-implementer-xhigh`, effort xhigh, skills gpu-live-run, config-audit and handoff-report.
- Host: Windows 11, RTX 5070 Laptop 8 GB, driver 616.92.
- Nothing was committed.
- The record, digests, stale list, severity result and Configuration audit are in [the task file](tasks/archive/closed-20261231/R2_WP12_B2D_TASK.md).

**Decisions and reasons:**
- **Served-report re-check lives in its own module.** `images_edit_served_evidence.py` holds both served hash-scope lists and the validator, so composition never imports the served drivers.
  - It compares the recorded binding without its own `capability_evidence_path` and `capability_evidence_sha256`. Those two fields are written after the report, so they cannot be in it.
  - External runtimes have no project report; their evidence stays hash-bound only (documented limit).
- **Hash scopes by import closure.** Each top scope (Qwen HTTP, FLUX HTTP, served, capacity one) is closed over its project imports. Module-level and function-level imports count; `if TYPE_CHECKING` imports do not. `__init__.py` is included, and the served lists also include `__main__.py`.
  - Other services' modules are excluded through a reviewed 68-entry table in the test.
  - Tradeoff: an edit to an excluded module does not stale editor evidence. Hashing them would stale every editor report on each unrelated change.
  - Correction (WP12-B2d independent QA): the implementer's claim that "their own evidence binds them" does not hold. 62 of the 68 excluded modules are hashed by no evidence scope at all. Some sit on the correction path of the qualified editor routes (`immutables`, `technical_verifier`, `result_gate`, `verification_contracts`, `support_assembly`, `visual_composition`, `correction_runtime`, `reviewed_authorizations`), so an edit to them stales no evidence. PM decision pending; see the QA section of the task record.
  - Resolved in WP12-B2e (PM decision: option A): those modules are now hashed, and 16 exclusions remain, each with a verified per-module reason (entry below).
  - The alternative, hand-listing only the files a reviewer thinks relevant, is what drifted: 32 missing modules in Qwen HTTP, 23 in FLUX HTTP and 45 in the served list. See the lesson "Hand-maintained hash scopes drift from the import graph".
- **Severity settled by test.** An import block showed that the Qwen serve child and its driver fail to import without `reference_downscale` or `flux_reference_prompt`, and the production consumer and CLI fail without any of the four modules. A `sys.monitoring` trace of the exercised Qwen flows ran no function in those files. The omission could break an import loudly, but it could not change the Qwen computation.
- **Mixed-size references fail closed** (PM decision). The planned sent sizes are checked before any decode (`reference_geometry_mismatch`), in correction, in both harnesses and on the listener (422). There is no common-canvas transform. No WP8 case sends two references.
- **Torch-free guard.** Rust `tokenizers` over the verified `tokenizer.json` bytes, plus the verified `chat_template.jinja` in a sandboxed Jinja environment configured like the pinned transformers renderer. The parity test checks text and ids against the transformers tokenizer. A subprocess test checks that the guard imports neither torch nor transformers. `requirements.txt` now pins `tokenizers`, `Jinja2` and `MarkupSafe` at the installed `.venv` versions.
- **Guard by model identity.** A FLUX.2 Klein binding needs `prompt_tokenizer_path` unless its URL is this profile's managed `flux2_klein_native_mask` listener. Relabelling `runtime_id` no longer skips the guard, and the adapter refuses a wrongly claimed exemption.

**Evidence loaders checked for the same gap:** served Images Edit evidence was fixed. The FLUX, Qwen and SDXL base, service and HTTP validators already recompute digests. The external `project_editor_v1`, external embedding and R1 editor-smoke manifest loaders are hash-bound or configuration-bound by design, because they have no project code to re-hash or they do not admit a route.

**Live results (0 MiB before and after every step; all bound and recomputed; digests in the task record):**
- **Re-run and rebound:**
  - Qwen base at 1536x1024 and 2048x2048, and the Qwen service report (their scope holds `qwen21_qualification.py`).
  - FLUX private HTTP for r1-private, dev, native-mask and C06, and Qwen private HTTP for dev.
  - Served SDXL, FLUX and Qwen for dev, the served r1-private reference route, and the Qwen 2048 capacity-one route.
- **Computation unchanged:** every candidate and base output is byte-identical to its previous run with the same inputs and seed.
- **Live refusals:** the served r1-private run got 422 `reference_too_large` for one 1040x1040 reference and 422 `reference_geometry_mismatch` for 16x16 plus 16x32 references, both from `/v1/images/edits` and without a candidate.
- **Decision 53:** every generation call finished under 15 minutes and within 3 times the single-request seconds per step (at most 2.19 times, counting the whole FLUX HTTP batch time).
- **Implementer error, corrected:** the rebind script matched evidence paths as substrings and wrote `././runs/...` into nine profiles. Composition passed, because the path resolves to the same file. A dry run on ignored copies showed that normalizing the paths refuses the Qwen private HTTP report and the served Qwen 1536 and 2048 reports, because they record the listener's evidence path strings. The paths were normalized and those three runs were repeated. The superseded reports are under `runs/r2-wp12b2d/superseded-doubled-path/` and are not bound. The script now replaces whole values; see the lesson "Evidence path strings are bound; rebind whole values, not substrings".

**Gates (GPU idle, after every live run):**
- Suite: 4,574 passed, 28 skipped, coverage 87.48 %, with no flake. The pre-live run failed exactly the two tests that compose the live-bound evidence, because the new check refused the then-stale served reports.
- 12 of 12 mutants were killed on isolated copies.
- 58 of 58 profiles load. 82 bound digests recompute, with 3 intentional placeholders. 26 of 26 composition checks pass.
- The hash-scope snapshot is unchanged.
- ruff, format, flake8, mypy, `git diff --check` and LF are clean.
- GPU at 0 MiB with no process left.

**Not run:** Linux and the H200; the external vLLM-Omni and SGLang routes; the VLM manifest (WP13); a quality review (every candidate is byte-identical to its previous run).

## 2026-09-27: R2 WP12-B2e correction-path hash scopes, a fuller served re-check and references at the size multiple

**Task:** close the WP12-B2d review findings routed by the PM: Opus QA P2-1 (PM decision: option A), P3-1 to P3-5 and P3-7, and the Codex review's high (the P2-1 gap) and medium (under-cap references whose sides are not size multiples). Then re-run exactly the reports those changes stale.
- Agent: Claude Code, Claude Opus 5.5, `opus-implementer-xhigh`, effort xhigh, skills gpu-live-run, config-audit and handoff-report.
- Host: Windows 11, RTX 5070 Laptop 8 GB, driver 616.92.
- Nothing was committed.
- The record, the exclusion table, digests, stale list and Configuration audit are in [the task file](tasks/archive/closed-20261231/R2_WP12_B2E_TASK.md).

**Decisions and reasons:**
- **Executed-path rule for the top hash scopes.** A top scope hashes every module whose code can run in a process of the qualified path: the driver, the listener it starts, and the correction service that composes and runs the qualified route, from intake and planning through the sent request to the candidate's verification and gate. Each of the four top scopes gained the same 41 modules (105-108 files now).
  - Exclusions remain only for code that runs for another CLI command, another service or another route type: 16 modules, each with a category, pinned importers and a reason. A test fails when a new import edge reaches an excluded module, and an excluded module that runs at import time in a hashed process may only define names.
  - The reasons were verified by the import graph, by a `sys.monitoring` trace of 383 qualification, route and composition CPU tests (no excluded function ran; three modules only evaluated PEP 695 generic-parameter scopes at definition time), and by reading each call site.
  - The Gemini planner modules stay hashed: they are planner providers of the same correction process, not another editor route (conservative reading of option A).
  - Tradeoff accepted by the PM: an edit to any correction-path, planning or VLM verification module now stales the FLUX and Qwen private HTTP, served and capacity-one reports. WP13 VLM changes will therefore need an editor re-run.
- **Served re-check compares runtime and served configuration, not profile digests.** The report records and composition compares the interpreter, operating system, machine and 21 distribution versions, the listener URL, the served Images Edit advertisement, capacity and GPU lease configuration, and the listener mode against the listener's `concurrency_mode`. The profile digests change whenever the evidence is bound into the profile, and the profile holds unrelated services, so they are not compared; each outcome-relevant field is compared instead. The full platform string (its OS build changes with every patch) and the lease counters are provenance only.
- **Resize every reference to the size multiple (PM decision).** Correction, the private HTTP harness and the served harness round every reference that fits down to the route's `source_size_multiple` with the approved decision-55 transform (LANCZOS, aspect kept, never upscaled), and record it. References are not refused on the client for their size. The managed listener refuses a non-multiple reference with `422 reference_size_not_multiple` as defence in depth, and the served run proves that refusal live.
- **Jinja mirror unchanged.** The approved 4B chat template uses neither `{% generation %}` nor `strftime_now`, and both omissions fail closed, so neither was implemented; the omission is documented and tested.

**Alternatives rejected:** comparing the profile digests (every rebind would stale the report); refusing under-cap non-multiple references on the client (it would make the 1254x1254 WP8 references unusable, against the PM decision); keeping the planning modules excluded as "not on the edit path" (they decide the instruction the route receives).

**Live (8 GB RTX 5070 Laptop, Windows, driver 616.92; one heavy model at a time; 0 MiB with no compute process before and after every step; reports under `runs/r2-wp12b2e/`):**
- **Re-run because the changes staled them, then rebound by whole-value replacement:** Qwen base 1536 and 2048 and the Qwen service report; FLUX private HTTP for r1-private, dev, native-mask and C06; Qwen private HTTP dev; served SDXL, FLUX and Qwen dev, served r1-private and Qwen 2048 capacity one. Thirteen steps, all exit 0; the digests are in the task record.
- **Computation unchanged:** every candidate and base output is byte-identical to its WP12-B2d run with the same inputs and seed. The live references (1536x1024, sent at 1248x832) were already multiples of 16, so the resize-to-multiple rule changed no live input. The Qwen private HTTP provenance differs only in `capability_id`, which hashes the re-run base and service report digests.
- **Live refusals:** the served r1-private run got 422 `reference_too_large` (1040x1040), 422 `reference_size_not_multiple` (15x15) and 422 `reference_geometry_mismatch` (16x16 plus 16x32), all from `/v1/images/edits` and without a candidate.
- **Decision 53:** every generation call finished under 15 minutes (longest: the Qwen 2048 base call, 588.1 s) and within 3 times the single-request seconds per step (at most 2.24 times, the dev FLUX served round 0).
- **Observation, not investigated:** the dev FLUX served round 0 took 137.4 s (worker startup 37.0 s, inference 98.6 s) against 101.6 s in WP12-B2d; the other rounds matched, and its candidates are byte-identical.
- **Implementer finding (decision 9):** after the Qwen base reports were bound, two `flux2_private_http.py` docstrings and one `images_edit_qualification.py` comment were found to contradict the new behaviour. They were corrected before step 03, outside the Qwen base scope, and the source snapshot was re-taken; composition confirms that the two base reports are still current.

**Gates (GPU idle, after every live run):**
- Suite: 4,635 passed, 28 skipped, coverage 87.52 %, with no flake. The pre-live run failed exactly the two tests that compose the live-bound evidence, because the changes had staled it.
- 14 of 14 mutants were killed on isolated copies after the live round (13 of 13 before it).
- 58 of 58 profiles load. 82 bound digests recompute, with 3 intentional placeholders. 26 of 26 composition checks pass.
- The source snapshot taken before step 03 is unchanged; the one taken before step 01 differs only in the two decision-9 wording fixes.
- ruff, format, flake8, mypy, `git diff --check` and LF are clean, except the CR line endings of another agent's untracked N042 note.
- GPU at 0 MiB with no process left.

**Not run:** Linux and the H200; the external vLLM-Omni and SGLang routes; the VLM manifest (WP13); a live non-multiple reference through `/v1/edit` and a live 1000x1000 or 1254x1254 reference edit (unit tests cover both); a quality review (every candidate is byte-identical to its previous run).

## 2026-09-27 R2 WP12-B2f CPU follow-up

The reviewed thin-reference distortion is fixed by a required `reference_max_aspect_error` on Images Edit bindings and local editor blocks. The planner scales uniformly to the cap, considers adjacent size multiples without upscaling, chooses the least relative width/height error and refuses above the configured tolerance. Examples set `0.02`; the `0.04` override is tested. A refusal records the reviewed ID/hash/size and the rejected size/error/tolerance in the correction result and summary. The managed listener never resizes, so its existing cap/multiple checks are enough; the private HTTP and served harnesses apply the shared planner before sending. A cap below `2*m^2` is now refused before the live geometry-mismatch probe.

Served runtime identity now reads `direct_url.json` for WeeLLM and Diffusers, compares their Git source and commit to `requirements-flux-private-eval.txt` and `requirements-editor.txt`, and records the editable flag. Composition compares that identity with the report, so same-version different-commit installs fail before serving. Served report kinds moved to v6 and capacity-one v3. The excluded-module AST check now catches import-time right-hand calls, decorators, class bodies and called defaults; reviewed pure constructors/decorators are explicitly allowlisted. No scope exclusion was removed.

Evidence: 246 focused core tests, 120 route/adapter tests, 30 route-field tests and 7 private HTTP reference tests passed; all 58 profiles load; eight copied-source mutants were killed with import-origin proof; mypy, Ruff, format, flake8 and `git diff --check` are recorded in `tasks/STATUS.md`. The binding checker found zero digest mismatches, while composition identified ten newly stale bound GPU reports; four ignored locals reuse the dev HTTP reports. No live run, rebind, full suite, install, network or Git delivery occurred. The exact stale list and GPU re-run commands are in `tasks/archive/closed-20261231/R2_WP12_B2F_TASK.md`. External runtime qualification, Linux and quality review remain unrun.

## 2026-09-27 R2 WP12-B2f Attempt 2 acceptance repair

The independent QA review found two evidence-scope bypasses and four contract/test gaps. The AST test now resolves reviewed import origins, refuses shadowed constructors and requires an exact equality-to-main guard. `sam3_smoke.py` had built local `Sam3SmokeCase` instances at import time, which the stricter rule correctly flagged; those cases are now built when the smoke command runs. This changes no fixture content or live smoke intent. Installed Git provenance now rejects mixed PEP 610 VCS/directory records and identifies a compliant local editable install as editable before the pinned-URL check. `CorrectionPipelineResult` requires its aspect refusal code and provenance record together.

The local private HTTP path is covered with `reference_max_aspect_error=0.04`, and the planner's larger adjacent choice is pinned by the `256x257 -> 256x256` case. Copied-source mutations of both behaviors and the four other fixes were killed. The 30 external Images Edit fixture failures came from an omitted required setting in the test helper; the two route-profile failures came from tests assuming the intentionally stale served reports would compose. The revised tests require old schemas to fail closed, while current reports must still compose. The CI metadata doubles are portable contract evidence; actual installed GPU identity remains a re-run gate.

The first full-suite invocation collided with the shared `.tmp/pytest` base and showed access-denied fixture errors. The final full suite used `.tmp/codex-tmp/pytest-b2f-attempt2-full` and passed: `4662 passed, 28 skipped, 1 warning in 391.75s (0:06:31)`. Changed-file Ruff check/format, flake8, mypy and scoped `git diff --check` passed. The task file records the Configuration audit, mutation results and five planned fresh HTTP output directories that the GPU runner must confirm absent. No install, network, GPU, secret read, evidence rebind, commit or push occurred.

## Entry format for future work

For each meaningful decision, record date, task, question, specification requirement, chosen action, why it was necessary, alternatives, tradeoffs, risks, affected files, research links, tests actually run, unresolved questions and user approval where needed. Use precise states such as proposed, approved, implemented, tested, blocked or superseded. A template heading is not evidence of completed work.
## 2026-09-27: WP13 phase A Attempt 2 QA corrections

The held-out fixture had incomplete obligations and no source/binding identity. The PM permitted one annotation-only revision before any candidate or baseline held-out run. The new digest is `dbbc0ba1364a33adedc5e3fcb55c1a7e0ff187e09f2187677181dcebc6fa435b`; case-specific reasons and the old digest are in the WP13 task. Gold now identifies source spans and target bindings. The ledger's `depends_on` only represents entity containment within the same segment, so other semantic scopes are scored as unscorable rather than treated as correct.

The scorer now separates effective completeness from strict zero-invention completeness and enforces project-local input/output areas. The WP10 manifest binds planner, segmenter and ledger bytes. Candidate C's relation example retains its original participants; the unit-limit illustration test applies to entity, attribute and count. The new Qwen runner composes the actual managed planner runtime but was CPU-tested only with clearly labelled doubles. An actual freshly generated dev-derived profile validated under the worktree source path; the first probe imported the main checkout through the editable environment until `PYTHONPATH` was set to this worktree's `src`. The runbook now sets that path on each Python call. No live inference, GPU or Gemini call occurred.

## 2026-09-28: R2 decision-76/78 attempt 1

**Question and status.** Astra A01, A03, A08 and A12 are being repaired before WP8 under user decisions 76 and 78. The PM proposed, pending user review, a language-neutral coverage policy with `min_blocking_uncovered_run_units: 2` and `max_uncovered_unit_fraction: 0.34`. The current implementation makes both required validated planner profile fields. Saved V09 tuning spans show 4/9 uncovered units in `json-lake`, a four-unit contiguous gap, so it blocks; the other four V09 rows have zero uncovered units. WP9 saved diagnostic replies include omissions and full-clause catch-alls. WP10 stage summaries retain ledger hashes and counts but not the exact bound spans, so their uncovered-unit score cannot be recomputed from those summaries. The measurement command and row table are recorded in the task handoff.

**Decision and tradeoff.** Structural `LedgerStatus.COMPLETE` remains a well-formed-ledger claim. A separate `CoverageVerdict` controls automatic no-op and edit authorization. No keyword or stopword list was introduced. The contiguous-run and uncovered-fraction rules are applied exactly as proposed. A sentence with only isolated one-unit connective gaps passes when their fraction is at most 0.34; a very short sentence with many such gaps can route to review. A one-unit omitted substantive word can pass when its fraction is small, so this language-neutral counter remains a proxy rather than proof of semantic completeness. WP8 must score false acceptance against independent semantic review.

**Instance and verification boundaries.** The observation audit still emits `selection: all`; the support boundary now routes it to review when SAM returns more than one candidate because the audit wire has no source-bound plural authorization. This preserves a single candidate without narrowing or broadening. Explicit plural/count multi-instance auto-selection remains unavailable pending an authorization wire or reviewed selection; that limitation is preferable to guessing from English morphology, particularly while WP13 items can be compound and have no planner-wire `depends_on`. Verification now carries the reviewed requirement kind into the observation-first prompt. The negative answer labels explicitly distinguish forbidden-item absence (satisfied) from presence (violated); `no - missing` is not a legal negative answer. The same-model independence gate is unchanged. The observation protocol revision is V02, and legacy V01 provenance remains parseable.

**Evidence and delivery.** Exact qualification-scope recomputation found 10 of 13 WP12-B2f bound artifacts stale after these runtime edits; two Qwen base reports and one Qwen service report remain current under narrower scopes. The WP10 manifest `3e09fcbd…` is stale. Report files and profile bindings were not rebound. Binding digests still match retained report bytes (35 OK, zero mismatches), while composition rejects affected served/HTTP qualification as expected. The final full CPU suite passed 4,785 tests with 28 skips and one dependency warning in 419.78 seconds; Ruff, format and configured 145-file source mypy passed. Direct mypy over all 31 changed Python files, including tests outside the configured scope, still reports 292 errors in 16 test/support files; it is not claimed as a pass. A01/A03/A08 copied-source mutants each failed their targeted tests with import-origin proof. Exact commands, limitations and the 47-row saved-ledger table are in `tasks/archive/closed-20261231/R2_D76_AUDIT_FIXES_TASK.md`. No GPU, network, Gemini, cloud, install, commit, push or stash was used.

## 2026-09-28: R2 decision-76/78 Attempt 2 QA corrections

**Question and decision.** Independent QA showed that the two-unit run threshold allowed a missing single-word obligation (`spoon`) to reach no-op. The PM-pending language-neutral rule is now any uncovered content unit blocks automatic action, with the configured fraction threshold retained at 0.34. Punctuation and structured wrapper syntax remain outside the segmenter's content units. On the exact 47 saved A01 rows, two additional WP9 diagnostic ledgers route to review; no row moves to automatic action. This conservative rule also stops uncovered connective words. The WP9 CPU test double was changed to a semantically equivalent delimiter-separated prompt so its complete mocked reply still exercises audit and verification without weakening the production gate.

**Contract and replay boundary.** A redundant reviewed-kind map in `ReviewedVisualContext` makes a one-field import tamper fail model validation; the request builder repeats the comparison. The authorization decoder also checks both maps against the embedded validated reviewed plan, and the registry compares the map with the saved review ledger. The durable ledger and authorization contracts advance to v2. Version-aware v1 ledger upgrade forces `needs_review` and marks the object upgraded; v1 authorization upgrade derives kinds solely from its embedded reviewed plan and marks the object upgraded. The exact stored WP10 blob decoded with four plan-matched kinds, preserving runbook input without creating an approval. Old bytes and hashes are untouched; stale evidence stays stale. Unknown versions fail. See `contracts/README.md`, the updated N026 index entry, and the Attempt 2 task for tests and residual qualification limits.

### Decision-76/78 Attempt 4 (Astra 1), in progress

QA3 demonstrated that self-consistency of a caller plan is insufficient authority. The visual seam will require the existing authorization or stored review bundle; the registry remains responsible for durable job/actor/review bindings. Production construction and decoding must supply that authority without returning a partially validated authorization. Deployed test constructors will use threshold 1 across the entire test tree; fixture omissions will be made visible or corrected through actual source coverage. No operational setting, live evidence or stored approval is changed.

### Decision-76/78 Attempt 4 (Astra 1), CPU completion

Both QA3 findings are fixed. Visual validation now compares the canonical caller plan with the required existing authorization or stored review-bundle hash, before using kinds. The authorization decoder stages its object locally and validates visual data before return; registry stored binding and strict v1 behavior are preserved. All deployed threshold constructors across tests use 1; the only threshold 2 is an explicitly named override test. Original observation/diagnostic prompts are preserved, with genuine source-unit coverage and paired omission-to-review tests. Initial diagnostic failures showed that covering a conjunction alone was insufficient because non-visual declarations do not count as requirement coverage; final fixtures include the article/preposition too.

Final focused slice: 286 passed. Copied-source control: 4 passed; authority-hash mutant: 4 failures; builder-revalidation mutant: 2 failures/2 passes. Each pytest process asserted copied-source import origin. Full suite: **4801 passed, 28 skipped, 1 warning in 416.32s (0:06:56)**. Post-suite Ruff and format passed on 40 changed Python files; configured mypy passed on 145 source files. Exact commands, Configuration audit and four-part handoff are in tasks/archive/closed-20261231/R2_D76_AUDIT_FIXES_TASK.md, Attempt 4. Stale inventory remains ten editor reports, three current narrower Qwen reports, seven WP10 implementation mismatches plus one profile mismatch, and 66 historical correction blobs. All 35 profile-to-report digests still match. No evidence rebind or live requalification; no STATUS edit or Git publication. Work remains on main at f017e1f32303087788b572305efd8ea05085388f for independent QA.

### Decision-76/78 Attempt 5 (Astra 2), implementation and focused evidence

QA4's remaining P2 is addressed by separating strict parsing from authority. `RegistryResolvedReview` is a plain immutable class with guarded construction, carrying the verified job, actor, current configuration, review-bundle digest and plan digest. Only registry resolution produces it. Both visual entry points require it, including when validating an existing context instance. The decoder shares the private visual data validator and returns no authority; strict v1/v2 checks remain. Registry loads now revalidate the persisted review/support/kind/visual binding, while existing destination checks stay mandatory. Operator creation resolves its stored bundle; Gemini and Images Edit resolve authorization authority; WP10 resolves its manifest through the configured registry before reading candidate images.

The PM threat model remains pending user review: trusted in-process Python, untrusted durable/external inputs, no attempt to prevent deliberate introspection/object forgery by trusted code. Pydantic 2.13.5's TypeAdapter bypassed a dataclass initializer in the first negative test, so the authority is deliberately not a dataclass or Pydantic model. A validation test with arbitrary types enabled refuses dictionary reconstruction. No new external library API, model, dependency, operational default or profile is introduced.

Focused slice: 66 passed, followed by the expanded authority/WP10 slice at 36 passed. Copied-source control: 5 passed; entry-type mutant: 2 failures; builder-validation mutant: 2 failures; registry-revalidation mutant: 1 failure, all with DID NOT RAISE and both module origins asserted. The WP10 CPU probe uses a read-only SQLite source connection and a project-local DB copy, retaining original artifact reads. It stops exactly at `stored WP10 authorization refused: authorization is stale for current configuration`. No entry or approval is manufactured. The stale inventory remains ten editor reports, three narrower current Qwen reports, seven WP10 implementation and one profile mismatch. Final full/static evidence and the Configuration audit follow in the Attempt 5 task handoff.

Attempt 5 validation follow-up: the first complete run exposed 30 route-test failures from two registry doubles lacking the new `resolve_authority` method. Those doubles now resolve the visual authority through the shared real test-owned registry fixture; no production check or test expectation was relaxed. The affected Gemini, Images Edit and geometry files pass 63 tests in 24.06s. All three copied-source mutants were rerun against final runtime source and killed with the five-case passing control and both import origins asserted. The second full run uses fresh `.tmp/astra2/full-final2`; its final result belongs in the task handoff. A concurrent actor updated STATUS decisions 93-96, including decision 94 recording trust-boundary approval; this agent left that file untouched.

Attempt 5 final completion: **4805 passed, 28 skipped, 1 warning in 423.69s (0:07:03)**, exit 0, `.tmp/astra2/full-final2.log`. Post-suite Ruff passed, format check found 44 Python files already formatted, configured mypy passed all 145 source files. Final mutation control 5 passed; three mutants killed (2/2/1 failures), both import origins verified. WP10 remains correctly refused because its stored configuration hash differs from the current profile, with the exact digests and refusal in the Attempt 5 task. Independent QA, Linux CI and all GPU/cloud/quality/performance requalification remain not_run. Main at `f017e1f32303087788b572305efd8ea05085388f`; no commit/push/stash. STATUS's concurrent decision-94 approval record is left intact and distinguished from the original PM-pending assignment. The final task includes the Configuration audit, complete stale list and four-part handoff.

### 2026-09-28: Decision-76/78 Attempt 7 started

QA6 found omitted index etag/created_at comparisons and raw upgrade provenance. The repair inventories every field, shares full index projection with registration, and applies strict wire validation to both serialization directions. Existing registry authority and QA1-QA5 guards remain intact. Configuration impact is none for operational settings; wire bounds and equality are mandatory protocol/safety invariants. Evidence and final field audit will be recorded in Attempt 7 of the task. STATUS and retained runs are outside edit scope.

### 2026-09-28: Decision-76/78 Attempt 7 implementation and proof

Full-record comparison now shares the existing registration projection and exact v1/v2 ETag formulas; creation time is compared with its payload source. Strict wire/nested validation replaces raw scalar assignment and coercive support decoding, and encoding traverses the same validator. Field-inventory tests cover every index/payload field. Both requested copied-source mutants fail with DID NOT RAISE; final copied control has 98 passing cases. Self-review identified and restored the former replay importer's exact prompt/provenance digest check; a nested context mutation now covers it. The first full run began before that final check and is preliminary; a fresh final full run is required afterward. WP10 still refuses stale configuration and the stale/binding inventory is unchanged. Full/static final results belong in the task handoff; no live quality claim or STATUS/Git delivery.

### 2026-09-28: Decision-76/78 Attempt 7 final gates

QA6 P2/P3 are fixed in the working tree. Final fresh full CPU suite: 4901 passed, 28 skipped, 1 existing warning in 423.50s; post-suite Ruff check/format pass across all 337 repository Python files; configured mypy passes 145 source files. Both requested copied-source mutants fail with DID NOT RAISE, with 98 controls passing and final runtime bytes matching the copied control. Final-code WP10 still refuses stale configuration; exact stale inventory and 35 bound-file hashes are unchanged. Attempt 7 records field-by-field classification, configuration audit, commands, limitations and the four-part handoff. State is REVIEWING pending independent QA. No STATUS/runs edit, evidence rebind, install, external network, GPU/cloud, commit, push or stash.

## 2026-09-28: decision-76/78 Attempt 8 started

QA7 shows that artifact integrity and plan-declared source hashes leave an unchecked cross-artifact boundary. This final decision-99 attempt inventories independent durable counterparts and moves available comparisons before registry authority construction. SAM response bytes do not exist at resolution; their future response gate must remain explicit. No operational default, profile or evidence changes are authorized. See the Attempt 8 task brief/configuration impact and implementation plan.

## 2026-09-28: decision-76/78 Attempt 8 implementation and self-review

The registry now checks actual source bytes/ID, durable request submission identity, source geometry, support identity/region approvals and frozen reference transfers before issuing authority. Both the existing-authorization and pre-registration bundle token paths check stored reference scope. The unchanged strict codec/index and authority constructor remain mandatory. Reference-image evidence encoding now projects its existing dataclass fields through the same strict decoder. No operational setting/profile/authority type changed.

The task table records each cross-artifact comparison and exclusions for fields without an independent source, including future SAM responses and nonpermission metadata. Tests refresh digest/ETag/index and, where appropriate, the job submission digest. Final focused slice: 261 passed. Final copied-source proof: 216 controls passed, source-byte and source-ID removals each cause DID NOT RAISE (2/2 mutants killed). The first 5016-pass full run is preliminary because self-review subsequently added the pre-registration reference-scope guard; the final fresh full run and static results are recorded in Attempt 8. WP10 still refuses stale configuration; the stale inventory is unchanged. No STATUS/runs edit or Git delivery.

Attempt 8 final gates: **5019 passed, 28 skipped, 1 warning in 424.15s** using fresh `.tmp/astra5/full-final2`; subsequent Ruff/format pass all **338 Python files**, configured mypy passes **145 source files**. Final mutation proof retains **216 controls and 2/2 killed mutants**. Source SHA-256 is `7ef4476514b29f445ab3da657f8323dd8568a86dfc32b1ad6656055b39a774d5`, matching the copied control. QA7 P2 is FIXED; state REVIEWING pending independent acceptance. This is the final decision-99 attempt; rejection returns the WP to the user as BLOCKED. Main HEAD remains f017e1f, with no Git delivery or STATUS/runs modification. Full evidence and explicit limitations are in the task's final completion report.

## 2026-09-28: Isolated QA2 environment and baseline

The user started the PM delivery sequence. P0 created a read-only candidate snapshot for independent GPT-6 Sol/high QA2 at `.tmp/worktrees/flux-budget-qa2-20260928`, based on `efc7026`; all 66 copied candidate files match the recorded SHA-256 manifest. Only enumerated tokenizer inputs were copied, never model weights or credentials. Main remains untouched by the reviewer.

The worktree owns a fresh Python 3.12 `.venv`. Original cached wheel archives were recovered without extraction or repackaging, restricted to matching installed versions and supported tags; copied bytes were hash-checked. Initial offline resolution did not find `tokenizers==0.23.2`; a later targeted recursive scan found the unchanged wheel in `wheelhouse/sam3`, SHA-256 `2e96f5699d5249c9c64aa8412e044f727aae3a4098cf830f9901ec1afc361cde`. It was copied into both worktrees and installed offline into Attempt 3. That environment now has the CPU/dev/build pins plus `psutil==7.2.2`, with prefix/import/temp containment and disabled user/system site-packages checked. `google-auth==2.58.0`, required by pinned `google-genai==2.23.0`, still has no available cached wheel, so production-import tests there remain pending. The PM requested only missing pinned CPU wheel acquisition from PyPI, with no model or paid-service calls; no permission is inferred before the user replies. `pip check` describes the installed subset, not the optional editor runtime. No main-environment packages were changed.

The user then explicitly chose shared dependencies instead of separate environments. Worktrees now use the canonical project interpreter read-only with explicit worktree source selection, per-worktree temp/cache and import-origin assertions; PM verified the real `correction_production` module and pinned SDK import from Attempt 3. No package download is needed or authorized by this answer. The old worktree environments are unused. A containment-checked cleanup command targeting only those two PM-created `.venv` directories was rejected by tool policy before execution; no deletion is claimed and no alternative deletion mechanism was attempted. Source work and tests are not blocked by retaining them.

## 2026-09-28: Qwen-Image-2.1 prompt budget before authorization (P3 Attempt 1)

The previously deployed Qwen listener counted the pinned raw-template prompt and image positions before compute, but correction could create or consume reviewed authorization before it learned that the same prompt was too long. The approved P3 change shares the CPU algorithm with correction, verifies the complete official processor file set at the configured local path and binds its digest, raw-template revision, token cap and condition resolution in `qwen_prompt_contract`. Current managed route settings must match the listener's configured Qwen budget and character ceiling. The final V06 text and transformed source geometry are checked before review, at selected registration/import, before provider dispatch and at listener admission. All early current correction Qwen routes are reference-free; a future reference-bearing route remains unsupported until its verified reference dimensions are available before review. No model call, SAM run or synthetic mask is used to estimate the budget.

The new Qwen `openai_images_edit_probe_v6` evidence refuses old Qwen v4 bindings without rewriting them. FLUX v5 and non-Qwen v4 contracts retain their prior semantics. Only the selected WeeLLM model/runtime mapping is supported by the CPU algorithm; SGLang's prompt algorithm remains unknown, so its tracked example declares a null descriptor and fails configuration validation. This is a PM-approved fail-closed compatibility decision, not an external runtime result. The changed import closure invalidates Qwen base/service/HTTP and managed served reports, including FLUX/SDXL served scopes that import the new files. Fresh qualification and visual review remain separate work. Exact CPU tests, mutation proofs and stale-inventory details are in [the P3 task](tasks/archive/closed-20261231/R2_QWEN21_PREFLIGHT_TASK.md) and [N047](docs/note/N047-qwen21-preauthorization-prompt-budget.md).

## 2026-10-01: P3 Qwen integration into main (PM)

The frozen 40-file Qwen candidate was applied to main after hash verification. Three overlapping docs/task files were merged three-way, keeping main's newer N048 row. Two independent-QA nits were fixed: the capacity-one docstring now names v6 evidence, and the prompt-counter loader's docstring and missing-path diagnostic now cover both FLUX.2 Klein and Qwen-Image. The author ran focused tests only, as briefed. The PM's canonical full suite then found 32 pre-existing tests outside the candidate that still encoded pre-P3 behavior. They were updated to the approved P3 design, without changing runtime code:

- Validator order and messages: the shared FLUX/Qwen tokenizer message; the Qwen V06 and Qwen listener-identity refusals that now fire first; the Qwen mapping refusal that shadows the generic stale-WeeLLM-label refusal on a Qwen route.
- Qwen bindings are now guarded. The prompt-counter test accepts either the exact counter (processor installed) or the precise setup error (absent processor), never `None`. SDXL still loads no counter. A Qwen route without a processor path is refused, and a tokenizer path on SDXL is refused.
- The SGLang Qwen example intentionally refuses validation, as the approved fail-closed P3 decision requires. A test-only registry, `tests/support/tracked_profiles.py`, lists such profiles with their exact refusal. Profile sweeps skip them. `tests/unit/test_noncomposable_profiles.py` proves that each one still refuses for its recorded reason, so the registry cannot hide another breakage. The example's raw geometry and remote HTTPS placeholders stay pinned.
- Former SGLang wire-level mock tests (source-only fields, SGLang error mapping, SGLang overlap and geometry) cannot run, because no SGLang Qwen adapter configuration can exist. One test now asserts that the mapping is refused even with the approved descriptor. The generic overlap and size-multiple rules run on the vLLM-Omni mock. SGLang-specific wire coverage is retired until a qualified SGLang mapping exists; the SGLang mock-profile assumptions remain pinned.

The CI recovery (Luna, reviewed by Sonnet 5.5) was merged in the same batch. Its one P2 finding, a dropped tokenizer-override assertion, was restored in the skip-guarded FLUX counter test.

## 2026-09-28: B3 loopback test credential boundary (candidate)

The user selected explicit standalone loopback-test mode for dummy service TLS and keys. `RuntimeSettings.loopback_test_security` selects an existing unique `.tmp/<run-id>` directory; logical direct `.secrets/<name>` service credentials are resolved through the unchanged strict loader under that directory. Model, cache, output, public CA and normal credential roots stay canonical. The mode refuses remote/DNS/plaintext service hops, proxy/remote listeners, cloud providers, acquisition and HF token configuration. Normal profiles declare null. Project Python may still use ordinary real keys in normal operation; this agent neither inspected such material nor made cloud calls.

The first revalidation implementation reparsed normal profiles, changed object identity and broke existing route tests. The repaired path revalidates constructed models only when test mode is enabled; normal resolution retains its prior object identity. Test mode revalidates at resolution and before each lazy key read. The shared profile model adds a null field, so whole-profile hashes can stale historical evidence even in normal mode. SDXL, FLUX and Qwen service/HTTP projections conditionally bind an enabled mode/root without changing their normal projection material. The anonymous Images Edit qualifier explicitly refuses test mode; a separately reviewed TLS/key-aware qualification path remains necessary before model-backed B3 evidence. No historical report bytes were rebound or rewritten.

Attempt 2 follows two independent NOT READY security reviews. Public CA resolution now excludes both canonical and active run-scoped private credential directories, with lexical validation plus resolved-path checks before a CA read. The tracked CPU loopback composition suite covers each credential consumer and kills all 12 reviewer-supplied copied-source mutants with import-origin assertions. Duck-typed test-mode inbound contexts and direct calls to the anonymous Images Edit runner now fail closed. [N049](docs/note/N049-b3-loopback-qualifier-design-input.md) records the distinct producer/consumer root identity issue for the later keyed qualifier; no resolution is claimed here. The exact gate results and candidate hashes are in [the B3 task brief](tasks/archive/closed-20261231/R2_B3_LOOPBACK_SECURITY_TASK.md).

Attempt 3 (Claude Sonnet 5.5) answers the Attempt 2 re-reviews. One helper, `outbound_ca_forbidden_secret_root`, now supplies the run root that every outbound CA consumer (Qwen, SAM, external editor, correction, Images Edit and knowledge embedding) forbids: in test mode it requires the typed, revalidated context and refuses a duck-typed object whether it omits, nulls or even carries the correct root; normal mode keeps its optional lookup. The probe that found the SAM and editor gap also showed the same gap in three consumers that read the attribute directly, so they use the helper too. The tracked suite now swaps the public CA directory for a junction after resolution at each consumer, covers every standalone-reachable outbound binding kind for CA location, and kills the reviewer's consumer-level mutants. A CA inside another run's `.tmp/*/.secrets` is still admitted; that scope stays a PM/user decision.

## 2026-10-01: B3 integration into main (PM)

Both independent re-reviews of Attempt 3 returned READY (Opus 5.5 and GPT-6 Sol, agent-reviewed). The PM re-verified the 39 frozen hashes and merged the candidate three-way from base `c552c5a` on top of the Qwen P3 integration. Both sides of the import conflicts were kept, and `external_openai_services.py` dropped the `SecretLoader` import that neither side still used. The B3 design-input note moved from N048 to [N049](docs/note/N049-b3-loopback-qualifier-design-input.md), because main already had an N048. The Opus P3-A3-1 edge, a typed context whose settings drop test mode after resolution, is now pinned by a tracked test. That test fails if the helper's normal branch returns `None` (mutant x27). The brief's field name was corrected (P3-A3-2). Live keyed B3 qualification, the TLS-aware Images Edit qualifier and Linux CI remain pending.

## 2026-10-01: Gemini reference ceiling and the stale reference-rights gate (audit D1, D4)

The capability audit found two restrictions without a basis, and the user approved fixing both (decision 105).

- **D1, Gemini reference ceiling.** The schema capped Gemini extra references at 4. Google documents at most 14 input images for `gemini-3.1-flash-lite-image`. The ceiling is now derived from that protocol-bound figure (a hosted model has no pinned artifact, so its documented API limit is a protocol bound): 13 extras, because SOURCE always takes one slot. At request time the adapter also counts the optional soft guide, and it refuses more than 14 total inputs with `gemini_input_image_limit_exceeded`, before loading the key or charging the ledger. Profiles keep 4. Advertising more requires the D2 reference-influence evidence, because Google's number permits inputs but does not prove that they influence the edit.
- **D4, the reference-rights gate.** Two refusals for reference-enabled FLUX and Qwen `project_editor_v1` routes cited an open "reference-rights gate". No user ever decided such a gate. Correction never executes `project_editor_v1` routes, and the rights of each reference are checked in `support_assembly`. The refusals stay, as a protocol boundary, but now state that real reason. The stale sentences in `docs/editors.md`, `configs/README.md` and N027 were corrected. Historical entries above are left as written.

Details and the Configuration audit are in [the task file](tasks/archive/closed-20261231/R2_D1_D4_PM_TASK.md).

## 2026-10-01 R2 D3 Attempt 1: implementation scope

The D3 brief authorizes exactly FLUX.2 Klein 4B distilled native-mask editing and Qwen-Image-2.1 reference editing in complete safetensors snapshots and architecture-specific single-file transformer layouts. Decision 106 prohibits downloads. The candidate will use pinned Diffusers loaders and meta-only remapping proofs, separate immutable package manifests and model/runtime identities, and unchanged resource/lifecycle configuration. Existing GGUF qualification bytes are preserved and are not evidence for the new layouts.
## 2026-10-01 R2 D3 Attempt 1: frozen result and blockers

The completed CPU/source candidate adds two safetensors layouts for each supported family and wires them through the editor service/private worker. New selections use pinned Diffusers directly; the existing GGUF paths remain unchanged. Source review found that safetensors FLUX VAE closure must include its I64 scalar BatchNorm counter, so the new parser checks that exact buffer role and rejects integer weights. Official metadata hashes retain family/variant identity, and new code is included in evidence hash scopes; no historic artifact/report is rebound.

Final focused results: 374 passed/6 skipped; 74 D3 synthetic/meta tests passed; 47 evidence-scope tests passed; Ruff/format and mypy (151 modules) pass. The one full run returned 5313 passed, 64 failed, 45 skipped, 14 errors and 3 warnings in 584.57 s. It exposes existing worktree-local .venv/processor requirements that the authorized shared environment does not satisfy. No baseline full run was made, so baseline equivalence is not claimed. The candidate is BLOCKED for release, pending independent review, environment/test-contract resolution and separately authorized live qualification. Exact audit, command logs, limitations and freeze scope are recorded in the D3 brief and ignored .tmp/review manifest. No install/download/network/GPU/provider/Git delivery occurred.
## 2026-10-01 R2 D3 Attempt 2 repairs

Both independent reviewers returned Attempt 1 NOT READY. The repair derives serialized canonical text keys from validated companion tie metadata and pinned Transformers all_tied_weights_keys, verifies actual parameter identity on meta, accepts alias-present/canonical-only forms and requires every canonical tensor. Unique storage is counted once. Tests use real tiny pinned classes and test-owned companion manifests, not real weights. RAM/VRAM/reserve admission tests are independent; tracked tests cover link/junction resolution doubles, foreign repository/revision with refreshed manifests, companion identity through real expected-shape derivation and each offline flag.

Qwen ComfyUI selection is not advertised because official provenance is unverified; the retained converter is only an inspected mapping primitive, not a usable selected layout. Official Diffusers Qwen single-file remains implemented. Current qualification code cannot qualify any new safetensors identity. The listener and service factories now refuse qualification_required before credentials/resources/preflight. Existing GGUF capability gates were restored. Qwen discards its unused head/logits before GPU transfer; admission conservatively counts initial weights. Unsupported dtypes have explicit refusal. Legacy private *_gguf_path names remain compatibility projections and are documented; no public alias or field migration was needed. Direct registry preflight still imports heavy libraries in the parent and repeats worker file hashing; cost is unmeasured and must be addressed during P4 before served enablement.

Validation and concrete stale scope/report inventory are recorded in tasks/archive/closed-20261231/R2_D3_EDITOR_LOADER_LAYOUTS_TASK.md. No old evidence was rebound. No full-suite repeat, installs, network, GPU/provider/model calls or Git delivery are authorized. Historical Attempt 1 conclusions are superseded by Attempt 2's report, not erased.

## 2026-10-01 R2 D3 Attempt 3: alias payload equality and residual P3 items

Claude Sonnet 5.5 (tier 2, second slot). Sol re-review returned NOT READY with one P1; Opus returned READY with P3s. Decisions: (1) a stored tied alias is admitted only if its payload bytes equal the canonical tensor, otherwise `tied_alias_value_mismatch` (new `PreflightCode`); the alternative of counting alias bytes conservatively was rejected because the loaded encoder would also no longer match the declared tied architecture. (2) The pinned official FLUX VAE hash in the approved companion manifest is enforced for the safetensors package. (3) The early `qualification_required` refusal now covers the three route factories. (4) Literal classes are corrected: GiB conversion protocol-bound, offline flag safety-bound, distilled flag artifact-bound; a context-aware A3 audit replaces the value-keyed A2 audit. Tests: unequal/equal alias and budget boundary for both layouts, shard/offset/chunk comparison, shared-parameter identity doubles, VAE weight enforcement, route factories (18 cases), Qwen head discarded before the device move. Evidence is CPU/mock_contract only; live loading, GPU and served qualification stay not_run. Details and audit: tasks/archive/closed-20261231/R2_D3_EDITOR_LOADER_LAYOUTS_TASK.md Attempt 3; note N011.

## 2026-10-01 R2 D3 Attempt 4: NaN aliases and the Qwen VAE pin

Claude Sonnet 5.5 (tier 2, final slot). A fresh Sol re-review of Attempt 3 returned NOT READY: (P1) an alias byte-identical to its canonical tensor but containing NaN is not `torch.equal`, so the pinned loader keeps two storages and admission undercounts; (P3) the approved Qwen F32 VAE pin was unused. Decisions: (1) refuse a NaN-bearing tied payload with `tied_alias_nan_payload`, scanning the canonical payload in `_IO_CHUNK_BYTES` blocks with the leftover bytes carried across blocks, for BF16, F16 and F32 and both signs; counting the alias separately was rejected because a NaN embedding is invalid and the tied architecture declares one storage. (2) The Qwen safetensors package verifies the approved F32 VAE manifest (size and streaming SHA-256) and refuses any other VAE until P4. Tests: dtype x layout x position x sign refusal, outside-tensor NaN not blocking, chunk-boundary scan for every position and chunk sizes 1, 3, 5, 7, 8 bytes and 1 MiB, specials (infinities, zeros, subnormals, extremes) not flagged, budget boundary refusal, the real VAE pin and a synthetic changed-VAE probe. Evidence is CPU/mock_contract only; live loading, GPU and served qualification stay not_run. Details and audit: tasks/archive/closed-20261231/R2_D3_EDITOR_LOADER_LAYOUTS_TASK.md Attempt 4; note N011.

## 2026-10-01: D3 integration into main (PM)

GPT-6.1 Sol and Opus 5.5 both reviewed D3 Attempt 4 as READY (agent-reviewed). The PM re-verified all 29 frozen hashes and found no delta outside the manifest, then committed the candidate on its branch (`5569b35`) and merged it into main. The only conflict was in this file: both sides had appended sections, and both were kept.

Two nonblocking P3 items stay open for a later frozen change:
- a test docstring at `tests/unit/test_editor_safetensors.py:1030` describes the tie behaviour backwards;
- a missing approved VAE manifest or an unreadable pinned VAE raises a generic `ArtifactManifestError` or `PermissionError` instead of a coded `EditorModelPackageError`.

Opus measured one P4 risk. The worker runs the whole preflight, which hashes every package byte (and the Qwen VAE a third time), inside the 180-second `worker_startup_timeout_seconds`. At 0.49 to 1.01 GB/s, that hashing is estimated at about 60 to 120 seconds for the roughly 60 GB Qwen package. P4 must measure real startup before any served route is enabled.

## 2026-10-01 R2 D5 Attempt 1 Linux ownership candidate

Selected one isolated subreaper guardian per owned HTTP/compute tree; no global
parent subreaper, cgroup writes or polling-only fallback. EOF detects caller death;
direct unreaped child identities remain stable under the sole reaper. Completion
requires ECHILD, worker status, terminal IPC proof and guardian exit. Configuration
impact was completed before runtime changes; existing worker and HTTP lifecycle
budgets are reused. N050 records alternatives, source/API evidence and Linux gates.
New module inclusion stales affected base/service/HTTP/served evidence; no old
report or authorization was rebound. Ruff/type checks and mock contracts are
reported in the task. The worktree has no `.venv` launcher; native Windows tests
that require it are an environment blocker until a permitted shared-environment
test launcher is supplied. No dependency change, installation or canonical
checkout write was made. PM owns independent QA and Git delivery.

Final D5 mock contracts passed 28 tests with four Linux real-process cases not_run.
Focused ownership/qualification/hash scope aggregate passed 167 (six skips, one
native launcher excluded after an environment failure). Exactly one full CPU run
failed: 5264 passed, 64 failed, 47 skipped, 14 errors, three warnings in 587.12 s.
The missing worktree `.venv` / strict prefix expectations and absent Qwen processor
artifacts block acceptance. Both mypy platforms pass (151 source files); Ruff
check/format pass (361 formatted files). The task remains BLOCKED for validation,
with a frozen candidate for review; no success or Linux live claim is made.


## 2026-10-01 R2 D5 Attempt 2 review corrections

Both independent Attempt 1 reviews returned NOT READY. Failed-launch ownership is
now retained; done/reaped and guardian exit zero precede cleanup verification.
An unverified adapter cannot launch a second tree or recertify an empty stop.
Errors/deadline expiry retain the sole subreaper until ECHILD, with cached unreaped
direct-child identities and preserved worker status. Bounded reason codes preserve
prctl/procfs setup diagnostics. Stop and startup use absolute total deadlines;
worker fds exclude control and guardian stdin/stdout detach after worker launch.
Guardians are excluded from RSS telemetry. No new operational setting was added.
N050 records D-state/outstanding-owner limitations. Existing hash scopes include
the new module; exact closure checks pass. Concrete known stale reports and
authorization filenames are in STATUS; no stored bytes or bindings changed.
The task completion report records final tests, equivalent mutants, probes,
configuration audit and open OS acceptance gates. No full-suite repeat or Git
delivery; model/provider/network/GPU/live Linux execution is not_run.


## 2026-10-01 R2 D5 Attempt 3 review corrections

Opus P1-A/P3-A/P3-B and Sol F1-F6 are corrected. Decision: the caller-side proof is a
permanent latch, so no later terminal frame can recertify a stream that already
failed; rejected alternative: draining until a clean `done` (it hides real guardian
faults). Consequence: a latched owner needs a service restart; N050 records this
availability tradeoff. Guardian cleanup reports its first error even if ECHILD
follows, pre-launch EOF and setup refusal require ECHILD, and one absolute deadline
covers stop and wait. Editor launch failures before `spawn` recover like Windows;
only an unverified or unexpected post-spawn failure keeps the adapter unhealthy.
Interrupts are re-raised unchanged after verified cleanup. No new operational
setting was added and Windows Job paths, `sam3_process_ownership.py` and
`editor_worker.py` are unchanged. Changed files: `linux_process_ownership.py`,
`editor_process.py`, `tests/conftest.py`, `test_linux_process_ownership.py`, N050,
STATUS and the D5 task. Evidence is mock/unit only; Linux real-process execution
and Ubuntu CI are not_run, and the 13 `.venv`-dependent editor-process tests are
blocked by the absent worktree `.venv`.

## 2026-10-01 R2 D5 Attempt 4 review corrections

Sol's cross-family review of Attempt 3 (NOT READY, 24 hashes intact) found a P1 and two
P2 defects. Decision for the P1: the guardian inherits the service's host GPU lease
descriptors (`inherit_fds`, guardian only; the worker gets `close_fds=True`), so the
lock outlives a restarting service until the guardian has proven ECHILD and exited.
A restart that races it gets the existing bounded `GpuLeaseConflictError` or
`GpuLeaseTimeoutError`. Rejected alternatives: a durable on-disk admission interlock
(a second state store that can itself go stale) and holding the exclusion only in the
service (the Attempt 3 behavior, which the review reproduced with native locks). The
lease gains `inheritable_descriptors()`, which releases by close only once shared,
because an explicit unlock would drop the lock for the guardian too. The exclusion
exists only for services with a `gpu_sharing` profile. Decision for N2: typed reply
accounting plus strict `ids`, `stopping` and `ready` schemas, so an unexpected or
invalid reply latches the owner permanently. Decision for N3: alive-on-latch
reporting is limited to the Linux owner; Windows `WAIT_FAILED` propagates as on base.
No new operational setting was added; Windows Job paths, `sam3_process_ownership.py`
and `editor_worker.py` are unchanged. Changed files: `linux_process_ownership.py`,
`editor_process.py`, `gpu_lease.py`, `editor_service.py`,
`tests/unit/test_linux_process_ownership.py`, `tests/unit/test_gpu_lease.py`, N050,
STATUS and the D5 task. `gpu_lease.py` and `editor_service.py` were already in stale
editor, HTTP, served and Qwen scopes; no new scope is affected. Evidence is
mock, unit and native-lock tests on Windows; Linux real-process execution and Ubuntu
CI are not_run, and the 13 `.venv`-dependent editor-process tests are blocked by the
absent worktree `.venv`.

## 2026-10-01 R2 D5 Attempt 5 review corrections

Fresh Sol and Opus reviews of Attempt 4 (NOT READY, 27 hashes intact) found two P1 and
two P2 defects plus Opus P3 items. Attempt 5 is tier 3 (Claude Opus 5.5).

Decision for A4-N1 (P1, nested cleanup released the GPU early): a lease custody
protocol rather than a lease in the HTTP guardian or an on-disk interlock. Both HTTP
runners spawn their guardian with `lease_custody=True`. Every compute guardian below
it deposits `SCM_RIGHTS` duplicates of its lease descriptors before launching compute
and withdraws them only after its own ECHILD. The root keeps any deposit that was not
withdrawn until its own ECHILD. Rejected: a runner-level lease (the runner does not
choose GPUs and would hold them for the whole served lifetime); sparing lease-holding
children from SIGKILL (insufficient, and cleanup becomes unbounded); a durable
interlock file (a second persistent state store). Consequence: a failed withdrawal
over-extends the exclusion until the root exits; it never shortens it.

Decision for A4-N2 (P1): validate `kind` as a string first, latch any exception
raised during classification, and require exact pre-launch refusal and `done` key
sets. Decision for A4-N3 (P2): the guardian exits 1 after reaping whenever supervision
or cleanup failed, an unexpected pre-launch child existed, or a pre-launch refusal was
not delivered. Decision for A4-N4 (P2): refuse lease descriptors 0-2 at adapter binding
and spawn instead of duplicating them, because a duplicate would not be owned or
released by the lease object. Opus P3-2: refuse known network or cluster lease
directories on Linux from `/proc/self/mountinfo`, failing closed when the table is
unreadable. Opus P3-3: N050 wording and heading fixed. `poll()` now takes its lock
within the kill bound.

No new operational setting was added and `config.py` is unchanged. Windows Job paths,
`sam3_process_ownership.py` and `editor_worker.py` are unchanged. Changed files:
`linux_process_ownership.py`, `editor_process.py`, `gpu_lease.py`,
`flux2_private_http.py`, `qwen21_qualification.py`, `tests/conftest.py`, the ownership,
lease, FLUX and Qwen unit tests, N050 and its index, the GPU and editor guides, STATUS,
lessons and the D5 task. Every changed source file was already in the stale editor,
HTTP, served and Qwen hash scopes. Evidence is Windows mock, native-lock and
custody-seam tests, probes and copied-source mutants. Linux real-process execution
(five new skip-guarded tests) and Ubuntu CI are not_run.

## 2026-10-01 R2 D5 Attempt 6 review corrections

GPT-6.1 Sol's review of Attempt 5 (NOT READY) found three P1 and two P2 defects plus
P3 audit-row issues. Attempt 6 is tier 3, attempt 2 of 3 (Claude Opus 5.5).

Decision for A5-N1 (P1, `RecursionError` from `json.loads` bypassed the latch): bound
nesting structurally before decoding (`MAX_FRAME_NESTING = 2`, the depth of the deepest
valid frame) and latch every `Exception` from decoding or classification. Rejected:
catching only `RecursionError` (other decoder failures would still escape) and raising
the recursion limit (moves the threshold, and a deep frame still costs CPU). Decision
for A5-N2 (P1, the same failure in custody escaped cleanup and retention and leaked
descriptors): the custody root matches exact deposit bytes with a regular expression
and never JSON-decodes depositor input; every custody path turns any `Exception` into
a refusal with unconditional descriptor cleanup; `_pause` and the cleanup handler
catch every `Exception`. Decision for A5-N3 (P1): after the deposit acknowledgement
and before `Popen`, a pending stop signal or caller EOF raises the new pre-launch
reason `launch_abandoned`; `main` proves ECHILD before releasing custody. Decision for
A5-N4 (P2): pacing comes from sleeping the rest of an absolute quantum, never from a
`select` timeout, and one tick serves at most one message per readable custody socket.
Decision for A5-N5 (P2): one absolute deadline across the deposit send, its retries and
the acknowledgement, and across the withdrawal send and reply. The send uses the
per-call `MSG_DONTWAIT` flag, because the shared upward endpoint's open file
description must keep its blocking mode for the other guardians. Rejected: a socket
timeout on the upward endpoint (it sets `O_NONBLOCK` on the shared description) and a
`select` for writability (it would add another pacing path to reason about).

No new operational setting was added and `config.py` is unchanged. Windows Job paths,
`sam3_process_ownership.py` and `editor_worker.py` are unchanged. Changed files:
`linux_process_ownership.py`, the ownership unit tests, N050 and its index, lessons and
the D5 task. `linux_process_ownership.py` was already in the stale editor, HTTP, served
and Qwen hash scopes, so the stale-evidence list in STATUS is unchanged. Evidence is
Windows mock contracts with real socket pairs and descriptors, the reviewer probes rerun
in bounded subprocesses and copied-source mutants. Linux real-process execution (three
new skip-guarded tests) and Ubuntu CI are not_run.

## 2026-10-01 R2 D5 Attempt 7 review corrections

GPT-6.1 Sol's review of Attempt 6 (NOT READY) accepted every A5 and earlier finding as
resolved except A5-N5, which remained open through one P2 (A6-N1), and found one P3
(A6-N2). Attempt 7 is tier 3, attempt 3 of 3 (Claude Opus 5.5), a narrow fix.

Decision for A6-N1: call `sendmsg` directly with `SCM_RIGHTS` ancillary data and the
per-call `MSG_DONTWAIT` flag. CPython 3.12's `socket.send_fds` accepts `flags` but drops
it (installed `Lib/socket.py`), so the Attempt 6 deposit send still blocked on a full
queue. Rejected: setting the upward endpoint non-blocking or giving it a timeout (it is
an open file description shared with other guardians). The A6 flag test stubbed the
wrapper and was replaced by socket-object `sendmsg` spies plus the installed wrapper
compiled verbatim. The Linux full-queue test now runs in an owned child with a hard
timeout. `recv_fds` also drops flags but is called without any, after `select`
readiness; this was checked and left unchanged. A6-N2: N050 now gives the frame cap as
128 KiB.

Changed files: `linux_process_ownership.py`, the ownership unit tests, N050 and its index,
lessons and the D5 task. `config.py` and every profile are unchanged; the STATUS stale list
is unchanged because the source was already in the stale scopes. Linux real-process
execution and Ubuntu CI are not_run.

## 2026-10-01: D5 integration into main (PM)

GPT-6.1 Sol and Opus 5.5 both reviewed D5 Attempt 7 (Opus 5.5, tier 3, attempt 3) as READY for source integration (agent-reviewed). The PM re-verified all 27 frozen hashes and found no delta outside the manifest. It committed the candidate on its branch (`9de1983`) and merged it into main after D3. Seven documentation files had append-only conflicts, and both sides were kept. The source files merged automatically.

Opus's five nonblocking P3s stay open as residuals:
- the UTF-16 nesting pre-scan claim;
- a control descriptor below 3 when the caller's stdio is closed;
- an empty custody message read as EOF;
- an unacknowledged withdrawal exiting 0;
- a missing test for a deposit with extra descriptors.

Native Linux acceptance stays BLOCKED until Ubuntu CI runs the skip-guarded Linux cases. Linux live execution remains `not_run`.

## 2026-10-01 R2 D2 implementation decision record

The CPU implementer uses a separate opt-in reference-evidence ledger role so decision 106's six calls do not alter earlier five-call image-edit accounting. The qualification harness alone constructs an evaluation capability; public capability discovery remains reference-free until a current configured report is verified. The synthetic matrix holds source and instruction fixed within each A/B pair and swaps only the first ordered reference. Palette metrics establish narrow influence evidence; they do not establish preservation, general quality or human acceptance. No provider call is authorized for this implementer. See [the detailed plan](tasks/IMPLEMENTATION_PLAN.md) and [task impact](tasks/archive/closed-20261231/R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md).

The inspected adapter maps retries from `correction.cloud_budget.max_safe_transport_attempts`, not from `editor.gemini`. The dev profile has three; the D2 runbook requires an explicit staged value of one instead of silently overriding it. The C06 route uses one already. An initial CPU fixture addressed the wrong schema field and failed closed; its repaired fixture uses the real mapper. Older prelive smoke fixtures now omit references because those capabilities truthfully advertise zero; explicit adapter transport tests retain labelled test capabilities with references. No transport-only success is promoted to influence evidence.

The new report loader is imported through the Gemini capability factory, so exact transitive closure tests require `gemini_reference_smoke.py` in the FLUX HTTP, Qwen HTTP and served (including capacity-one) inventories. Those scopes were updated, without exemptions or historical evidence rebind. A reserved diagnostic mode can run after the matrix with the same ledger and a recorded reason; its report never mints references. External APIs remain the existing installed Google SDK; new Pillow operations were signature-inspected at 12.3.0 and executed only on synthetic CPU fixtures. Ruff and mypy pass; final test totals are recorded in the task completion.

The full run produced 5,268 passes, 45 skips, 65 failures and 14 errors. Shared-parent interpreter selection does not satisfy existing runtime/subprocess checks for `<worktree>/.venv`, and approved Qwen processor metadata is absent in this isolated checkout. One Qwen route test also retains the pre-D1/D4 message. A copied, origin-asserted base-source comparison reproduces representative failures (seven failed/one passed/one error), including operator registration and SAM entrypoint checks. No shared environment was duplicated, no absent artifact was acquired and no tests were skipped to conceal this red gate. Final focused validation passes 199 tests/one skip after eight additional D2 safety/validation tests; runtime source remained unchanged after the full run. PM owns canonical prerequisite reconciliation and fresh full/CI acceptance.

## 2026-10-01 R2 D2 Attempt 2 repair

Both independent Attempt 1 reviews returned NOT READY. Repair preserves the provider boundary and decision 106's six total calls while using the profile's canonical R2 ledger. Explicit first provisioning owns a fixed create-only accounting namespace; ordinary execution has no ledger override/bootstrap, validates instance/file identity and durable call witnesses, and refuses concurrent invocation. The loader only reads existing accounting and checks report identity/count. Interrupted accounting fails closed; user-directed recovery must reconcile actual spend rather than reset it.

Fixture/report/metric v2 change every ordered reference between A and B, record expected/alternate fractions per quadrant, and require every claimed slot to pass. Failed first pairs stop after two calls; a passing single pair may qualify only one when the four-slot pair fails. Mask transport is bound, so instruction-only evidence grants zero to soft-guide routes. Tolerance and margin are fixture-derived and consumer-enforced. D2's exact 140-module import closure includes ledger/path/resource guards and is independently checked, including dropped dependency mutations.

Tracked regressions cover each ignored slot, duplicate-first/order-confused inputs, restart/second path/deletion/replacement/reset/concurrent invocation/exhaustion, same-length raw substitutions, margin-only refusal and retry-profile refusal before accounting/output/key access. The initial Opus SDK-version mutant survived; a focused installed-version drift regression now kills it. Legacy reviewer probes are rejected at strict options parsing; current-API tracked tests and a fresh copied-source scope probe establish the deeper guards. See the task completion report for exact final counts, logs and audit.

Attempt 1 reference evidence is obsolete. Gemini concurrency, FLUX/Qwen HTTP, served micro-batch/capacity-one and Qwen base/service reports remain stale; narrower SDXL/FLUX base/service scopes are not changed by D2 alone. No report bytes are rebound. D1's 14-image protocol-bound classification and D4's rights gate for direct project_editor_v1 callers are retained for PM integration with 4c2a6d6. No provider, install, internet, GPU, canonical ledger, credential-content or Git-delivery action occurred.

## 2026-10-01 R2 D2 Attempt 3 repair

Both Attempt 2 re-reviews (Sol 6.1 and Opus 5.5) found defects that the Attempt 2 tests did not catch, and this repair is by a different model (Sonnet 5.5, tier 2 attempt 3). The Attempt 2 four-slot claim is withdrawn: its A/B inputs changed all four references together, so a correlated proxy that read one swatch and inferred the whole palette qualified four slots. The harness now runs one baseline call with four ordered references and one intervention per slot that changes only that slot (five calls plus one reserved diagnostic, six total under decision 106). A slot passes only when its own quadrant follows the new reference, loses the baseline colour and every other quadrant keeps the baseline colour; the first failure ends the run. Fixture/metric v3 and report schema 3 bind per-slot comparisons that the loader re-derives from retained candidate bytes. Rejected alternative: keep A/B and add more pairs, which still cannot isolate a slot.

Accounting was reordered so cheap local checks precede durable state: the key file load and the new public `GeminiEditorAdapter.preflight` of every request run first, and each witness is written inside the adapter's existing `pre_dispatch_validate` hook after the reservation. A failed key load therefore no longer locks the non-renewable allowance. Provisioning now refuses a missing ledger (it cannot mint a budget), validates everything first, creates the namespace atomically and prints the ledger instance ID for `tasks/STATUS.md`. Lock refusals now name a concurrent run, a stale lock after a crash or an unprovisioned namespace and never auto-clean.

**PM decision (2026-10-01, conservative and reversible, pending user review):** the evidence loader checks only portable facts (ledger path, instance ID and call count; Attempt 3 also compared witness digests when present, which Attempt 4 found carry no provenance and supplements with the exact per-call ledger rows) and the operating-system file identity is compared only on the execution path. Consequence: a byte-identical project copy or a restore with the same instance ID still loads evidence on another host but cannot continue spending. Residual risk: an administrator who replaces ledger and witnesses together can still reset local accounting, as the runbook already states. Because the hashed scope covers nearly the whole package, almost any later commit to a scoped module stales a report and renewal needs a new budget decision.

Evidence: focused selection 404 passed/one Windows symlink skip, Ruff check/format 361 files and Windows mypy 151 source files passed, 45 of 47 adapted Sol/Opus and new Attempt 3 mutants killed (two redundant loader guards are equivalent by construction). See the task completion report for the commands, the mutant/probe tables and the Configuration audit. No provider, install, internet, GPU, canonical ledger, credential-content or Git-delivery action occurred.

## 2026-10-01 R2 D2 Attempt 4 repair

Both Attempt 3 reviews (Sol 6.1 NOT READY with P1-A, P1-B and P2-C; Opus 5.5 READY with P3-A to P3-D and a tolerance advisory) were repaired by Sonnet 5.5 (tier 2 attempt 4, its last). The PM decided that every source-touching item lands before the freeze, because the 140-module closure makes any later change stale the live report.

Content-blindness: the fixed A/B colours were a constant of the fixture. Each run now draws a 128-bit nonce, a SHA-256 ordering of eight vetted RGB-cube corners (levels 25 and 230, at least 205 RGB units apart, about 102 per channel from the gray source) assigns each quadrant a baseline and a different intervention colour, and schema 4 binds the nonce and palettes, which the loader re-derives and uses to regenerate the requests and recompute the metric. The tolerance cap rises from about 0.0906 to 0.2 and the margin floor to 0.2 (half the 0.4 separation); CLI defaults are unchanged. The threat model is a stateless provider without fixture knowledge; the evidence is two-state per slot and assumes independent calls. A provider that holds the nonce, or an administrator who rebuilds the exact ledger rows, is outside the model and documented as such. Rejected alternatives: a per-run random colour per slot (cannot guarantee separation) and a secret held by the harness only (the report must be re-verifiable by the loader, which needs the nonce).

Ledger binding: the report, the witness and the loader now bind each call's exact ledger reservation (digest of the nonce-bearing request ID, 1-based sequence, state, attempt count), so a ledger that copies only the instance ID and the count is refused. Witness files are written only after the harness has read that exact row in the dispatch-started state, and they only add rollback detection and a digest check; they carry no provenance, which corrects the Attempt 3 wording. The operating-system file identity is still compared only on the execution path. Reports and bindings use a project-relative POSIX ledger path with Windows spellings normalized. Preflight additionally builds and closes one client (`GeminiEditorAdapter.preflight_client`) and probes the accounting namespace; a failure inside the remaining claim window still consumes the allowance and is documented. The 256-byte lock-record read is classified safety-bound.

Residual risk: the loader compares recomputed JPEG colour fractions exactly, so a different Pillow or libjpeg build could refuse the report (fail closed). Evidence: focused selection 482 passed/one Windows symlink skip, Ruff check/format 361 files and Windows mypy 151 source files passed, 79 of 81 adapted Sol/Opus and new Attempt 4 mutants killed (n5 and n6 equivalent by construction) plus the reviewers' own v1 to v12 and Sol mutants (v8 and v12 equivalent by construction), and replayed reviewer probes. See the task completion report for the commands, tables and the Configuration audit. No provider, install, internet, GPU, canonical ledger, credential-content or Git-delivery action occurred.

## 2026-10-01 R2 D2 Attempt 5 repair (P3 only)

Claude Opus 5.5 (tier 3 attempt 1) fixed only the P3 findings of the Attempt 4 reviews (Sol 6.1 N1 to N3, Opus P3-1 to P3-4); nothing was redesigned and every Attempt 1 to 4 fix is kept.

- Lock record: `_held_lock_message` now reads at most 257 bytes through a stream and refuses a longer record as unreadable and oversized, so a valid JSON prefix padded past 256 bytes never names a live owner. The lock is never removed. Attempt 4's `read_bytes()[:256]` read the whole file.
- Probe file: when the probe was created but its removal fails, one bounded extra removal attempt of that exact uuid-named file follows; if it still fails, the refusal names the retained project-relative path. Locks, witnesses, the binding and the ledger are never touched, nothing is reserved or dispatched, and a retained probe does not block a later run. An exclusive-create collision (`FileExistsError`) never removes the existing file.
- Preflight coverage: the v8 equivalence claim is withdrawn. The five requests differ in encoded size (3812/3813 bytes here), so a tracked regression derives the budget from the encoded matrix (equal to the reviewer's `max_total_image_bytes=3812`, `max_image_bytes=1000` on this host), checks the premise through the adapter's own `preflight`, and requires zero dispatches and zero reservations.
- Wording: the guarantee is per-slot dependence on the uploaded reference content under a fixture-blind provider. A fixture-aware table over the eight public, nonce-independent swatch encodings is equivalent to decoding and also passes; the evidence does not defeat it.
- Cross-host determinism: report schema 5 records `image_codecs` (Pillow, zlib, zlib-ng, JPEG codec, libjpeg-turbo). These are provenance rather than a gate, because byte-equal regeneration and exact metrics are the real requirement and a gate on version strings would refuse identical bytes. A regeneration or metric refusal names a differing identity. The new zero-cost `--host-check` prints the source and eight swatch PNG digests and one fixed noisy JPEG's digest, decoded-pixel digest and fractions, with a `comparison_sha256`. The runbook requires equal values on every host before provisioning and the live calls. Rejected alternatives: embedding fixed JPEG bytes in source (bulky; the printed JPEG digest exposes an encoder difference instead) and hard version equality in the loader (over-strict).

Evidence: focused eleven-file selection 500 passed, one Windows symlink skip; Ruff and Windows mypy passed; 32 copied-source mutants were run, with 29 killed, v12 and o7 equivalent (accepted by both reviewers) and Sol's verbatim lock anchor invalid because its A4 line was replaced (four re-expressions were killed). Windows host-check `comparison_sha256` is `eb6e23a933dad85ea98785a312dc2171736973b61acc2cc2d938b085a83ed798`. Linux is `not_run`. Live D2 calls remain unspent.

## 2026-10-01 R2 D2 Attempt 6 pre-freeze fix (four P3 findings)

Claude Opus 5.5 (tier 3, attempt 2) fixed only the four P3 findings from the two READY reviews of Attempt 5. Nothing was redesigned.

- **Codec provenance before spend (Opus P3-1).** `_image_codec_identity()` is built and validated once in the zero-cost preflight, after request admission and before the client preflight, the probe file, reservations and witnesses, and the report uses that same object. An invalid identity, such as a version string longer than the 64-character field bound, refuses with "reference image codec identity preflight failed" and leaves zero dispatches, reservations and witnesses. Previously it would have failed after the six calls were spent. `_codec_drift_note` now catches any failure while building the local identity and appends a fixed "unavailable" note, so the precise request-identity or metric refusal keeps its message and type.
- **Killing tests for two audit clauses (Opus P3-2).** New tracked tests: an exclusive-create probe collision never removes the existing file, and a missing, null, empty or incomplete `image_codecs` (or a non-string or padded `schema_version`) is refused. They kill Opus's `opus5-probe-collision-cleaned` and `opus5-schema-codecs-optional` mutants, which previously died only to a reviewer probe file.
- **Wording (Sol P3-A and P3-B).** One in 1680 (8P4) is the chance of guessing the entire ordered four-colour baseline without the nonce; a single quadrant's baseline is one in eight. An identical `--host-check` fingerprint is a prerequisite sample that can detect encoder or decoder differences, not proof of codec equivalence for every live candidate. The loader still fails closed. The `derive_palette`, `_host_check_candidate` and `host_check` docstrings, `docs/editors.md` and N018 now say this.

Evidence: the focused eleven-file selection gave 505 passed and one Windows symlink skip. Ruff and Windows mypy passed. 44 copied-source mutants were run (`.tmp/review/a6_mutants.py`): 40 killed, v12 and o7 survived as before (equivalent), and two A5 anchors are invalid because their lines changed. Both were re-expressed and killed. All seven Opus A5 mutants and the five A6 mutants were killed by tracked tests. The Windows host-check output is byte-identical to Attempt 5 (`comparison_sha256` `eb6e23a9...d83ed798`). Linux remains `not_run`, and the live D2 calls remain unspent.

## 2026-10-01 R2 D2 Attempt 7 final pre-freeze fix (Sol A6 N1, Opus A6 P3-1 and P3-2)

Claude Opus 5.5 (tier 3, attempt 3 of 3) fixed exactly the three findings that the PM accepted from the Attempt 6 delta reviews.

- **Ledger opening was a durable write (Sol N1).**
  - `GeminiCallLedger.__init__` always commits: it bumps `commit_generation` and inserts a commit token, even with `require_existing=True`. Attempt 6 opened the ledger before its "zero-cost" preflight.
  - The harness now reads `(instance, used)` through the existing read-only `_binding` snapshot (`mode=ro`) for the restart and diagnostic-budget checks. It runs the key load, request admission, codec identity, implementation and configuration hashes, client construction and probe file before opening the ledger. After opening, it refuses before any reservation if the opened ledger's reference count differs from the snapshot.
  - Request admission and client construction belong to the adapter, and the adapter type requires a ledger. So the ledger-free part moved, verbatim, into a new base class `GeminiEditorPreflight` in `gemini_editor.py`. `GeminiEditorAdapter` inherits it, with the same methods, the same constructor checks and the same error order, so the harness's admission is still the adapter's own.
  - Rejected alternatives:
    - a fake ledger subclass or `object.__new__` (couples to private state);
    - duplicating the admission checks (Sol A4 N3 requires the adapter's own checks);
    - rewording the refusals instead of reordering (the PM required "no accounting state was written" to be true).
  - Ledger semantics and schema are unchanged.
  - Consequence: `gemini_editor.py` is in the `gemini_smoke.py` implementation-hash scope, whose Gemini concurrency reports were already stale. All other scopes that include it also include `gemini_reference_smoke.py`.
- **Post-spend window (Opus P3-1).**
  - `_implementation_hash()` and `_config_hash()` are now computed once in the zero-cost preflight and reused, so the report binds the code and configuration that this run checked. A bound source read failure is refused before any spend.
  - The report build and write now sit under a handler. Like the call-loop handler, it writes `failure.json` through `_record_spent_failure`: reservations before and after, witnessed dispatch numbers, completed cases and a reason. That record is best effort and never replaces the original error. Nothing is retried and nothing is reopened.
- **Non-`ValueError` codec failures (Opus P3-2).** The tracked codec-preflight and drift-note tests are parametrized with a `RuntimeError` from the version lookup. They kill both the preflight and the drift-note `except ValueError` narrowing mutants.

Evidence: all CPU, mock_contract or mutation evidence.
- Focused eleven files: 522 passed, one Windows symlink skip. Ruff and Windows mypy passed.
- 65 copied-source mutants (`.tmp/review/a7_mutants.py`, tracked tests only): 60 killed, v12 and o7 equivalent as before, and three invalid anchors (v8, Sol's A4 lock line, A5 codec recording), each re-expressed and killed.
- Sol's A6 probe file: 7 passed. Its durable-ledger repro is now `(2, 2, 0)` before and after.
- Opus's A6 probes: 2 passed. The post-spend probe now fails as intended, because the injected hash failure is refused in the preflight with zero spend.
- The host check is identical to Attempts 5 and 6 (`eb6e23a9...d83ed798`).
- Linux and the live calls remain `not_run`.

## 2026-10-01 D2 Attempt 8 narrow exception-preservation repair

Attempt 8 corrects the failure-path contract. No accounting rows or tokens were written by the SQL read-only preflight snapshot; SQLite `mode=ro` may nevertheless create `-wal`/`-shm` sidecar files. Do not use `immutable=1`, which can miss live WAL accounting. On a post-spend failure the recorder drains its owned count task before returning, including repeated cancellation; unavailable count or witness reads become JSON null and it still attempts `failure.json`. Secondary `BaseException` failures cannot replace the primary error. A secondary cancellation is explicitly chained to the re-raised primary; no cancellation request is cleared. Thus `Task.cancelling()` retains pending requests, while a task ending with an ordinary primary exception is faulted rather than `Task.cancelled()`. Recording is best effort and a write failure can leave no record. Invocation-lock unlink is attempted once: with a primary error, a cleanup failure retains the lock and adds a recovery note to that error; without a primary error the cleanup failure surfaces. No retry, automatic lock recovery or budget reset is allowed. The D2 loader refuses a report directory containing `failure.json`, even if the report write completed before an fsync/close failure. The shared `gemini_smoke.py` write primitive is unchanged. Optional re-binding after open (Opus P3-3) remains a residual outside this narrow repair.

The prior Attempt 7 statement that the recorder never replaced the primary was false for BaseException/cancellation. Corrected by tracked count/witness/write and lock failures, including an event-driven real thread read under repeated cancellation. The task retains correction notes on Q:205/Q:206. No model/configuration/schema/budget changes. Initial new-test failure concerned cancellation object identity across asyncio.shield, not primary identity; the test now checks the documented cancellation type/counter contract. The first guarded focused-suite launch was blocked before collection because its inherited reviewer write guard excluded the user-specified a8-tmp; the guard now permits that exact owned directory. Validation remains pending until recorded in the completion report.

### D2 Attempt 8 validation completion

537 focused tests passed with one Windows symlink skip. All 12 manifest Python files pass Ruff check/format; win32 mypy passes 151 source files. A7 replay: 46 killed, 2 previously documented equivalents, 17 outdated anchors; all 17 adapted anchors killed. New mutations: 13 killed; unmodified 15-case control passed. All guard logs show zero forbidden hits. Host check ran once with provider_calls=0 and the unchanged required comparison digest. Source self-review used a reconstructed A7 module whose SHA-256 exactly matched the frozen manifest; the delta contains only the requested changes. No paid calls or budget changes. Full row-by-row audit and per-mutant evidence are in the task report. State REVIEWING pending independent review; Opus P3-3 remains a residual. Owned temporary trees are removed before the final freeze and handoff.

## 2026-10-01 B3 TLS qualifier Attempt 1: design

Read N049 and the B3 briefs. Absolute credential roots cannot define cross-run served authority.
Keep loopback_test_security_identity unchanged for other evidence; the served qualifier uses separate
producer and consumer records binding canonical DER CA fingerprints, opaque token fingerprints,
service ID and endpoint identity. Only security path fields are excluded from test-mode settings
comparisons; their loaded identities replace filename equality. Existing normal-mode schemas/hash
formulas stay intact, while changed source necessarily stales old implementation-bound evidence.
Environment: canonical read-only Python 3.12 environment, worktree import asserted; openai 3.13.0,
httpx 0.28.1, cryptography 50.0.1. Existing local outbound TLS and SDK clients confirm verify/context
arguments; stdlib SSLContext.get_ca_certs(binary_form=True) gives DER bytes for canonical fingerprinting.
P3-A2-3 behavior is untouched. All TLS material and service keys used by tests are generated dummy data.

### B3 qualifier transport and fixture corrections

Source inspection of create_editor_app confirmed two existing schemes: Images Edit uses Bearer,
service-info uses the raw service key. The qualifier now follows both; no server/auth protocol changes.
The publication test uses the real configured capacity/host-local lease metadata and the real app's
key checks, plus a CPU recording backend and in-process owned-job double. Initial fixture mismatch
failures were corrected in tests, keeping the production served settings checks intact. Copied-source
controls include the two pinned requirement files so Git provenance lookup is bound to the copied tree.
Normal context fixtures without loopback_test_security remain compatible. See LESSONS_LEARNED.md.

### B3 qualifier final evidence and blocker

Final focused selection: 267 passed in 378.45 s, including five identity comparison
mutants killed across producer/consumer roles; nine corrected old B3/fixture cases
also passed. Source/test Ruff and formatting pass (360 Python files), mypy passes
(150 source files). Exactly one full CPU suite: 5276 passed, 64 failed, 14 setup errors,
45 skipped, 3 warnings in 817.69 s. Existing worker/CLI code requires root .venv,
which is absent here and rejects junction targets outside the resolved worktree root.
The shared canonical environment works for the selected command/source but does not
satisfy those separate launcher contracts. The approved Qwen processor directory is
also absent; its existing fixture and mutation controls fail. A focused existing editor
process case independently reproduces the missing-path error in 0.73 s. No unrelated
source, launcher policy, environment, skipped test or historical report was changed to
hide this. A base full suite was not separately run, so no baseline-wide equivalence is
claimed. State is BLOCKED at mandatory full-suite acceptance; PM owns prerequisite
resolution and new QA. Detailed commands/counts/audit and stale scopes are in the task.

## 2026-10-02 P3-A2-3 B3 CA path boundary

The P3-A2-3 Attempt 1 implementation checked resolved paths under project `.tmp/<run>/.secrets`; GPT-6.1 Sol reproduced an outward-junction bypass and a device-prefix error-path issue. Attempt 2 now checks both absolute lexically normalized spellings and resolved targets against each run's private directory, the active credential root and project `.secrets`, and refuses Windows device namespace spellings with the fixed redacted TLS CA error. Normal-mode path policy and public CA acceptance elsewhere under the project root remain unchanged. See `tasks/archive/closed-20261231/R2_P3A23_CA_BLOCK_TASK.md` and `.tmp/ca2-final.md` for the Attempt 2 evidence and residuals.

## 2026-10-02 P3-A2-3 CA block accepted after Attempt 4

Attempts 3 and 4 (GPT-6.1 Sol, tier 2) close the remaining spelling gaps. All comparisons with a private root now go through one shared normalizer. It folds Windows-equivalent component spellings (trailing dots and spaces, case), expands 8.3 short names through `GetLongPathNameW`, refuses alternate data streams and strips the `\\?\` drive prefix on both operands. The native calls are guarded by `sys.platform == "win32"`, so Linux mypy passes and non-Windows hosts refuse cleanly without touching ctypes.

The fresh Sol 6.1 and Opus 5.5 delta reviews are both READY. The PM added root-side prefix cases to the tracked test, which kill the reviewer mutant that survived.

Residuals are recorded in `tasks/archive/closed-20261231/R2_P3A23_CA_BLOCK_TASK.md`:
- another run's `.secrets` that is itself a junction to a public directory (F2, PM decision pending user review);
- mixed UNC spellings, which are refused by containment;
- junction setup outside `try:` in a few tests;
- hard links and copies.

## 2026-10-02 R2 P4a qualification tooling (Opus 5.5, attempt 1)

P4a lands every CPU-side change that the P4b GPU requalification needs, in one frozen source change. Task: `tasks/archive/closed-20261231/R2_P4A_QUALIFICATION_TOOLING_TASK.md`. Research note: [N052](docs/note/N052-qwen21-references-and-package-identity.md).

- **Qwen references (user decision 114, 2026-10-02: N = 3 and option A).** `configs/dev.yaml` serves N = 3 references on the `qwen-image` listener and its Images Edit route:
  - `max_total_reference_pixels` is 4,718,592 and `worker_max_frame_bytes` is 268,435,456, so a reference input batch fits;
  - `reference_max_pixels` stays null;
  - the 2048 capacity-one listener stays instruction-only.

  The text cap (2,048 tokens) and the prompt contract revision are unchanged.
- **Correction budget.** `_qwen_route_budget_fits` counts the source plus every ordered reference against the pinned 8192-frame RoPE table. Pre-review counts each reference as a `condition_resolution` square, which gives the fewest frames for a fixed area. Registration and import count the exact header size of each reference whose bytes match the bound destination digest. A plan without references is unchanged.
- **Recorded budget.** Each Qwen base case and HTTP candidate records a `position_budget`. Validators require `condition_count == 1 + references`, a consistent target frame below the limit, and more frames for the reference case. The served report does not repeat it.
- **No batching switch.** The service already gives each reference request a unique batch key and a per-worker reference slot (`editor_service.py:366-391`), so a reference request never shares a micro-batch.
- **No truncation.** The pinned pipeline and processor apply no truncation (`pipeline_qwenimage21.py:276-285`, `processing_qwen3_vl.py:30-38`).
- **D3 package identity.**
  - `editor_package_identity.py` defines `EditorPackageIdentity`. FLUX.2 Klein and Qwen-Image-2.1 base, service, private HTTP and served reports record it, and each loader refuses evidence of another package.
  - `require_package_capability` replaces the blanket `qualification_required` refusal. After the P3 review follow-up its callers pass the validated base report's full identity, and the gate compares it field by field with the configured package's identity, then the capability labels; equal labels alone are refused.
  - Served Images Edit still refuses a safetensors listener; this is a recorded residual.
  - Schemas: the served report moves to v7, capacity-one to v4, the TLS forms to `..._v8_loopback_tls_v1` and `..._v5_loopback_tls_v1`, and the FLUX private HTTP report to 0.5. The base and service reports stay at 0.1, because their new required fields already refuse every earlier report.
- **Tooling.**
  - CLI: `sdxl-service-qualification` and `editor-live-smoke-manifest`.
  - The read-only checkers move to `scripts/verify_evidence_bindings.py` and `scripts/check_evidence_composition.py`. The binding checker refuses an oversize profile from its file size before reading, and a cyclic, too deep or too large YAML document with exit 2. The composition checker validates the private HTTP report whenever references are enabled, as `editor-serve` does, and documents which serve checks it skips.
  - `editor-live-smoke-manifest` and its loader bound the source by the selected editor's `max_image_pixels`, so a standalone editor profile without a correction block works.
- **Stale evidence.** P4a itself stales 12 of the 13 `configs/dev.yaml` editor reports: the SDXL service-concurrency report (its scope hashes `editor_service.py` and `editor_process.py`) and the SDXL Images Edit route report (served schema v7); the FLUX.2 Klein base, service, private HTTP and Images Edit route reports; the Qwen-Image-2.1 base, service, private HTTP and Images Edit route reports; and the Qwen-Image-2.1 2048 capacity-one base and Images Edit route reports. It does not stale the SDXL base capability report, whose implementation digest covers only `editor_smoke.py` and `local_editor.py`, both unchanged; the stale inventory lists it for regeneration as a plan choice. The D2 Gemini reference report also becomes stale: `gemini_reference_smoke.py` itself changed, and its validator compares the recorded `implementation_sha256` with the current scope hash. A re-bind cannot make it current. It needs a budgeted `cloud_live` re-run within the user's Gemini call budget; user decision 114 schedules that two-reference experiment after the last hash-scope merge.
- **Not run.** All live runs: P4b, D3 materialized safetensors, and served safetensors.


## 2026-10-02 R2 D6 Attempt 1: composite evidence in automatic review

User decision 114 lifts only the automatic/composite configuration refusal. Candidate
routes now carry their configured preservation strategy explicitly; the coordinator
requires existing measured composite verification, final-bound technical/independent
visual/result-gate evidence and the persisted candidate report plus source, exact
support mask, retained raw and final artifacts before automatic completion. The
primitive explicitly writes its measured outside/core/band zero counts rather than
relying on schema defaults. Missing/mismatched evidence pauses with the fixed protocol
reason `composite_evidence_unbound` only with exactly one reviewable persisted record;
persistence failure or absent/unreviewable records settle in terminal `needs_review`.
Attempt 2 preserves absent measurements as null and requires an explicit durable
verification identity for automation. Human ACCEPT shares durable artifact integrity
checks without requiring automated visual quality. A composite never
establishes editor preservation. Native automatic acceptance, mixed-strategy and
non-production refusals and empty-mask pause stay unchanged.

The standalone correction example documents a non-default automatic override; dev.yaml
stays frozen. No new module, dependency or setting. CPU contract regressions use tiny
synthetic rasters and explicit model doubles; no live/provider/GPU evidence is added.
See [Attempt 1](tasks/archive/closed-20261231/R2_D6_COMPOSITE_RULES_TASK.md#attempt-1) for the audit, checks,
mutants and review handoff. Independent review and P4b requalification remain pending;
source changes stale existing served evidence and must never be rebound.

## 2026-10-02 R2 D7a attempt 1: additive durable curation backend

Implemented decision 114's approved design in the existing knowledge modules and config.py; knowledge_runtime.py and frontend remain untouched. The task file contains the configuration audit, exact checks and mutation evidence. Twelve profiles declare required bounds; the four specified service/development profiles enable curation. Schema 4 preserves schema-3 tokens and old immutable records; the base-generated golden fixture pins both legacy hashes. Atomic guard_heads cover the winner and every member without changing empty-guard operation hashing. Dedicated conflict decisions prevent generic review/PUT/import bypass; regions retain ordinary review. No new runtime module, dependency, model setting or provider behavior was added.

Implementation details beyond the design: conflict creation uses the first ordered member's ETag as its HTTP If-Match precondition and guards all members transactionally; idempotent creates replay the immutable first revision, with current region staleness computed on read. Curation members/links must retain the appropriate kind and domain; the store verifies historical asset/member pins and asset bytes as well. A complete-scan sentinel closes the self-review finding that a bounded-but-truncated list could miss a conflict or undercount regions. Scans exceeding the configured API bound refuse through the existing capacity envelope. Existing frozen bundles and their replays stay intact.

Verified local versions: Python project venv, Pydantic 2.13.5, FastAPI 0.141.1, httpx 0.28.1 and pytest 9.1.1. Existing validation, router, SQLite and owned-thread APIs were inspected in project callers and exercised by focused tests; no new external library/provider API or network research was needed. All evidence is CPU/unit/mock; independent Sol 6.1 and Opus 5.5 review, D7b, Linux execution and live requalification remain pending. Module/config changes stale the affected qualification hash scopes; do not rebind old evidence or edit runs to make it current.


## 2026-10-02 R2 D7a Attempt 2: conflict graph and snapshot evidence

The PM-triaged fixes from both Attempt 1 reviews validate resolution's post-write active graph inside the existing store transaction, using the existing index link rules, before any record/audit/idempotency insertion. A linked loser refuses 409 `conflict_loser_referenced`; this was a conservative PM decision and is now **approved by user decision 115 (2026-10-02)**; no cascade is implemented. No existing model, ETag or hash algorithm changes. Freeze reads asset assertion IDs from the already verified immutable snapshot document, refuses snapshot-scoped open conflicts and inactive/version-stale evidence, and preserves frozen replays. Region list metadata now resolves the region's own asset head; a squatted create key returns fixed 409. Cross-domain 422 behavior is promoted to tracked regression evidence. [Knowledge platform](docs/knowledge-platform.md#d7a-durable-curation-backend) records dashboard overflow, draft-member dismissal and mandatory pre-schema-4 backup/rollback guidance.

[Attempt 2 task](tasks/archive/closed-20261231/R2_D7_KNOWLEDGE_MUTATIONS_TASK.md#attempt-2-d7a) records the checks, configuration audit delta and targeted mutants. The old Opus and Sol probe suites are superseded, not_run. No new runtime module, frontend/knowledge_runtime edit, dependency install, network/provider/GPU call, runs evidence rewrite or publication is authorized. Existing live hash-bound evidence remains stale; this candidate supplies CPU unit/mock evidence only. Fresh independent delta review and PM integration remain separate gates.

## 2026-10-02 R2 D7a Attempt 3: pre-write graph check and assertion binding

Attempt 2's post-resolution link check refused every resolution whenever the whole active graph was invalid, even for an unlinked loser (Opus finding OPUS-D7A2-01). The store now validates the active approved ordinary-record graph before and after the proposed write with the same index validators. Valid before and invalid after refuses 409 `conflict_loser_referenced`. Already invalid before the write refuses 409 `active_graph_invalid` with a fixed message and no write (later narrowed by the N1 follow-up below: a repairing resolution is allowed). The second code was a conservative PM decision and is now **approved by user decision 115 (2026-10-02)**, together with the N1 repair rule below. A new bundle freeze also refuses 409 `evidence_not_current` when a selected asset's assertion has a different nested version or content than the snapshot's immutable copy (SOL-D7A2-01, latent: no route revises an active assertion). No model, ETag, hash, configuration or profile changed.

**Follow-up for the PM:** `decide_review` approved a pending record without checking its links, which is how an invalid active graph arose. Addressed by the N1 follow-up below.

## 2026-10-02 R2 D7a P3 follow-up (N1): repair path and approval link check

Opus finding OPUS-D7A3-N1 (reproduced): approving an asset while its policy records were draft and then rejecting one left an invalid active graph; conflict resolution then refused every write with `active_graph_invalid`, and a rejected record cannot be edited, resubmitted or re-imported, so the API had no way back. Two rules, proposed by the PM and **approved by user decision 115 (2026-10-02)**:

- **Repair allowed.** The store's pre-write and post-write graph checks (same transaction, same index validators) now refuse only valid to invalid (`conflict_loser_referenced`) and invalid to invalid (`active_graph_invalid`, new fixed message). Invalid to valid, for example superseding the broken asset, is the repair path.
- **Approval link check.** `decide_review` refuses to approve a record whose own links point at a missing, rejected, superseded, withdrawn, wrong-kind or cross-domain record (fixed 409 `review_links_unresolved`, nothing written), and takes the curation lock. The check reuses `validate_knowledge_links`, which gained an optional `subjects` argument so that only the approved record is validated and unrelated broken records cannot block it.

Deviation from the PM brief, with the reason: the brief asked to refuse links to records that are not active. Taken literally that makes an asset and its applicability and transfer-policy records unapprovable, because they link to each other and the API approves one record at a time (public imports are drafts and `decide_review` is the only route to active). Draft and pending-review targets are therefore allowed; a draft dependency is still caught by the index build, which refuses until it is approved. Rejected alternatives: validating the whole post-approval graph (blocks every approval in an already invalid store and the mutual pairs); a before and after boolean (cannot attribute the failure to the approved record); an approval guard inside the store (breaks direct store seeding in tests and legacy migration). Not closed: rejecting a record that an approved record links to is still allowed and leaves the graph invalid; it is repaired through the conflict route, which needs `knowledge.api.enable_conflicts`. Repair of an already invalid store is documented in `docs/knowledge-platform.md`.

No setting, profile or model changed. See the [N1 section](tasks/archive/closed-20261231/R2_D7_KNOWLEDGE_MUTATIONS_TASK.md#p3-follow-up-n1) for checks, mutants and the configuration audit delta.
# 2026-10-02 D7b curator SPA attempt 1

The curator UI now maps D7a region/conflict envelopes, registers ordered knowledge-revision pins, requires mutation preconditions and create keys, displays stale regions and conflict decisions, and uses fixed local refusal messages. Backend, profile, dependency and static public runtime bytes remain unchanged against ba9b3b5. Deployment curation limits are not exposed by the API, so the UI leaves them server-owned. Six copied-source mutants are killed; all static/unit/build gates are recorded in the task. The initial E2E asset-label failure is superseded by the PM rerun: 6/6 passed using frontend/.tmp/d7b-playwright.config.ts, recorded in .tmp/d7b/pm-e2e-rerun.md. Both first reviews completed; their merged findings are addressed in Attempt 2, awaiting fresh delta review. See [the D7b audit and handoff](tasks/archive/closed-20261231/R2_D7_KNOWLEDGE_MUTATIONS_TASK.md#attempt-1-d7b). No commit, push, live backend or model claim.

## R2-D2 diagonal-two experiment revision (2026-10-02)

The user-selected decision 114 experiment is implemented in the existing reference smoke
module: reference 1 top-left, reference 2 bottom-right, source gray in the other two
quadrants, then only slot-2 changes. Its schema 6 report never qualifies a route. No
profile, adapter labels, thinking level, library API, model or resource setting changes.
The original five-case schema 5 path and its checks remain intact. See the Attempt 1
configuration audit and checks in tasks/archive/closed-20261231/R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md.

The separate fixed accounting namespace binds the existing canonical ledger instance,
file identity, starting count and historical reservation hash. A create-once experiment
marker in the same ledger prevents namespace deletion from reopening the allowance.
If marker commit succeeds but namespace publication fails, stop for explicit PM recovery;
never delete or replace the marker. This is an intentional fail-closed availability
tradeoff. Execution reuses preflight, codec/hash provenance, locks, witnesses and failure
recording. Separate request-ID prefixes prevent old/new fixture collisions at an equal
nonce. Full nonce palettes are retained as provenance; only the first two slots are
uploaded and mapped to diagonal quadrants.

Only CPU doubles and static analysis ran. Source changes stale gemini-reference,
flux-http, qwen-http, served micro-batch and capacity-one hash scopes; their membership
and test expectations remain unchanged because no imports or modules were added.
Independent fresh Sol 6.1 and Opus 5.5 review, PM integration/CI and all live/quality
checks remain pending. Nothing under live runs or the main accounting namespace was
accessed, committed, rebound or reset.

## 2026-10-02 R2 pre-P4b residuals Attempt 1

Candidate ACCEPT now reads the immutable report, verifies its candidate-record hash and job identity, and derives composite integrity obligations from persisted strategy or composite provenance before consulting live routes. A lowered round limit or changed service/strategy refuses with fixed `candidate_review_route_mismatch`, preserving state, ETag and records; REJECT remains possible. Corrupt/missing reports and composite artifacts retain `composite_evidence_unbound`. No live route can waive the D6 integrity guard.

Removed AttributeError from composite persistence and Qwen budget input-error handlers so programming defects propagate from those helpers. Attempt 2 also narrows the production and gate pre-review callers to TypeError, ValueError (including QwenPromptError) and FluxPromptTokenizerError; the PM fix after the Attempt 2 review adds CorrectionRuntimeError to the production closure, because `load_request_assets` raises it to refuse a route's inputs (cloud disallowed by policy, unusable reference bundle, binding deadline), so the next route is tried (regression found by the Opus delta review, OPUS2-F1). Unexpected errors reach the durable runtime: in candidate work its designed generic recovery remains needs_review/candidate_outcome_ambiguous or failed/candidate_coordination_failed and logs only the exception class; in the planning pre-review check the generic planning recovery settles needs_review/planning_outcome_ambiguous. Such errors are not diagnosed as composite_evidence_unbound or a budget refusal. Legacy reports without preservation_strategy accept as native_only only with null composite; present invalid strategies and composite provenance remain fail-closed. Both coordinator review refusals map over HTTP to 422 candidate_review_invalid, including missing/corrupt native reports. Existing D6 missing-provenance/raw-report cases retain explicit ValueError input validation and terminal NEEDS_REVIEW. Automatic gating, empty-mask handling, native routes, human quality acceptance and legacy measured-evidence rules remain intact. No configuration/profile/dependency/module or live evidence changes. Existing stdlib/store APIs only; tests, audit, mutants and limitations are recorded in [the residual task](tasks/archive/closed-20261231/R2_PRE_P4B_RESIDUALS_TASK.md#attempt-2). Independent delta review and P4b requalification remain separate gates; leave historical served evidence unchanged.

## 2026-10-02 R2 P4b: dev Qwen references stepped down to N = 2

User decision 114 allows stepping the dev Qwen reference count from 3 to 2, then 1, when a reference edit thrashes. P4b measured N = 3 on the 8 GB profile: the reference edit peaked at 6,308 MiB board VRAM and the private HTTP run failed resource admission (the failure record names no limit; exceeding the 6,144 MiB budget, `weellm_vram_budget_gb` 6.0, is inferred from that peak and the enforcing code path). N = 2 peaked at 5,754 MiB and all four Qwen 1536x1024 reports passed. `configs/dev.yaml` now sets `reference_hard_limit` and `reference_soft_limit` 2, `max_total_reference_pixels` 3,145,728 and the route's `max_reference_images` 2; `worker_max_frame_bytes` stays 268,435,456. The P4a entry above records the earlier N = 3 value. Four tests that asserted N = 3 on the dev profile now assert 2, and the override test uses N = 1. Alternative not taken: keep N = 3 and raise the VRAM budget above about 6.2 GB. Evidence: `runs/r2-p4b/20261002-075438/`; record: `tasks/archive/closed-20261231/R2_P4B_LIVE_REQUAL_TASK.md`. The SDXL service-concurrency qualification failed in two of two plain CLI runs and passed through an observe-only wrapper; the failure record keeps only the error type. A CPU probe reproduces a race in the harness's deadline accounting (`scheduler.rejected` is 0 or 1 for the same `deadline_exceeded` outcome, and `_build_report` demands 0), the most likely cause though not observed in the live runs. PM decision, pending user review: accept the wrapper-run report, which the unmodified builder and loader produced and validated, without retrying until a pass; the harness fix (residual R-F1, with the unlocked cancel/`set_exception` window in `concurrency.py`) waits for the next requalification batch (task record, "PM decision on F1").

## 2026-10-02 R2 R-F1: deterministic deadline accounting

The P4b SDXL service qualification failed nondeterministically. A queued request that expired was counted in `scheduler.rejected` or not, depending on whether the caller's cancel or the scheduler's expiry ran first, and an unlocked cancel could race `set_exception`. Sol 6.1 made the expiry count exactly once, serialized cancels under the scheduler lock, kept a shutdown cancel and a running timeout uncounted, required `rejected` 1 in the SDXL harness, and added fixed `failed_check` codes to every harness failure record. Two fresh reviews (Sol 6.1, Opus 5.5) were READY; the Opus P3 (an untested `close()` branch) gained a deterministic test, which one fresh Sol 6.1 delta review passed. Consequence: 11 of 13 dev reports become stale; the SDXL and FLUX base reports stay current. Following decisions 121 and 122, the final GPU batch requalifies the FLUX and SDXL service, HTTP and served reports; the six stale Qwen reports wait for a later batch. Record: [the task](tasks/archive/closed-20261231/R2_RF1_DEADLINE_ACCOUNTING_TASK.md).

## 2026-10-03 Gemini implementation through a restricted Windows account (decision 134)

Antigravity's `agy` CLI cannot contain agent-run code on Windows. Under the user account, a command allow rule lets agent-written tests read anything the user can read. `--sandbox` with skip-permissions escaped the workspace in the safety trial. So Gemini implementation jobs run as the local standard account `agy-runner`, which a scheduled task starts. The boundary is Windows folder permissions: the account cannot read `.secrets/` or the user profile, can read the project, and can write only `.tmp/agy-work/`. Gemini edits and runs tests there. The PM copies a result into a worktree only after review.

Rejected alternatives:
- edit-only with the PM running tests, because the user found it unreasonable;
- a pytest-only command allow rule, because it is not containment;
- WSL, because it is not installed and not qualified.

Evidence: a PM ALLOWED/DENIED probe and two seeded coding jobs on 2026-10-03; Linux not_run. Note: [N053](docs/note/N053-agy-runner-restricted-account.md); scripts: `scripts/agy-runner/`.

## 2026-10-03 R2 C2R: residual placement-authorization classes closed

The PM accepts Attempt 6 after Sol 6.1's READY delta review and Gemini's READY reasoned review, plus one final Opus 5.5 integration review (READY, 1,577 focused tests passed, and an F1 property of 1,500 examples in which none of 1,214 holder or place leads authorized; decision 135). The review files are archived under `.tmp/pm-archive/c2r/`, which is not tracked. Central docs are updated once under decision 113. The [attempt record and acceptance](tasks/archive/closed-20261231/R2_C2R_RESIDUALS_TASK.md#acceptance) distinguish class closure from remaining product and wrong-authorization residuals.

The chain was Sol A1-A2, Sonnet A3-A4, Opus A5, Astra A6. Early spelling and noun-phrase checks left authorization classes open: Unicode/quantity uncertainty, owner binding and unproven distinctness drove the Sonnet redesign; whole-sentence parsing still lost predicates, holders and places when grouping, driving Opus A5. A5 retained identity-bearing count leads and applied plural equivalence to modifiers, driving Astra A6 under decision 135. Escalation followed concrete review blockers and the recorded PM decisions, not a claim that each model exhausted its full tier budget.

The final invariants are one autonomous ADD group, complete raw/NFKC closed-alphabet certification across the ledger, whole-text count binding, and whole-sentence identity agreement. Grouped sentences agree on nominal, owner, frame, predicate and place; counts agree on total and location. A located count requires the same sentence place. A plain placeless count can accompany one matching sentence description. Count leads are complete allowlisted identity-free forms or separately bound determiners; holder/place leads refuse. Modifiers compare exactly after normalization and only the head noun has number tolerance. Owners occur only as certified determiners and agree across the target, counts and group. Revalidation uses the same binding path.

Rejected alternatives: token denylists cannot certify an open language by adding one forbidden spelling at a time. Gemini's proposed blanket mixed-frame rule (refuse every in-group count plus sentence) is rejected: plain placeless counts can accompany one sentence description, as retained and approved in N4 by user decision 136. Different sentence-to-sentence frames still refuse because their identity slots cannot be compared safely; a bare noun beside a richer sentence goes to review.

Attempt 4 narrowed `PlacementPlanningSettings.max_placements_per_audit` to `Field(ge=1, le=1)` in `src/image_correction/config.py`. Both `configs/external-qwen.example.yaml` and `configs/services/correction.example.yaml` moved from 2 to 1; `configs/dev.yaml` was already 1. This is an autonomous group-capacity bound, not an instance-total limit. No configuration value changes in this documentation task; the inherited configuration audit and failure/round-trip tests are retained in the task record.

Residuals: N1-residual is wrong authorization for negating or plural-meaning open adjectives (`a missing cup`, `stacked cups`), unchanged from base; production and h200 use `review_required`, and the PM decision is pending user review. A count excerpt `two cups` with `on the shelf` in a separate excerpt remains unresolved without source-span context. Sol F4 is a product gap: `review_required` never executes missing-object placement even after human review; a user decision is needed after R2. N4 is approved in decision 136. The capability cost is review for a bare noun next to a richer sentence about the same object. Other historical residuals remain recorded, not silently closed.

Reused CPU contract evidence: the author A6 differential evaluated 6,109 rows with zero new authorizations or changed shared authorized totals; Sol's independent differential tested 6,500 identical inputs with the same zero-widening result. Full fixture-ledger checks retain C02 balcony total 1 and C05 children total 3, using scripted MISSING addition observations for C05; its literal UNVERIFIABLE event is not claimed to authorize. Evidence is recorded in `.tmp/c2r/reports/a6-differential.json`, `.tmp/c2r/reports/a6-fixtures.json` and the Sol review. These results are reused for unchanged runtime/test bytes; no live, GPU, visual, quality or performance acceptance is claimed.

## 2026-10-03 R2 C2R-N1: head-independent modifier certification (decision 137)

The user decision requires fail-closed certification of open-slot modifiers for autonomous missing-object placement. The PM accepts Attempt 8 after READY round-2 reviews by Sol 6.1 and Gemini, pending the single final Opus review. Documentation is updated once under decision 113; the [N1 acceptance record](tasks/archive/closed-20261231/R2_C2R_RESIDUALS_TASK.md#n1-acceptance) preserves the acceptance boundary and capability cost.

Gemini's pre-mortem proposed a closed perceptual-class allowlist and supplied 68 attack inputs and 18 capability inputs, retained in [the tracked fixture](tests/fixtures/c2n1_modifiers.json). Attempt 7 admitted 54 members, but Sol's P2 finding defeated that design: the head-dependent class includes `stone lion`, `plastic flower` and `glass eye`, where a seemingly perceptual modifier can select a representation or substitute. Attempt 8 narrows certification to three exact members: `coherent`, `intact`, `lakeside`.

The invariant applies to every modifying token in all nine open positions, in both planning and hostile reply rebinding: a certified modifier must not change existence, number or real/representation kind for any plausible head. A safe sense on one head cannot certify context-free token membership. All other modifiers, including colour, material, size, shape and finish, go to review; bare nouns remain unchanged when no other requirement mentions the target; an outside requirement that shares a word with the target (for example `a cat bowl`, `a dog next to the cat` or `the tail of the cat is long` beside `a cat`) now goes to review. The rejected alternatives are noun exceptions, which restart an instance-by-instance repair chain, and a large perceptual allowlist, whose categories do not establish head-independent meaning. Finite tests support this bounded certification without proving universal semantics.

The accepted capability cost is that adjectives outside those three members now review. Sol's independent reviewer corpus records 5,684 removals across 6,235 comparable inputs; this deliberately adversarial corpus is not a production rate. Author and reviewer differentials report 0 new authorizations and no changed shared authorized totals. C02, C05 and N4 retain totals 1, 3 and 2 respectively; C05's total 3 uses synthetic MISSING observations, while its literal UNVERIFIABLE event still reviews. The recorded serial focused suite passed 3,607 tests. This documentation task reuses that CPU contract/replay evidence and does not rerun runtime tests or establish live, GPU, visual, quality or performance acceptance.

The remaining product limitation is human-reviewed execution: modifier-bearing missing objects now always need human review under the production `review_required` policy. Decision 137b assigns F4 to execute approved ones; that implementation is pending, and this documentation change does not enable it. No configuration value, profile or runtime/test byte changes in this task; the Attempt 8 row-by-row safety-literal audit and its tests remain in the task record.

## 2026-10-05 Ledger simulation Attempt 2 review repairs

The exact-two-failing-attempt assumption was not the planner protocol: terminal structural COMPLETE can still have untrusted coverage. Reviewed replacement now binds every actual response hash and configured identity and accepts the real one-call/retry-terminal shapes. The independent full-clause negative sibling required overlap and dependency operation closure in addition to marker recognition; simple supported multilingual denial forms are allowlisted and ambiguous forms refuse. Global context is a requirement rather than a permission grant. See the Attempt 2 task report and corrected N054 for tests, residual semantic limits and evidence scopes. This is CPU/source replay admission; independent delta review and live qualification remain pending.

## 2026-10-06 R3 semantic residuals: attested additions and count truth (decision 148)

R3 implementation attempt 3 (Claude Opus 5.5, a redesign to invariants I1-I3 after both round-2 reviews failed attempt 2) is the candidate accepted attempt, pending its delta review; details, tests, audit and residuals are in the [R3 brief](tasks/archive/closed-20261231/R3_SEMANTIC_RESIDUALS_DESIGN_TASK.md#implementation-attempt-3-r3-claude-code-opus-implementer-high-2026-10-06) and [N056](docs/note/N056-semantic-negation-and-count-truth.md#implementation-status-r3-implementation-attempt-3).

- **Authority keys on what the edit does, not on a label.** Attempt 1 gated the placement region kind and attempt 2 the ADD operation; both are labels the plan author chooses, so an absent object could still enter under `replace`, `attribute`, `relation`, `interaction` or `reshape_pose`. Attempt 3 uses one shared predicate (`placement_authority`): an edit introduces content when it is ADD or any target or region entity is not observed in SOURCE. Support assembly, the registry (registration and every load) and the candidate coordinator all use it; placement and host-subregion regions are limited to introducing edits with F4 authority or observed spatial edits. Rejected alternatives: matching instruction keywords (decision 130 forbids it and it is a denylist); requiring a `not_observed` requirement (author-controlled too). Cost: a non-spatial edit on a visible host's sub-region now refuses (PM decision pending user review).
- **Recognition view.** The English-first allowlist runs on the raw prompt and every decoded view (HTML references with Python `html.unescape` semantics including legacy names without a semicolon, a strict numeric pre-pass, escapes, percent-encoding, bounded fixed point) without normalization; any `&` reference left after decoding refuses as uncertified, and structural context (JSON keys and values, XML names, comments, processing instructions, unbound kinds, uncovered text) must be certified or the attestation refuses. Rejected: NFKC folding, which would make confusables safe.
- **Count truth.** The final count and the final ACCEPT re-resolve the decision-bound SOURCE attestation and lineage, and the job store re-checks both read-only in its own transaction before COMPLETED, so a direct store transition cannot bypass them; stopping states stay exempt. A read-only display command renders the clause text beside the count fields with the scope rule (count what the clause names; PM decision pending user review).
- **Absent guard** means no placement call at all.
- Evidence is CPU unit and contract tests with labelled doubles, explore-profile passes and targeted mutants (attempt 2: 8 killed; attempt 3: see the brief); no live, GPU, quality or human-review evidence. The WP13 holdout test is an autonomous-stop regression only.

## R3 Claude provider, attempt 1 (2026-10-08)

Implemented user decision 193 and amended decision 194a: selectable Claude planner/audit/verifier, sibling durable reservation budget, pinned capability/SDK identities, explicit configurable verifier trust and identity-derived relation. Gemini transport and ledger behavior remain unchanged. User-approved EXIF spatial refusal supersedes planner-only normalization for audit/verification. The conservative automatic-reference authority refusal is retained; no Claude Qwen-placement receipt is fabricated. Source research, config audit, CPU evidence, mutants and unrun qualification are owned by [the task handoff](tasks/archive/closed-20261231/R3_CLAUDE_PROVIDER_TASK.md); design/setup findings are in [N070](docs/note/N070-claude-provider-implementation.md). Independent acceptance and live quality/performance qualification are PM-owned and pending.

### GEN-QI21 attempt 1 (2026-10-08)

Decisions 185/186/188a: one Qwen image service gains text-only Generations beside Edit; explicit enhanced text wins, without a VLM call. Shared scheduler/process ownership, separate generation request/evidence, and disabled unqualified profiles are implemented. Precision is a shared service choice; unsupported request/runtime fields refuse. See [N072](docs/note/N072-qwen21-images-generations.md) and [task checks/audit](tasks/archive/closed-20261231/R3_GEN_QI21_TASK.md). Installed WeeLLM remains the earlier build until PM's phase-2 install; no live acceptance is claimed.


## 2026-10-09: R3-E2E tools, decisions 182/200

- Official API collection and canonical reconciled licences; quarantine requires hash-bound approval before promotion. Metadata never approves pixels.
- Production backend-neutral Images Generations client; a1 used the Qwen profile. Decision 202e now requires the FLUX.2 Klein generation profile after R3-FLUX2-GEN merges; no guessed keys or blank canvas.
- Claude review reuses verification role/shared ledger, whole-plan budget preflight and needs_user on flags/uncertainty. API shapes remain unverified offline.
- Evidence: [research boundary](docs/note/r3-e2e-acquisition-and-generation.md), [task/audit](tasks/archive/closed-20261231/R3_E2E_COLLECTOR_TASK.md), [commands](scripts/r3_e2e/README.md).


### Collector attempt 2

- 600 MB interpreted conservatively as 600,000,000 bytes; reference storage includes metadata and atomic peaks. Frozen seeded strata/sample persist across retries; unevaluated assets acquire no synthetic decisions.
- User-approved 207b/207d resolve licence/source proposals. Prompt count/file are hash-bound configuration; ADD human evidence never changes job status.
- Openverse query source parameter unverified offline: retained exact client-side source filtering, as authorized in F-04. Live research/quality remains not_run.
- Commands, audit, fixed findings and limitations: [Attempt 2](tasks/archive/closed-20261231/R3_E2E_COLLECTOR_TASK.md#attempt-2); [research note](docs/note/r3-e2e-acquisition-and-generation.md).
## 2026-10-08 R3-PREC attempt 1 (decision 179)

Candidate: explicit compute dtype, independently pinned SDXL file variant and restoring
TF32 execution policy. BF16/F32 source support is separate from GPU qualification;
WeeLLM hardware dtype substitution is refused. Embedding defaults stay unchanged.
Audit, attacks, checks, stale scopes and PM handoff: [R3-PREC](tasks/archive/closed-20261231/R3_PREC_TASK.md);
primary-source findings and boundaries: [N065](docs/note/N065-explicit-model-precision.md).

## 2026-10-08 R3-PREC fix round 1

Accepted review classes: explicit precision identity propagation; selected-device native
BF16 admission; environment-aware TF32 evidence and exact state restoration; duplicate
precision YAML refusal; selected SDXL artifact propagation and header-derived cast evidence.
Canonical acquisition refuses alternate identities. CPU embedding behavior/defaults and
VAE safety remain unchanged. Historical GGUF artifact preflight is separate from active
compute identity. [Behavior/research](docs/note/N065-explicit-model-precision.md);
[dispositions, audit and checks](tasks/archive/closed-20261231/R3_PREC_TASK.md#fix-round-1). No live qualification.

## 2026-10-09 R3 integration residuals a1

Decisions 198d/202j: selected-driver Claude ledger with preserved spend history; attributed authorization re-pin and legacy identity refusal; coordinator-owned child cancellation outcome with parent-bound lease; safe YAML constructor inventory and 64-container guard (the prior YAML depth residual was not a JSON guarantee). [Research, configuration audit, checks and limits](tasks/archive/closed-20261231/R3_INTEGRATION_TASK.md#residuals-round-a1-2026-10-09). No live qualification or Git publication.

## 2026-10-09 R3-VLM-SELECT accepted (a2)

Decisions 185, 186, 210b, 211, 212, 214 (R-184, R-187, R-188, R-191): VLM selectable per role through `vlm.providers`, `vlm.connections` and `vlm.roles` (planner); canonical Qwen VLM id `qwen35-2b` from the artifact manifest; `vlm.roles.verifier` removed (verifier selection belongs to R3-VERIFIER-SELECT); prompt enhancement modes `off`, `caller_supplied`, `vlm` chosen by configuration only (every committed profile `off`), with one ledger re-extraction call that must match the original ledger, else the plain prompt. Residuals (P3, [review](tasks/archive/closed-20261231/R3_VLM_SELECT_A2_REVIEW_CLAUDE.md)): no production caller passes `original_ledger` or `generator_prompt_budget`, so `vlm` and verified `caller_supplied` modes fail closed to the plain prompt (`original_ledger_unavailable`) until an orchestrator task wires them; placeholder `enhancer-role` identity on direct construction; candidate character limits; generation-timeout cross-check; strict raw-span ledger comparison. [Research, configuration audit and checks](tasks/archive/closed-20261231/R3_VLM_SELECT_TASK.md). No live qualification.

## 2026-10-09 R3-VERIFIER-SELECT accepted (a2)

Decisions 190b, 191, 196, 198 (R-075, R-076, R-077, R-179, R-191): the visual verifier is exactly the provider named by `verification.provider_id` (`qwen` or `claude-api`), selected only by the committed profile (no inheritance from `vision` or `claude`, no run-time fallback); a load-time cross-check refuses disagreeing provider, model, cloud policy, Claude role or deadline. Identity: the recorded verification identity and the transport identity check come from `verification.model_id`; `vision.model_alias` is only the wire name the endpoint serves and loads when it differs only if every `vlm` descriptor on the `vision` connection resolves to `verification.model_id` (R-191). Qwen deadline: `verification.timeout_seconds` may not exceed `vision.request_timeout_seconds`. Switch report (`verifier_switch.py`): verdict per automatic pass (conservative reading, PM decision pending user review: decision 202b may mean per prompt), the per-prompt rate and bound reported beside it, `cannot_judge` excluded from counts and denominators. Residuals (P3): inert required `verification` block on 18 service profiles; Qwen `max_prompt_bytes` (294912) and `max_images` (66) stay V06 protocol-bound source values; `switch_report` is not yet wired to the R3-AUTO-MODE false-pass fields; live evidence bound to the changed hash scopes needs requalification. [Research, configuration audit, checks](tasks/archive/closed-20261231/R3_VERIFIER_SELECT_TASK.md). No live qualification.

## 2026-10-11 R3-GEN-RESUME accepted

Decisions 245, 246, 253, 255 (R-241): `store.interruption_policy` `fail` (default) or `resume`; allowlist `RESUMABLE_STATES`; compare-and-set claim with a resume-count fence; durable request, plan, prompt and progress documents; every binding re-verified or the job ends `failed` with a `resume_*` cause; `max_resumes_per_job` 0-10 (decision 255; committed value 2); `correction_interrupted` and `max_resumes_exceeded` terminals; a hosted call is never re-sent; Claude calls in flight are exempt from the per-job cap only (decision 254, residual A2-1 fixed in INT-FIX6). Residuals: no liveness lease, terminal writes not epoch-fenced, no revocation channel for stored bundle rights. [Task, checks](tasks/archive/closed-20261231/R3_GEN_RESUME_TASK.md); owner doc [generation-pipeline.md](docs/generation-pipeline.md). No live run.

## 2026-10-11 R3-GEN-ENHANCE-DEADLINE accepted

Decisions 250b, 254 (R-243 scheduling): root cause found by code reading and CPU doubles (decoupled timers, a window that covered lease wait, cold load and two calls, `unload_when_idle` with grace 0, FIFO heavy slot); fix is a load-time static budget with `vlm.enhancement.deadline_margin_seconds`, telemetry in `lineage["timing"]`, infrastructure reasons `enhancer_startup_timeout` and `enhancer_shutdown_timeout`, the `enhancement_timeout` cap with original-prompt fallback, and a non-pre-emptive `_PriorityGate`. The PM rulings Q1-Q4 (overrun takes the enhancement-off path and keeps the references; static deadline from validated parts plus telemetry; a queued enhancement before a queued generation without pre-emption; an overrun caps the job) were approved by the user (decision 254). Residual: with `correction.mode: after_generation` a capped generation can end `completed` through a bound correction pass. Cold-start cost on the 8 GB profile is `not_run`. [Task](tasks/archive/closed-20261231/R3_GEN_ENHANCE_DEADLINE_TASK.md); [docs](docs/generation-pipeline.md).

## 2026-10-11 R3-GEN-VERIFY-ESC accepted

Decisions 236, 245, 248, 254 (R-243, R-240): Claude Haiku 5.5 verification escalation for generation after all n candidates are verified locally; the top-ranked liftable failing candidate only; stricter verdict wins; `claude-generation-verification-disagreement-v1` record; `resolve_review` lifts REVIEW only when everything is satisfied and never REJECT; automatic references block escalation; shared 3-call job cap and day share. Needs `observation_first_v1`. No live Claude call. [Task](tasks/archive/closed-20261231/R3_GEN_VERIFY_ESC_TASK.md); [docs](docs/generation-pipeline.md).

## 2026-10-11 R3-GEN-GEMINI-WIRING accepted

Decisions 247, 250a, 253 (R-221, R-222, R-223, R-232): Gemini generator route with its own ledger and budget, `cloud_references` forbidden or rights_checked (withheld set caps `cloud_references_forbidden`), no local heavy slot for the hosted stage, partial paid results kept with cap `n_incomplete`, durable `cloud_generation` record, `seed_kind: slot_index`, admission `cloud_not_allowed` (403) and `cloud_budget_exhausted` (400, after the replay lookup). Deviation: the task file states `max_output_pixels` up to 16,777,216; the code bound is 268,435,456 (the docs follow the code). No live Gemini call (`not_run`). [Task](tasks/archive/closed-20261231/R3_GEN_GEMINI_WIRING_TASK.md); [docs](docs/generation-pipeline.md).

## 2026-10-11 R3-GEN-CORRECT accepted

Decisions 227c, 253 (R-008, R-165, R-233): `generation_pipeline.correction` (`mode`, `correct_when`, `timeout_seconds`, `provider_profile_id`, `preservation_mode`, `max_edit_rounds`, `max_reference_images`, `max_extra_vlm_calls`); `correcting` state; a verified bound pass completes the job with a `deliverable`; a restart ends `failed` / `correction_interrupted`; output under `<store.artifact_root>/<job id>/correction`; one-shot `generation-run` refuses with `correction_not_wired`. [Task](tasks/archive/closed-20261231/R3_GEN_CORRECT_TASK.md); [N077](docs/note/N077-generate-then-correct-flow.md).

## 2026-10-11 R3-GEN-PIPELINE accepted

Decisions 227, 247 (R-165, R-219, R-221..R-223, R-244): durable SQLite job store with immutable terminals, `POST /v1/generation/jobs` with `Idempotency-Key`, `deadlines.*`, `store.*`, `admission.*` (including `max_concurrent_heavy_stages`), `acceptance.max_identity_*`; manual selection wait outside the job deadline and restored after a restart (decision 247); tag prompts go through the VLM planner. [Task](tasks/archive/closed-20261231/R3_GEN_PIPELINE_TASK.md); [docs](docs/generation-pipeline.md).

## 2026-10-11 R3-PRES-REPORT accepted (PM a3)

Decisions 169b, 184, 264, 273 (R-059, R-060, R-072): exterior preservation metric `aligned_tiled_residual_v1`, implementation version 2.

- **Modes:** `off`, `report` and `gate`; `gate` needs a hash-bound calibration manifest.
- **Fail-closed coverage:**
  - every tile holding a usable exterior pixel is scored for flags;
  - only tiles at or above `min_tile_exterior_fraction` count as clean evidence and toward the `min_measured_exterior_fraction` floor;
  - an empty or margin-swallowed exterior is `unverifiable`, and only a declared global edit is `not_applicable`.
- **Label kit:** key v2 binds the metric id and version, the parameters digest, the pre-registration digest, the blanked-sheet digest and the per-row hashes. Unmeasurable rows are excluded and listed.
- **Review history:** after two review rounds the PM fixed the Opus N1 false pass directly (decision 130). N1: a band beside an off-grid mask sat in sub-fraction tiles and passed.
- **Residuals:**
  - the key file is unauthenticated;
  - the manifest does not bind the editor model identity, which must be fixed before the first gate profile;
  - there is no minimum bad-row count (N082 Q1);
  - `requirements.lock` lacks numpy.
- **Evidence:** no live run, label round or gate profile exists yet.
- **Links:** [task](tasks/archive/closed-20261231/R3_PRES_REPORT_TASK.md), [N082](docs/note/N082-preservation-metric-preregistration.md).

## 2026-10-11 R3-WORKFLOW-DOCS accepted

Decision 272: [docs/agent-workflow.md](docs/agent-workflow.md) (roles, lifecycle, tool map, guard hooks, hard rules), [CODEX_JOBS.md](tools/agent-workflow/CODEX_JOBS.md), hook template `tools/agent-workflow/settings.example.json`; closed workflow reviews moved verbatim to `tasks/archive/agent-workflow/`. The SessionStart and PreCompact template entries were not run live.
## 2026-10-11 R3-AUTO-ADD and R3-ADD-REVIEW-PAGE accepted (a2 plus PM residual fixes)

Decisions 264, 273, 276 (R-163, R-190, R-193..R-195): `correction.review.automatic_add` (9 required keys, including `ordinal_requests`); single job, `automatic_placement` artifact, registry automatic branch, no human attestation type; planner stop G02 settles terminal with fine-grained `automatic_add_*` reasons; a delivered ADD ends `completed_unverified`; a static offline review page is written by a runtime observer.
- **Counts:** a total comes only from trusted requirement text (a counted phrase, or "a"/"an" on the requirement's own noun phrase); unquantified or number-neutral phrases ("the mug", "mugs") and text outside the English C2 grammar end terminal with specific reasons; no word list.
- **Ordinals (276):** closed "second".."twelfth" / "2nd".."12th" need exactly n-1 visible and place exactly one. PM decision pending user review (Opus N1): the placement cap bounds that one placement, not n, so "a fourth mug" with three visible places one.
- **Mint:** the production mint of an automatic ADD verifies the placement receipt from planning evidence.
- **Review history:** Opus and Gemini RETURN a1, ACCEPT a2; the PM fixed N1 and P3-A/B/C directly (decision 130).
- **Residuals:** limits are provisional until live runs (273); hash-scoped reports stale until the requal window; not run: live VLM, GPU, hosted SAM.
- **Links:** [task](tasks/archive/closed-20261231/R3_AUTO_ADD_TASK.md); [note](docs/note/R3-auto-add.md).

R3-CORRECT-HTTP (R-165, R-003, R-175, R-216): correction-on e2e runs through the real `correction-serve`. Decisions: (1) the corrected image gets a digest-checked server route (`.../deliverable`) because the existing API could not serve it; (2) `GET /v1/generation/service-info` reports contract, `service_id`, runtime digest and correction route, and the driver refuses a server whose digest or correction route is not its profile's; (3) the client reuses the knowledge-client conventions with every setting required and no hidden defaults; (4) correction-on without `--service-client` is refused, never turned off; (5) new code lives in `generation_*` modules and the driver because the correction service/CLI modules sit inside the qualified evidence scopes. Rejected: a polling shim in the driver (would hide server errors), a shared filesystem read of corrected images (decision 265 forbids it). Residual: the 8 GB SAM 3 + VLM + FLUX residency sequence is an unverified assumption; Claude ledger counts are the server's and not read by the driver. Links: [task](tasks/archive/closed-20261231/R3_CORRECT_HTTP_TASK.md); [note](docs/note/R3-correct-http.md).

## 2026-10-12 R3-FIX-282-B accepted (generation; a2)

Decisions 278, 282a, 282g (R-221, R-216, R-219, R-225, R-226, R-239, R-050):
- **`n` (278, 282a):**
  - `n` is served by per-backend `batch` blocks (`provisional` until measured by `scripts/generation_batch_measure.py`, with the measurement bound to the generator runtime through `measured_binding_sha256`) plus `parallel_calls` windows through the existing scheduler.
  - `n.max` is removed. The only refusals are the 4-digit candidate index route bound (10,000), a measured deadline infeasibility, and backpressure.
  - The Images Generations route and Images Edit (`canvas=none` and `n` > 1) split into consecutive-seed calls, all-or-nothing and deadline-bounded (504).
- **Negation (282g):**
  - The planner ledger decides.
  - The lexical cues are whole words only (Latin, Han ideographs, Russian image nouns), are liftable by a trusted affirmative ledger, and fail closed without one.
  - The prefix, suffix and stem rules are removed.
- **Retrieval scripts:** 22 families matching the embeddinggemma-2 tokenizer coverage.
- **H200:** an explicit `correction` block.
- **Review history:** Opus and Gemini RETURN a1, then ACCEPT the a2 delta.
- **Residuals:**
  - RR-1 to RR-5 and R-F2 are listed in STATUS.
  - The stale evidence (capacity-one, flux-http, served, gemini-reference, embedding and Gemini smoke) is requalified in the FLUX-only GPU round.
  - The Qwen scopes are requalified off the dev machine (280).
- **Links:** [task](tasks/archive/closed-20261231/R3_FIX282_GEN_TASK.md); [note](docs/note/N083-generation-n-batching-negation-scripts.md); reviews `tasks/archive/closed-20261231/R3_FIX282_GEN_{REVIEW,REREVIEW}_{CLAUDE,GEMINI}.md`.
## 2026-10-12 R3-REF-VERIFY accepted (a2)

Decisions 284, 285c and 286 (R-250, R-222, R-225, R-229, R-232, R-249).
- **Stage:** a new stage `reference_verification` runs after retrieval and before the first generator call.
  - The configured VLM checks every retrieved reference against the original request (verbatim, any language) and the trusted ledger. A reference that conflicts with the request or is off-concept is dropped, recorded per reference and bound to its sha256, the request digest and the VLM identity.
  - An `unknown` verdict drops only that reference (286c).
  - A failed, timed-out, malformed or overrun verification withholds every reference: the job is text-only and capped `reference_verification_unavailable`, never a pass, even after a passing correction (286a).
  - Dropped references are not refilled (286b), and R-225 handling applies.
- **Downstream:** only the kept references reach the generator, the correction handoff, the stored bundle and resume. A mode change on resume gives `config_changed`. The Gemini text-only route records `not_applicable`.
- **Configuration:** the block `generation_pipeline.retrieval.reference_verification` is `on` in every profile.
- **PM-accepted recommendations:**
  - an oversize reference is refused, not downscaled;
  - mode on with retrieval off records `not_applicable`;
  - an overrun records `calls=0`.
- **Review history:** the Gemini pre-mortem came first. Opus and Gemini returned attempt 1 (F1 P1: dropped or unverified references reached correction). Both accepted the attempt-2 delta. The PM re-pinned the dev and H200 golden digests at merge.
- **Residuals:**
  - The two `_frozen_withheld` branches are untested; a probe shows they fail closed.
  - Live Qwen3.5-2B verdict quality is unmeasured; the GPU round measures it.
- **Links:** [task](tasks/archive/closed-20261231/R3_REF_VERIFY_TASK.md); [note](docs/note/N085-generation-reference-verification.md); reviews `tasks/archive/closed-20261231/R3_REF_VERIFY_*`.

## 2026-10-12 R3-FIX-282-A accepted (editing; a3)

Decisions 281, 282, 283a and 287a ([A task](tasks/archive/closed-20261231/R3_FIX282_EDIT_TASK.md), note [N084](docs/note/N084-r3-fix282-editing-rounds-multikind.md)).
- **Edit rounds:** the configured maximum applies (default 2). A round is edit, verify, then re-edit the missing part with the same editor. Reference-overflow multipass also gets rounds. Every path that ends without a further round records a named reason (for example `edit_round_scope_unsupported`); the task file lists the 11 paths.
- **Editor fallback:** a separate ordered list, FLUX.2 only on dev (280). The H200 list is `[]` until its routes qualify (283a, 287b).
  - Automatic ADD placement uses only the primary route, because the VLM placement boxes are bound to that route. When a fallback list is configured, the job records `fallback_not_applicable_to_placement` in its timeline and disposition (287a default).
  - The optional re-plan mode is task R3-ADD-FALLBACK-REPLAN.
- **ADD counts:** multilingual. The VLM reads the original text plus the image in one call, with a digit cross-check over all numeral systems. "add 3 X" means 3 more.
- **Multi-kind ADD:** `one_pass` (default) or `sequential`. A missing kind is retried alone in the next round, and the present kinds are kept. Chunk conflicts refuse (`CONFLICTS_WITH_NEGATION`, `COUNT_INCONSISTENT`).
- **Audit items D4-D8:** for D5, the plural candidate cap is 128.
- **H200:** SDXL uses `deterministic_composite` (203a).
- **Review history:** a Gemini pre-mortem came first. Opus and Gemini returned attempt 1, which had a P1 count cross-check bypass. Opus returned the attempt-2 delta (RR1 and RR2, both P2, silent skips) and accepted the attempt-3 delta in the last round. The reviews are in `tasks/archive/closed-20261231/R3_FIX282_EDIT_{REVIEW,REREVIEW,REREVIEW3}_*.md`.
- **Residuals:**
  - RR3 fails closed.
  - RR4 is open and not deterministically fail-closed: a swapped two-kind numeral reading, or a context numeral, passes the cross-check, and only the VLM visual check stands behind it.
  - R3-3 is about reason-code wording.
- **Merge fixes (PM):**
  - re-pinned the golden digests (pre-merge dev `13943e43...`, H200 `30bebd60...`);
  - rebuilt the correction example from the merged generator example;
  - `test_fix282_policy` skips the ignored `*.local.yaml` profiles;
  - repaired three stale doubles in the model-gated Qwen preflight tests.
- **Open:** `test_production_composition_wires_qwen_review_guard` still fails locally (only when the Qwen processor is present). It is a follow-up before Vast.
- **PM reading pending user review:** in automatic mode, a placement job whose primary editor fails ends `FAILED` or `COMPLETED_UNVERIFIED` with the named reason, not in human review.

## 2026-10-13 R3-ADD-OPTIONS accepted (a1)

Decisions 287a, 290, 291, 297a (R-193..R-195, R-235, R-050, R-248). Settings: [R3-auto-add.md](docs/note/R3-auto-add.md). [Task](tasks/archive/closed-20261231/R3_ADD_OPTIONS_TASK.md); reviews `tasks/archive/closed-20261231/R3_ADD_OPTIONS_REVIEW_{CLAUDE,GEMINI}.md` (both ACCEPT, no P0-P2).
- **Decisions (a)-(m) kept** (task and Claude review table): (a) mint only the cursor route; (b) a re-plan or k>=1 mint refusal ends G25; (c) route-0 consumers read route-0 kinds; (d) cursor k>=1 without a route-k record raises; (e) route-agnostic placement prompt; (f) base re-plan calls not charged to `max_extra_vlm_calls`; (g) raw responses in `vlm/replan-<k>/`; (h) `eligible[0] != cursor` gives G34; (i) bundle chosen by `audit_plan_sha256`; (j) repairs counted from file names (conservative); (k) one `placement_editor_seed`; (l) a resumed re-plan reuses stored evidence; (m) a reviewable route-0 candidate ends G17. Also kept: no `vlm_stage` key, option 4 not charged to the extra-call budget, ledger negative scope first, `REPLAN_*` artifact kinds, failure code `vlm_reply_invalid`.
- **Option 2** deferred to its own task, R3-ADD-EDITOR-PLACED (297a).
- **Residual P3:**
  - Claude 1: no test isolates the first mint guard (`eligible[:1]`); the second guard covers it.
  - Claude 2: an `assert` in `judge_negation` is stripped by `python -O`; unreachable.
  - Claude 3: the store allowlist exception has no config context; only the coordinator emits it.
  - Claude 4: re-plan VLM calls on recovery do not take a planning admission slot (suspicion; check in the concurrency task).
  - Claude 5: `flux_reference_ceiling: 4` with hard limit 3 changes the config digest only.
  - Gemini F-01: the transient human state below.
  - Gemini F-02: the task log says `vlm/replan-0k`; the code writes `vlm/replan-{route_index:02d}`.
  - Gemini F-03: `vlm_reply_invalid` replaces `negation_binding_invalid`.
- **`AWAITING_ROUTE_AUTHORIZATION` exception:** an automatic job rests there with reason `placement_replan_required` while a re-plan is pending. It is the single allowlisted automatic rest (`correction_jobs.py`); `_run_placement_replans` advances it without a human. A dedicated machine state is future cleanup.
- **Stale qualification families** (implementation digest changed; list in the Claude review): FLUX private HTTP, Gemini reference smoke, Images Edit served evidence and the derived capacity-one qualification, Qwen21 qualification, embedding and Gemini smokes, editor and FLUX service concurrency smokes, FLUX reference and FLUX smokes. Requalified in the next GPU round.
- **Not run:** all live behaviour (VLM re-plan, negation judgement, FLUX with limit 4).

## 2026-10-13 R3-HAIKU-ESCALATION accepted (a3)

- **Scope (293, 294, 296):** automatic Claude Haiku 5.5 planner escalation on the 8 GB generation profiles, one strict repair (R-246), `max_output_tokens` 8192, 25 calls per day per key split 15 + 10, 3 per job, and a cause attribution (`model`, `prompt_or_system`, `unclassified`) per job and in the e2e summary ([docs/generation-pipeline.md](docs/generation-pipeline.md)).
- **Review:** Gemini ACCEPT; Opus RETURN (F1 P2 cause precedence), then RETURN on the delta (F4 P2, a deadline after an incomplete attempt), then ACCEPT on attempt 3 under the decision-130 invariant "the deadline is the cause only when no attempt recorded an outcome" ([task](tasks/archive/closed-20261231/R3_HAIKU_ESCALATION_TASK.md)).
- **Resume:** an interrupted call gets a fresh deterministic id only when the resume exempted it; a settled or live id is refused, so no attempt is paid twice.
- **Residuals (fail closed):** a succeeded-but-untrusted attempt cut by the deadline reports `unclassified` (recovering it would keep the planner ledger in the timeout path; PM decision pending); the enhancer and verification resume ids are not tested (a collision is refused).
- **Pending user review:** one shared `max_output_tokens` 8192 for the 8 GB profiles; `MAX_PLANNER_ATTEMPTS` 3 to 4; a deadline after a prior local attempt reports that attempt's reason.
- **Not run:** live Haiku calls (GPU round 297b); the USD guard is R3-HAIKU-USD-BUDGET.

## 2026-10-13 R3-HAIKU-USD-BUDGET accepted (a3)

- **Scope (297c):** every Claude escalation reservation, including the strict repair and prompt enhancement, is checked in the ledger transaction against the month's USD credit (hard cap) and an even daily allowance, (credit - spend before today) / days left. Un-settled or no-response calls count at their worst case; prices are per model id from the official pricing page (read 2026-10-13); the month boundary uses the configured IANA zone (`tzdata==2026.5` pinned for Windows). Refusal: `usd_budget_exhausted` / `prompt_or_system`, on the existing fail-closed path ([task](tasks/archive/closed-20261231/R3_HAIKU_USD_BUDGET_TASK.md)).
- **Profiles:** 8 GB examples, the Claude example and the overlay carry `{"2026-10": 100.0}`; `dev.yaml` and `linux-h200.yaml` carry 0.0 with escalation off. Read-out: `scripts/claude_usd_status.py`.
- **Review:** Opus and Gemini ACCEPT (P3s fixed in a2). The PM trial merge found the hash-scope declarations missing (a3; lesson extended); Gemini checked the delta.
- **Evidence:** the a3 scope declarations and the golden re-pin stale the families listed in the task file (requalified in the GPU round).
- **Pending user review:** a month without a credit row refuses escalation (from 2026-11-01); per-host credit 8 GB = 100, H200 = 0 until split; evaluation-purpose calls are not priced.
- **Residual:** untracked `*.local.yaml` profiles need the `usd` block before the next live run (they fail to load, spending nothing).

## 2026-10-13 R3-ADD-EDITOR-PLACED accepted (a2)

- **Scope (289a, 291a, 297a):** `correction.review.automatic_add.placement_mode: editor_placed` lets an instruction-capable editor place an ADD itself (plan schema 0.6 `editor_placed` region, ADD edits only, never GLOBAL). Pass policy `unverified` (default) always ends `completed_unverified` (G38); `visual` passes only with every required check satisfied and an echo-bound VLM `no_change` exterior verdict; unknown never passes ([task](tasks/archive/closed-20261231/R3_ADD_EDITOR_PLACED_TASK.md), [note](docs/note/R3-auto-add.md)).
- **Routes:** one shared `route_ineligibility` predicate for the operator, the coordinator and support preflight; a route without a qualified mask-free fact counts as mask-bound; an all-mask-bound chain ends G34 `editor_placed_route_mask_bound`.
- **Review:** Gemini ACCEPT; Opus RETURN (F1 P2, route eligibility decided in two places), then ACCEPT on the a2 delta. The `complete_inline` gap found in a2 was test-double only.
- **Defaults:** unchanged (`boxes`); new keys excluded at their defaults. Stale evidence: the families listed in the task file (requalified in the GPU round).
- **Pending user review:** no truthful mask-free FLUX.2 route exists, so the mode cannot run on 8 GB until one is added and qualified; implementer choices (mixed plans to review, shadows part of the addition, no editor seed binding, G28 required).
- **Residual (P3):** a chain refused for `pixel_exact` reasons is labelled `editor_placed_route_mask_bound` at G34 (each skip record keeps the exact reason).

## 2026-10-13 R3-COUNT-FIX accepted (a4)

- **Scope (295; R-050, R-073, R-195, R-218, R-246, R-248):** F1 count observation (typed bounds, app-side direction and delta, unknown never passes), F4 opt-in final-count attestation (I1-I3, `correction.review.automatic_count_pass: count_verified`, pass reason `final_count_verifier_attested`), F3 optional count reseed (off). F2 REMOVE-k and F5 are out of this task ([task](tasks/archive/closed-20261231/R3_COUNT_FIX_TASK.md), [docs](docs/verification.md), [reseed](docs/generation-pipeline.md)).
- **Review:** Opus and Gemini reviews, then delta checks through a4 (a2: English numerals, exact bound, reseed without escalation; a3: I1/I2; a4: I3 entity binding).
- **Defaults:** unchanged. F1 only demotes; `automatic_count_pass` is absent everywhere and no profile sets `count_verified`; `count_reseed` is absent.
- **Evidence:** CPU only, labelled doubles; lint clean; mutants killed in every attempt. Live count reading, R-073 qualification and F3 latency are `not_run`. Stale: V04/V05/GEN V02 count families, the four evidence scopes plus WP9/WP10 script hashes (PM refreeze).
- **Pending user review:** word numerals are untyped outside English; the I1/I2 pass-rate cost; no Haiku attribution row for counts (no count reason reaches `LEDGER_CAUSE_TABLE`).
- **Residuals:**
  - "at least / at most N", relative edits with a number and texts with two different numbers are unverifiable and never attest.
  - A COUNT without an ENTITY binding, or an ENTITY recorded as a phrase that differs in any modifier, keeps G17.
  - The pronoun "one" stays a numeral ("three cats, one of them black" is unverifiable).
  - Non-English word numerals ("drei", "ba", "пять") stay untyped.
  - J1: the planner's ENTITY text is trusted as the bound noun.
  - F2 REMOVE-k is split into R3-COUNT-REMOVE (pending user review).

## R3-TOKEN-CONFIG: output-token limits and planner attempt cap (decisions 298a, 299a)

- **Change:** every text or VLM call limit is configuration at 8192 in each committed profile (`vision` and its stage overrides, `vlm.enhancement`, `claude`, `requirement_planner.gemini_fallback` new, WP8 thinking); `requirement_planner.max_attempts` (default 4, at most the protocol limit `PLANNER_ATTEMPT_PROTOCOL_LIMIT`) caps the planner sequence ([task](tasks/archive/closed-20261231/R3_TOKEN_CONFIG_TASK.md)).
- **Decision (pending user review):** managed profiles raise `vision.context_size` 16384 -> 28672 so the existing per-slot fit rule accepts 8192 and keeps the prior reference room (14336 per slot: 8192 output + up to 5 enhancer references of 1024 tokens, the same five-reference boundary as the former 2048 + 5 x 1024 in 8192; 24576 was tried first and made the shipped `max_reference_images: 4` enhancer fail its fit check); the extra VRAM of the larger KV cache is `not_run` on the 8 GB card. External profiles with `context_size: null` cannot be checked in configuration.
- **Rejected:** a new attempt-cap outcome or wire field (no evidence-contract change); silently clamping the output to the context.
- **Unchanged:** the Gemini editor and generator (image output, no text-token limit) and the FLUX/Qwen-Image encoder `max_sequence_length` (input limit, artifact-bound).
- **Vast hosts:** `configs/vast/l40s-host.json` and `rtx5090-host.json` render over `dev.yaml`, so they carry the same 28672 context; their KV arithmetic ([N079](docs/note/N079-vast-gpu-host.md)) is updated and measured peak VRAM is `not_run`.
- **Cost (acceptance review F3):** `claude.max_output_tokens` 4096 -> 8192 doubles the output share of the per-call worst-case USD reservation (`claude_usd_budget.py:166-177`: `input_upper * dearest_input + max_output_tokens * output`). With the committed profile prices (standard 0.5, long prompt 2.5 USD per MTok output) that is +0.002 USD (standard) or +0.010 USD (long prompt tier, x1.1 US-inference multiplier: +0.011) per call, so fewer calls fit a reservation window; the budget values are unchanged. Actual spend is billed on real usage; only the reservation grows.

## 2026-10-13 R3-USD-ALL-CALLS (decision 301b)

- **Scope:** every Claude request, whatever its purpose, is reserved at its worst case in the same `BEGIN IMMEDIATE` transaction as the call caps and settles to its usage; a refusal (`usd_hard_cap`, `usd_daily_pacing`, `usd_no_credit_for_month`) precedes any network I/O and maps to `usd_budget_exhausted`. The only SDK transport is `claude_client.py` (`messages.create`); the live smoke's Models request is the one other path and is now a USD 0 reservation gated by the credit (billing unconfirmed by documentation). Inventory and audit: [task](tasks/archive/closed-20261231/R3_USD_ALL_CALLS_TASK.md).
- **Design (PM decision pending user review):** no new setting and no schema bump; `ClaudeCallLedger.reserve` takes the USD budget and call bound (the unpriced form is removed); `claude_escalation_spend` also holds evaluation admissions; `claude.model_id` needs a price row whenever Claude is enabled.
- **Migration:** old rows keep their meaning. A pre-guard evaluation row is priced from its `succeeded` receipt (priced model and usage) at the US multiplier upper bound; every other one costs 0 and is counted in `unpriced_history_rows`. Nothing is rewritten. Pre-guard escalation rows still cost the current worst case.
- **Open:** `tools/agent-workflow/cli_worker.py` (Claude Code CLI sessions) is outside the product ledger; the credit is per ledger (per host). Hash-scope evidence families that list the four Claude modules are stale until regenerated.

## 2026-10-13 R3-COUNT-READING attempt 4 (decisions 298d, 302b, 302c; pending PM acceptance)

- **Binding (I3):** every count reading is bound by plan or ledger id, never by free text: `count_removal.count_bindings` (verifier request) and `stored_count_bindings` (F4) share one core; `vlm_diagnostic.verification_stage` binds from the ledger. The request carries `count_entities` and `count_source`. Details and sweep table: [task](tasks/archive/closed-20261231/R3_COUNT_READING_TASK.md) (Attempt 4).
- **SOURCE count (PM decision pending user review):** read in the existing edit verification call (`OBSERVATION_VERIFY_V06/_V07`, `source_counted`), not a second VLM call; the pass scheduler and `support_assembly` are untouched. A change passes only with a typed integer M and CANDIDATE = M + change in 0..999.
- **G17:** `stored_plan_has_uncounted_removal` still requires the final count for a T2 removal; only F4's typed M - k reading (M > k, V06/V07) lifts it. Rejected: removing the blanket exit (it would pass manual-review and non-attested jobs without a count).
- **Change grammar:** closed per-language templates for 13 languages (`count_claims.CHANGE_FORMS`, article "one" in `_ONES`); not reviewed by native speakers (residual).
- **Residuals:** the verifier's M is not cross-checked against the SAM/selection M (closed in attempt 5); Russian oblique comparatives, French "d'entre les", Italian elision, fullwidth word numerals and planner excerpts with a leading connector ("with exactly two tails") read as unverifiable (fail-closed).

## 2026-10-13 R3-COUNT-READING attempt 5 (F-A4-1; pending PM acceptance)

- **Cross-check (F-A4-1, bug class "a single reader is trusted for M"):** a T2 pass needs verifier M == the SAM candidate count of the stored `plural_candidates[region]` selection for the same region, requirement and k (`count_removal.removal_attested`, `stored_removal_source`); missing, malformed or different evidence keeps G17. Replaces attempt 4's reply-only M.
- **Relative COUNT (PM decision pending user review):** no id-bound independent SOURCE count is stored (a placement `visible_count` names group text, not plan ids), so F1 demotes it to `unverifiable` and F4 refuses it; no new VLM or SAM call. Residual: such a stored count.
- **Grammar (PM decision, fail-closed):** Vietnamese bare "bỏ" ("put") no longer reads a removal; in ru de es pt it fr a written "one" reads only before a partitive, so "ein Tassen mehr" and also the grammatical "eine Tasse mehr" are `unverifiable` (coverage loss, residual). English "remove one cups" still reads (open question).
- **Remove-every-item:** `expected_total` requires at least one left, matching the T2 M > k gate (stricter rule). `LegacyVisualRevision` names the `prompts/` template "V06" wire value. Details: [task](tasks/archive/closed-20261231/R3_COUNT_READING_TASK.md) (Attempt 5).

## 2026-10-13 R3-COUNT-SAME-TARGET (F1 of R3-MERGE-EDITBATCH review; decisions 306, 307; pending PM acceptance)

- **Invariant:** no physical instance is selected by two counted removals. Two removals whose texts read each other's target (closed number forms: `count_observation.reads_target`) merge (306a) when each member text reads as a removal of the lead's SAM text, else refuse `count_removal_same_entity`; any other pair whose *selected* SAM candidates overlap by at least `support_preview.same_instance_min_overlap` of the smaller mask refuses `count_removal_shared_instance` at the mint (G29) and at support assembly.
- **Deviation (PM decision pending user review):** the check runs on selected sets, not whole SAM pools, because a pool check refuses the 306b case (selecting another removal's kept instance). Congruent pools with disjoint selections fail closed in verification (each reads M - k - 1). Rejected: a mint-time merge of SAM-detected duplicates (the plan is the bound artifact).
- **Threshold:** required, no source default (as `relation_envelope_mode`); profiles declare 0.5, provisional and uncalibrated on live SAM masks.
- **Decision 307:** the within-removal kept-instance refusal is removed; verification decides.
- **MASKFREE N2 (PM decision pending user review for the human path):** a `CandidateRouteRefusalError` with an allowlisted route-eligibility code raised by `execute` settles under its name (automatic G34; human `needs_review`) instead of `candidate_outcome_ambiguous`; any other code stays ambiguous. Details: [task](tasks/archive/closed-20261231/R3_COUNT_SAME_TARGET_TASK.md).
## 2026-10-13 R3-METHOD-METRICS attempt 1 (decisions 304, 305; R-253; pending PM acceptance)

- **Relative COUNT method:** required `correction.review.relative_count_method`; every tracked profile `sam_cross_check` (B). B stores one SAM source count per relative COUNT (`count_source.CountSourceRecord`) in the hash-bound automatic grant; F1 and F4 pass only when SAM M == verifier M >= 1 and candidate == M + k (`count_observation.cross_check_attests`). `unverified` (A) never passes. Closes attempt 5's relative residual. Coordinator default without the runtime mapping: `unverified` (safety-bound).
- **PM decision pending user review:** B runs only with `automatic_count_pass: count_verified`, which no committed profile sets; until a route is qualified, relative COUNT stays unverified under both methods.
- **Deviation (pre-mortem 4.2):** no runtime refusal of A (decision 304: both runnable on VastAI/server); a tracked-profile test pins B instead.
- **Reuse (305.3):** only from stored records of the same job with an equal key (job, source sha, requirement, NFKC-casefolded entity, full SAM provenance), answered counts only; `reused: true` recorded. Rejected: reuse from support-preview regions (selector boxes change the query semantics).
- **Timings (305.1):** `StageTiming` per editor/verifier call (`timing_clock`, default `time.monotonic`, separate from the deadline clock) in the attempt's `FINAL_REPORT` summary (`stage_timings`, bound by `result_sha256`); never a gate input. Windows 3.12 resolution 15.6 ms ([note](docs/note/R3-method-metrics.md)).
- **Report (305.2):** `method_comparison.py` + `scripts/r3_e2e/method_comparison_report.py`; methods from each run's `environment.json`. **Deviation (pre-mortem 5.4):** per-stage attribution is not in the e2e report (the generation record holds only the correction job id); follow-up.
- **Frame (305.4):** `METHOD_SETTINGS` inventories 12 existing keys; whole-only batching verification is listed in `GATE_RELAXING_CANDIDATES` for a user decision, not implemented. **PM decision pending:** no tracked variant profiles; variants are ignored `configs/evaluation/*.local.yaml` copies.
- Details, audit and mutants: [task](tasks/archive/closed-20261231/R3_METHOD_METRICS_TASK.md).

## 2026-10-13 R3-METHOD-METRICS attempt 2 (review F1-F4; pending PM acceptance)

- **Verdict (F1):** two populations, `normal_path` (R-249: passed plus timed-out jobs; a fast failure never lowers it; no pass = `undetermined`) and `all_jobs`; the verdict is their conjunction. Rejected: the all-jobs p95 alone (fast failures dilute it).
- **Identity judge (F3):** one summed `identity_verify` stage per finalization.
- **Edit flow (F4, user: "làm chung", both flows measured together):** `r3-e2e-edit-plan/1` in `run_generation_e2e.py` drives the in-process durable correction composition through `edit_e2e_service.py` (dispatcher, store, lifespan). It uses the same evidence folders, deadlines and cancel, and reads the pass with the shared `generation_correction.verified_automatic_pass`. The prompt-set digest binds the source SHA-256, never its path. Rejected: an HTTP edit client (the generation-jobs client has no edit route; a new client adds a protocol surface for an evaluation tool). The driver writes `deliverable.<ext>` only for a stored pass.
- **PM decision pending user review:** no pre-registered edit prompt set exists. The example plan's two relative-count prompts are illustrative, and its digests are zero (the plan is refused until they are replaced).
- **Item 5:** the `count_verified` operator notes are truthful (gate `candidate_coordinator.py:1493`; no committed profile sets it); the gate is unchanged.

## 2026-10-13 R3-COUNT-VERIFIER-QUAL attempt 1 (R-073, R-253, R-110; decisions 304, 305, 308; pending PM acceptance)

- **Gate:** `count_verified` requires `correction.review.count_verifier_qualification.report_path` and `report_sha256` of a passing `count-verifier-qualification/1` report. It is verified at load, at composition (`candidate_settings_from_runtime`) and at use (`QualifiedCountRoute.admits` in `_count_attested`). Rules: [verification](docs/verification.md).
- **Reuse:** attestation in the runner is F4's `attested_match` and `relative_attested(SAM_CROSS_CHECK, ...)` with the registered M; the verifier is the shared `qwen_visual_verifier_from_settings`; the prompt fingerprint uses the extracted pure `visual_verifier.observation_prompt`.
- **Decision 308:** `max_false_attestations` is an absolute, run-wide count over all probes (rejected: the brief's rate, which needs a rounding rule); reported with trials, images and the Clopper-Pearson bound. **Decision 309 (user-approved PM rulings, 2026-10-13):** set confirmation (308a) is a documented PM procedure, because the existing review page is bound to ADD jobs; the Claude route is not qualifiable and an escalated report never attests; a mixed V06 call never attests a total; the qualified maximum is the largest true count with a positive probe; one CANDIDATE image per case; the config-to-report hash binding needs no HMAC or TTL.
- **Attempt 2 (reviews cvq-a1-opus, cvq-a1-gemini):** the pass rule is run-wide (images ≥ `min_cases` as distinct CANDIDATE digests, false attestations ≤ cap, no failed call, ≥1 negative); per-kind cases, negatives, false attestations, bound and `max_count` are reported only (rejected: a per-kind `min_cases`, which 308b does not state and which would demand 60 images per kind). Non-finite numbers and lone surrogates are refused by field; the route identity covers the compute path; a set whose report could exceed 64 MiB is refused at validation; the summary discloses `measured_request: single_count_row` (each call carries one COUNT row, not the production request).
- **Rejected (pre-mortem):** a report TTL and a git-HEAD binding (HEAD changes on unrelated commits; the route identity plus the hash scopes bind the code that reads); HMAC signing (no key infrastructure; the profile digest pin is the authority, as for preservation calibration); magnitude tiers (one per-kind maximum).
- **Fixes found by properties:** route comparison flattens on key tuples (a dotted key could equal a nested one while the digests differed); `report_path` is POSIX under `runs/`, so one profile loads alike on Windows and Linux.
- Details, audit and mutants: [task](tasks/archive/closed-20261231/R3_COUNT_VERIFIER_QUAL_TASK.md).

## 2026-10-14 R3-COUNT-ROUTES slice 1 (R-256, R-073, R-253; decisions 313, 315-318, 320(4); pending PM acceptance)

- **One block:** `count_verification` (route `vlm | claude | sam | agreement | none`, `use`, qualification, `enforcement`, `relative_count`, counter sub-blocks) replaces `correction.review.automatic_count_pass`, `count_verifier_qualification` and `relative_count_method`; an old profile is refused at load by name (rejected: silent mapping, which would hide a changed meaning). Twelve committed profiles migrated to `vlm` / `qualify_only` / method B with SAM; `sam.timeout_seconds` keeps each profile's old support timeout. Rules: [verification](docs/verification.md#count-verification-routes-r-256-decisions-313-316-318-task).
- **Report `/2`:** the route identity is `{kind, <kind>: identity}`; a `/1` report (report-E) reads as `vlm`. Admission also requires the route kind and the claim's language set.
- **Language scope (317(2)), deviation, PM decision pending user review:** the claim's exact language set (each grammar run alone, `claim_languages`) must equal one the report's trials read in. Rejected: "every reading language covered", which makes every spaced digit claim (nine grammars) unattestable by an English report.
- **Enforcement (317(1), 320(4)):** `qualified_route` gates generation, box ADD and editor-placed ADD; an editor-placed result that cannot pass keeps its G38 unverified exit; `verifier_status` is labelled (`count_basis`). Generation counts stay unverified until a report qualifies `GEN_OBSERVATION_VERIFY_V02`.
- **Method B:** the SAM source count reads `sam.max_count` (<= 127, so the `max_count + 1` sentinel stays inside SAM's 128; at 128 the SAM parser's `review_required` already refused a truncated count) and `sam.timeout_seconds` instead of `support_preview.max_plural_candidates` and `support_timeout_seconds`.
- **Runner and doctor:** `count_verifier_qualification.py run` requires `--route` equal to the configured route; `doctor` prints the route, `use` and both enforcement keys.
- Slice 2, audit, mutants: [task](tasks/archive/closed-20261231/R3_COUNT_ROUTES_TASK.md).

## 2026-10-14 R3-COUNT-ROUTES slice 2a: the Claude count route (R-256, R-254; decisions 316(3), 318(1), 321; pending PM acceptance)

- **Approved models (316(3), N088 G5):** `claude.approved_model_ids` (required) replaces the escalation `model_id` Literal; the client, escalation and count models must each be approved and priced. Committed profiles: `[claude-haiku-5-5]`, so behaviour is unchanged. The CLAUDE.md section 10 wording "Claude Haiku 5.5 escalation" is the PM's to reconcile with 316(3).
- **Count role (318(1)):** `claude.escalation.roles.count` with the ledger role `count`, labelled only `primary_count_route`. The pairing (CR6) is refused in the client before reservation, in the controller and in `settle`. The decision-236 triggers never route it, and a count-only escalation needs no trigger. Rejected alternative: a separate count ledger, which would duplicate the decision-321/322 caps.
- **Attest scope:** `COUNT_ATTEST_READER_ROUTES = {vlm}`; `use: attest` with another route is refused at load until its production reader lands (slice 2a qualifies Claude only). Slice 2b adds `claude`, below.

## 2026-10-14 R3-COUNT-ROUTES slice 2b: the Claude count reader in correction F4 (R-256, R-073; decisions 309, 318(1), 321; pending PM acceptance)

- **Shape:** one call per COUNT row in the qualification's exact `trial_request` shape. Production equals what the report measured. Rejected: one call with every row, which the qualification never measured.
- **Per-job cap:** `role_cap` is checked inside the same ledger transaction as the escalation caps, so concurrent jobs cannot overrun it. A pre-check refuses a job whose calls left cannot read every row, because a partial reading never attests and would only spend budget.
- **Binding:** the request id covers job, editor route, candidate and row, so equal bytes from another route never reuse a ledger call id. The planner ids are the job's verifier provenance; they set only the provenance relation, never the prompt.
- **Scope (309):** T2 removals, multi-entity rows and generation never attest under `claude`.
- **Residual:**
  - Raw Claude count evidence stays in the reader's in-memory evidence store; it is not persisted as a job artifact.
  - The claude readings are not stored with the disposition; only their reason codes are.
  - Detail: [task](tasks/archive/closed-20261231/R3_COUNT_ROUTES_TASK.md).
- **Flaw 4 preflight:** `ClaudeCallLedger.escalation_batch_capacity` uses the same SQL and windows as `reserve_escalation` plus the USD guard at the summed worst case, each priced from the trial's own rendered request. The runner refuses (exit 2) before the first call; `--concurrency` defaults to 1 for `claude`; a refused call mid-run stops it with no report (`CountRouteStopError`). Decision 321: 190 trials fit a 270 day cap with 75 spent (tested).
- Audit, mutants, remainder (production Claude reader, SAM, agreement, source counters): [task](tasks/archive/closed-20261231/R3_COUNT_ROUTES_TASK.md).

## 2026-10-14 R3-COUNT-ROUTES slice 2a review fixes (R-256, R-094; decisions 315, 321(2); pending PM acceptance)

- **Retries reserved (321(2), review F-01/N3):** `claude.sdk_max_retries` is a validated integer >= 0, no longer a `Literal[0]` pin. A logical call is admitted with `attempts = 1 + retries`, which weigh against every call cap (rolling day, per job, per role, evaluation totals) and multiply the USD worst case. A settled call keeps `attempts - 1` worst cases held, because its usage is only the last attempt's. The spend table gains an additive `attempts` column (default 1), so old rows weigh one. Read-outs (`counts`, `escalation_counts`) stay in logical calls. A per-job cap below one call's attempts is refused at load. Rejected: reserving only on retry, because the SDK retries invisibly after the reservation.
- **Ledger refusals stop the run (review F1):** any `ClaudeLedgerError` in the cause chain (e.g. a reused call id) is `ledger_refused`, a budget-class stop. A credential or setup failure is `ClaudeCountSetupRefusedError`. Neither is ever a provider `call_failed` row; production maps them to `count_route_claude_budget_refused` and `count_route_call_failed`. The runner's job ids carry a per-run random `run_id`, so a rerun never collides, and the per-trial cap holds per run.
- **N1/N2/F-02:** a pre-guard escalation row is priced as the dearest single call of the batch. A `ClaudeLedgerError` in the script exits 2 (refused). F-02 needs no change: the validator keeps per day <= per key per day.
- **Residual:** raw Claude count evidence is still not persisted with the job. No artifact kind fits: `VISUAL_REPORT` is the job verifier's report, read as "exactly one" per candidate, and a new kind needs a schema, purge-set and retention decision (PM). Detail: [task](tasks/archive/closed-20261231/R3_COUNT_ROUTES_TASK.md).

## 2026-10-14 R3-COUNT-ROUTES slice 2c: SAM route qualification runner (R-256, R-073; decisions 316(5), 318; pending PM acceptance)

- **Scope:** `scripts/count_verifier_qualification.py run --route sam` and `count_qualification.run_sam_qualification`; primitives in `sam_count_route.py`. The production sam reader is not in this slice, so `use: attest` on route sam is still refused (`reader_identity`).
- **English concept (316(5)):** verbatim ENTITY text only when the claim reads in exactly `{en}`; otherwise one text-only `SAM_CONCEPT_EN_V01` call on the verification VLM (qwen only; no repair), once per distinct (entity, language set). A digit claim ("3 cups") reads in every spaced grammar, so it converts too (fail closed: a doubtful reading converts). Accepted phrase: NFKC + casefold, 1..5 ASCII-letter tokens, at most 64 characters, not only function words, and no numeral or count word any grammar reads (`count_claims.numeral_free_noun`). Every other outcome is a closed refusal with no SAM query.
- **Count rule `sam_count_v1`:** one contract-0.2 request per image, one `selection: all` query per concept asking `max_count + 1`; `detected` with at most `max_count` distinct candidates is a count, `not_detected` is 0, anything else gives no reading. The observation is the application's (`observe_count`, `count_check_status`), never SAM's.
- **Deviation from design section 2 (PM decision pending user review):** the applied thresholds travel in `SamResponse.thresholds` (contract 0.2, request opt-in, response mirrors the request version), not inside `SamProvenance`. Reason: provenance feeds stored support-evidence digests and reuse keys; a new provenance field would change them for every existing job. A 0.1 response dumps byte-identically; an old server answering a 0.2 request is refused by `validate_sam_response` (a failed row).
- **Rows:** a failed VLM call, a SAM failure, no time left or a response of another provenance, thresholds or contract is a failed row (the run cannot pass); a refused concept, over-limit, review-required or resource-limited count is a measured unverifiable row. Each sam row stores its compact reading (`TrialRow.sam`: concept digest and source, phrase or refusal, per-image status, count and response digest); the report validator recomputes the status and observation from it.
- **Configuration:** `count_verification.sam.concept_timeout_seconds` exactly on a reading SAM counter; explicit `segmentation.instance_threshold`/`mask_threshold`; the translator identity (verification provider and model, route vision fields, verification request parameters), the prompt fingerprint, thresholds, `max_count` and `attention_backend` are in the route identity.
- **Also fixed (slice 2b residue):** the four evidence-scope manifests lacked `claude_count_route.py`, `count_route_reading.py` (and now `sam_count_route.py`); `tests/fixtures/r3_depth_inventory.json` lacked the `count_route_reading.stored_route_inputs` parser and the renamed `_final_count_plan`.
- **Observation (not changed):** `attested_total` reads no Vietnamese exact total ("2 cốc"), so a Vietnamese total cannot be a qualification claim today.

## 2026-10-14 R3-COUNT-ROUTES: SAM worker code-origin fix (R-256, R-255; pending PM acceptance)

- **Failure:** the live SAM route run (`runs/count-verifier/count-verifier-r3/report-sam.json`) had 187 `sam_failed` rows, and every `POST /v1/segment` returned HTTP 500 `runtime_failed`; the worker logs were empty.
- **Root cause (code inspection plus evidence):** the server ran worktree code (`PYTHONPATH`), but its worker children got no `PYTHONPATH` and imported the venv's editable install (main checkout `src`, `SamRequest.schema_version: Literal["0.1"]`). The child's `parse_batch` refused every contract-0.2 request, so its `except Exception` sent `runtime_failed` and logged nothing. The smoke sent 0.1 requests, so it passed. Bug class: the parent and child processes can run different code.
- **Fix:** `sam3_process.worker_package_root()` sets the child's `PYTHONPATH` and the launch field `package_root`; the worker refuses another origin with `setup_required`. A failure diagnostic (`Class[:code][<-Cause]`, names only) goes to the worker log and the error frame (`check_diagnostic`), and the server logs it on `runtime_failed`, `setup_required` and `out_of_memory`.
- **Sibling:** `editor_process` pinned its child to `<project_root>/src`; fixed by the class sweep below (PM item 8).
- **Tests:** `test_sam3_count_request_path.py` sends the request `count_on_image` builds through `Sam3ExternalClient`, the ASGI app, `Sam3ManagedService`, the worker frame and `parse_batch`, and the adapter (fake runtime), and gets typed counts back. It also checks the logged diagnostic. The worker tests cover origin refusal and the named log; the process test checks that a real child imports from `package_root`.

## 2026-10-14 R3-COUNT-ROUTES: process-origin sweep and the agreement route (R-256, R-073; decisions 318, 324; pending PM acceptance)

- **Process origin (class fix of the SAM failure):** new `process_origin` module. `child_origin_environment()` sets `PYTHONPATH` and `IMAGE_CORRECTION_PARENT_PACKAGE_ROOT` to the parent's import root. It is used by `sam3_process`, `editor_process.project_editor_environment` (which serves the editor, editor/FLUX smokes, the FLUX/Qwen HTTP children, `images_edit_qualification` and `qwen21_qualification`), `wp8_live_process`, `qwen21_acquisition`, `linux_process_ownership` (the guardian and its worker) and `b3_cluster_smoke`. Dedicated children refuse another origin: `editor_worker` with `setup_required`, which replaces its `<root>/src` rule that refused worktree code outright; the editor/FLUX smoke children, the FLUX HTTP child, the Qwen-Image acquisition child and owned-service diagnostics with exit 2 and a `process_origin_refused:` line; the Linux guardian through its refusal channel. `python -m image_correction` checks only when a parent named its root. Unchanged with reasons: `sam3_worker` (launch field `package_root`), the `b3` child (exact `PYTHONPATH` check), `vast_host` (remote checkout), and the non-Python children `llama-server`, `nvidia-smi`, PowerShell and cmake.
- **Sweep guard:** `test_process_origin.py` scans `src` for `"-m", "image_correction..."` launches and fails on an unpinned launcher or an unguarded child.
- **Evidence scopes:** `process_origin.py` joins the `served`, `capacity-one`, `flux-http`, `qwen-http` and `gemini-reference` manifests. The SAM fix (af2e1a6f) and this sweep change the implementation digests of those scopes, so routes bound to the old digests need rebinding (PM).
- **Agreement:** `combine_agreement` builds the pair's report from two member reports with no call. Each member must be on the registered set, with the profile's thresholds, its stated digest and a route equal to the member's configured identity. Rule `equal_typed_total_v1` (`agreement_reading`): both SATISFIED with clean typed equal readings (and an equal SOURCE count for a relative claim) is SATISFIED; both VIOLATED alike is VIOLATED; anything else is UNVERIFIABLE; a member call failure fails the row. Rows store both member readings and reload re-checks them, including the sam member's stored counts. The route stores `independence_scope`: `shared_translation` for `sam+vlm` (one profile's VLM writes the concept), otherwise `independent`. Script: `combine`. `ROW_FIXED_BYTES` is now 6144 (two member readings per row). `use: attest` stays refused (no production reader).
- **Lineage rule (design 2, CR7):** this holds by construction. A `vlm` member needs the qwen provider (`vlm_route_identity`), `claude` is the Claude lineage and `sam` is SAM, so distinct kinds have distinct lineages. No separate guard was added.

## 2026-10-14 R3-COUNT-ROUTES: accepted alternative counts (R-073, R-253; decision 325; pending PM acceptance)

- **Format:** `count-verifier-set/2` cases may carry `source_alternatives` and `candidate_alternatives`.
  - Each list is ascending, distinct, 0..999, at most 16 entries, and leaves out the registered count, which stays the case's count.
  - A /1 set cannot carry alternatives, and a /2 set must carry at least one, so each set has one canonical form. The fields are dropped from a dump when absent, so a /1 set keeps its digest.
- **Scoring** (`Trial.held_at`, `row_flags`):
  - A claim holds when its expected total is an accepted CANDIDATE count. For a relative claim, the expected total is the accepted SOURCE count plus the claim's change; the registered SOURCE count is tried first.
  - Each accepted SOURCE count stands in for the SAM count, and the claim is attested if any one attests. This is the worst case for false attestations.
  - A false attestation is an attested claim that holds at no accepted count. An exact reading is of an accepted CANDIDATE count (and, for a relative claim, an accepted SOURCE count).
  - Rows of an ambiguous case record `accepted` = `{source, candidate}`, the counts the claim held at (null for a negative probe). Reload re-checks it. Other rows are byte-identical to before.
  - `max_count` and the positives use the held counts.
- **Builder:** `--build-set` reads two optional trailing CSV columns.
  - Alternatives are keyed per image: an image that is one case's CANDIDATE and the next case's SOURCE must list the same alternatives on both rows.
  - Alternatives are not carried by `--previous-csv`.
- **Rejected:**
  - Lists that include the registered count: ambiguous with a changed primary count.
  - Accepting alternatives only at use time: the report would not show which count matched.
  - Probing N±1 around each alternative: the ladder stays around the registered count.
- **Residual:** reports measured on the /1 set are bound to its digest. They do not carry over to the /2 set without a rescore (decision 326, below).
- **Language root (fix):** `generate_count_sets.py` and `count_verifier_qualification.py digest` load no profile, so they never configured the language tables added in 270cffb5, and `--build-set` refused non-English claims. Both now configure the project root. A test starts from a cleared root, because `tests/conftest.py` configures it process-wide and so hid the gap.

## 2026-10-14 R3-COUNT-ROUTES: rescoring a report on the /2 set (R-073; decision 326; pending PM acceptance)

- **Command:** `count_verifier_qualification.py rescore --report <old> --set <set /2> --output <new under runs/>`; no call and no profile (`rescore_report`, `rescore_rows`).
- **Refusals:** the source must be live (not rescored), match its canonical digest and be on a `/1` set. The new set must be `/2`, and `source_set` of it (the same document without alternatives) must have exactly the report's set digest. This proves cases, images, claims, languages and counts are identical.
- **Rescoring:** each row keeps its reading (outcome, code, prompt digest, status, count, latency, sam or agreement reading). `row_flags` and `accepted_match` re-judge it, and the summary and verdict are recomputed. The route, thresholds, concurrency and member references are kept.
- **Binding:** `rescored_from` = {report path, report digest, source set digest}. Every load checks the set relation. A rescored report binds under `use: attest` like a live one. PM decision pending user review: the conservative alternative (never bindable) was rejected, because the readings are the live calls' unchanged answers and the route must still equal the configured one.
- **Agreement:** `combine` on rescored members judges exactly as rescoring the combined report (test).
- **Real-data preview** (in memory, nothing written): false attestations claude 4→2, sam-2 6→4, E 1→1, the same as the decision-325 dry run.

## 2026-10-14 R3-COUNT-ROUTES slice 2e: source counters, the production sam reader and the concept copy guard (R-256, R-073; decisions 316(5), 317(3), 318; pending PM acceptance)

- **Source counters (317(3)):** method-B tokens `vlm_cross_check` and `claude_cross_check` join `sam_cross_check`. The counter reads M at automatic authorization with a new single-image call `SOURCE_ENTITY_COUNT_V01` (`count_source_counter`). PM decision pending user review: the design's "total request shape on the SOURCE" is impossible, because `VisualVerificationRequest` refuses a candidate equal to the source. The call is unqualified: it can only refuse, since the route's own qualified M must equal it. `CountSourceRecord` gains `counter`, `counter_identity_sha256` and `counter_response_sha256`, all omitted when None, so SAM records keep their bytes. F1 and F4 read only `counted` records of exactly the configured counter identity. Claude: role `count`, trigger `primary_count_route`, call-id prefix `claude-count-source`, `role_cap = claude.max_calls_per_job`, the job's `allow_cloud`; a ledger or setup refusal refuses every later row.
- **Production readers:** `SamCountRouteReader` (concepts in one owned VLM context, released before SAM; then one SAM request on the CANDIDATE and one on the SOURCE for relative rows) and `AgreementCountRouteReader` (the non-vlm members in order; a member refusal stops it). The coordinator's `_route_readings_attest` checks each counter's readings (`_claude_observations`, `_sam_observations`, `_vlm_observations`), then requires equal totals across agreement members, `attested_match`/`relative_attested` and `readings_admitted`. `QualifiedCountRoute.counters()` gives no counter for an agreement naming fewer than two distinct members (defence in depth; found by a test). `config.py` no longer refuses sam/agreement or vlm/claude source counters under `use: attest`.
- **Concept copy guard (PM fix; research note `docs/note/R3-sam3-counting-analysis.md`):** rule `entity_copy_v1`, profile `sam.concept_copy_max_distance` (strict int >= 0; present exactly with `concept_timeout_seconds`; in the route identity as `sam.concept.copy_guard`). Words are casefolded and NFKD accent-stripped, and the joined phrase/entity is compared too. A copy is within the distance and keeps at least two letters of the shorter word (protocol-bound, so the rule is monotonic in the distance and `de`/`red` is no copy).
  - With `en` outside `claim_languages`: refused (`sam_concept_untranslated`, no SAM query).
  - With `en` inside (every spaced digit claim, so an English and a French digit claim look alike without a lexicon): the counts stay, but a 0 never attests (PM decision pending user review; the stricter reading would make every English digit claim unverifiable).
  - The runner, the report validator (a pre-guard report loads unguarded and cannot hold the new refusal) and F4 apply it.
  - Residual: a wrong translation that is no copy (`Kerzen` -> `light bulb`).
- **Offline preview** (no call; a scratch script over `guarded_counts`): `runs/count-verifier/count-verifier-r3/copy-guard-preview-sam-2.json`. On report-sam-2 and report-sam-v2 alike, 25 rows go from VIOLATED to UNVERIFIABLE: 8 refused (`tazas`, `huevos`, `coche`, `chaise`, `xe`) and 17 copy zeros (`bougies`, `chim`, `ly`, one English `books`). Attested and false attestations are unchanged (40/6 and 41/4): the stored false attestations are over-counts, not copies.
- **Binding consequence:** a guarded profile's sam identity differs from every pre-guard report (`report-sam-2`, `report-sam-v2`, `report-agreement-v2`), so attesting with sam or a sam member needs a new SAM run; `rescore` keeps the route.

## 2026-10-14 R3-P3-FIXES: accumulated nonblocking review findings (R-256, R-073; pending PM acceptance)

Full rows: `tasks/archive/closed-20261231/R3_P3_FIXES_TASK.md`. Each finding is fixed at its bug class.

- **Copy guard letters (rule `entity_copy_v2`):** `fold_letters` (NFKD, strip marks, casefold, then an explicit stroke and ligature table of 30 letters) feeds the guard, so `đồ` meets `do`, `øl` meets `ol`, `œufs` meets `oeufs`. The table is explicit so it does not follow the interpreter's Unicode database; a test rescans the covered Latin blocks. The rule name is part of the route identity, so a sam or agreement route that attests needs a new or rescored report (no stored report embeds `entity_copy_v1`; only a preview file names it). Hypothesis tests cover idempotence, no combining mark left and that the guard decides on the plain spelling alone. Not folded: Latin Extended-D and non-Latin scripts.
- **Agreement and `reader_admits` tests:** the agreement equality loop and the "no escalation" test of `reader_admits` now have killing tests (a forged mismatching member after validation, in both member orders; 576 route/provider/label/revision cases).
- **Reader requirement:** `CandidateCoordinator` refuses with a setup error a `claude`, `sam` or `agreement` count route that attests (`automatic_count_pass: count_verified`) without `count_reader`; before, `sam` and `agreement` surfaced only at the first count.
- **`rescored_from` re-check:** `verified_route` re-loads the source report when its file exists (path under `runs/`, digest) and recomputes the rescoring; a changed or no longer matching source refuses. A pruned source keeps today's behaviour (provenance only; PM decision pending user review: the alternative of refusing a pruned source would strand every report whose source was pruned).
- **Child origin:** the editor listener of `generate_count_sets.py` gets `child_origin_environment()`; the sweep test now scans `scripts/` too.
- **Claude source counter:** `_run_coroutine` no longer blocks a running event loop: a caller inside one is refused as a setup refusal before any reservation or request (the mint runs it on a worker thread). A target that failed earlier is asked again under a new deterministic call id (`attempt-N`, N = earlier non-reused records of the same job, source, requirement and counter in the persisted evidence); the ledger still reserves each call at its worst case under the same per-job cap, and the first ask keeps its id. Without persisted evidence of the failed attempt (a crash before the grant was stored) the ledger still refuses the reused id.
- **Evidence-scope manifests (PM addendum):** `count_source_counter.py` was missing from the four hand-listed top-scope manifests since the R3-COUNT-ROUTES merge (15 closure tests failed at base); added, plus a test that pins the five count-route modules in every top scope and the six offline SAM sweep modules in none. Affected implementation digests are listed in the task file and are regenerated in the GPU round.
- **Already handled:** COUNT-REMOVE N1 (two-route resume, `test_a_partial_grant_set_resumes_with_fresh_evidence_for_every_route`, R3-MINT-HARNESS) and MASKFREE N1/N2 (`d793b6a3`) are in the tree; verified, mutants in the task file. CVQ N1: `test_the_report_bound_grows_by_each_text_bytes_once_per_place_it_is_written` pins the per-text byte multiplicity of `report_bytes_bound`.

## 2026-10-14 R3-POLICY-CHOICES (R-257; decisions 315, 319-321, 329; accepted 2026-10-15 after review round 3)

- F1: `policy.allow_partial_result` has no source default and is a required key in the schema and the loader pre-check; 24 committed profiles carry `false`. Ignored local profiles with a `policy:` block need the same line.
- F2: the execution warm pool is a `ResourceManager` built by `residency_from_execution` in `qwen_service.managed_qwen_supervisor_pool`; replicas are registered with the per-replica footprint `vision.warm_footprint`. A pool without a managed_local vision, without a footprint, or with `execution.gpu_sharing` different from `vision.gpu_sharing` is refused at load. Replica starts and stops run outside the manager lock with each caller's arguments; pooled stops use `vision.shutdown_timeout_seconds`, and a failed stop keeps the host lease and is retried by the next lease or close. The footprint is declared, not measured (measured in the GPU round, decision 335). Rejected: refusing the pool keys (decision 320(2) approved the feature).
- F3: waiter markers use create, lock, verify-identity with bounded retries on both platforms; a stale-marker probe cannot unlink a live waiter's marker. F4: a deferred eviction is retried after a bounded pause and a stranded slot is unloaded by the monitor, releasing the lease; monitors are daemon threads. `protocol-<label>` files are retracted on service stop.
- Planner `enabled: Literal[True]` is kept as a schema-bound presence marker (a profile chooses planning by carrying or omitting the `requirement_planner` block).
- Evidence: CPU tests with labelled doubles; golden digests unchanged. Not run: the live GPU warm run, `gpu-lease/2` across real processes, the Linux flock race, CI. Docs: [GPU execution](docs/gpu-execution.md#warm-pool-r3-policy-decision-320-r-257), [verification](docs/verification.md#optional-checks-and-partial-result-r-257-decisions-3193-3213-329), [configs](configs/README.md), [task](tasks/archive/closed-20261231/R3_POLICY_CHOICES_TASK.md).

## 2026-10-15 R3-CONFIG-EFFECT-FOLLOWUP Batches 1-4 (R-254, R-255; decisions 315, 337(1), 354; PM defaults Q1-Q5 pending user review)

- Each config-effect defect got one outcome: removed, wired or reclassified with a cited decision; `known-defect` exemption rows 92 -> 28, pin rows 14 -> 7. Per-key table: [task](tasks/archive/closed-20261231/R3_CONFIG_EFFECT_FOLLOWUP_TASK.md).
- Removed restating or unread keys (a profile carrying one is refused by `extra="forbid"`): `paths.{project_root,model_root,wheelhouse_root,build_root,secret_root}`, `model_setup.inference_local_only`, `host_id`, `execution.{strategy,gpu_count,save_artifacts}`, `segmentation.gpu_count`, Claude `max_attempts_per_call`, `editor.local` `mask_white_means_edit`/`flux_reference_ceiling`, DINO `modalities`/`fp16_proven_safe`/`unload_when_idle`/`idle_timeout_seconds`.
- Q2 safety-bound source invariants replace `server_workers` (`owned_service_events.LISTENER_SERVER_WORKERS = 1`), `local_files_only`/`offline_only_startup` (loaders hard-wire `local_files_only=True`; `config.OFFLINE_ARTIFACT_LOADING` is only the digest/CLI record), `retry_ambiguous_outcomes` (coordinator `False`) and `recovery_policy` (fail-closed restart). Knowledge/retrieval `server_workers` stay until Batch 6.
- Kept as evidence identity (removal changes bound digests): `VlmProviderDescriptor.provider_id`, `LocalEditor.service_api_key_file`, `text_encoder_artifact_manifest_path`. `tls_ca_bundle_file` became a gate.
- Q1: vision `protocol`/`provider`, OpenAI Images `backend_extension_policy` and `segmentation.backend` are `schema-pinned` with client guards. The license acknowledgement is an exact, unstripped match against the artifact-bound catalogue; the pixel-integrity pair is a `StrictBool` gate refusing true; the escalation controller refuses an escalation `model_id` different from `claude.model_id` (316(3)).
- Digest effects (fail closed; re-bind or re-qualify): `runtime_config_sha256` (9 goldens re-pinned), `edit_evidence_projection`, `runtime_settings_identity_payload`, VLM `connection_sha256`, WP8 planning digest, DINO `identity_sha256`; recorded `runs/r3-gpu` served reports are refused. Listener digest bytes are unchanged (golden test). Ignored local profiles need the key list in the task file.
- Evidence: CPU tests, scanner trio, targeted mutants. Not run: GPU, live services, Windows/Linux dispatch, CI. Deferred: Batch 5 (Q3/Q4, newly enforced limits; user Q5 answer), Batch 6 (knowledge/retrieval).

## 2026-10-15 R3-CONFIG-EFFECT-FOLLOWUP Batch 5 (R-254, R-255; decisions 315, 354, 369; `f68db715` plus review fix round)

- `known-defect` exemptions 28 -> 12, pins 7 -> 5; the WP8 three stay. Per-key table and audit: [task](tasks/archive/closed-20261231/R3_CONFIG_EFFECT_FOLLOWUP_TASK.md).
- Q3: vision and OpenAI Images `transport_retries` are required `StrictInt >= 0` passed as the SDK `max_retries` (committed 0). Worst case per call is (1 + n) x timeout plus one wait per retry (backoff <= 8 s, a server `Retry-After` <= 120 s; openai 3.13.0). Knowledge/retrieval `transport_retries` move to Batch 6 (PM ordering). Fix round (review F1, F4): a `third_party` Images Edit binding (shared or any route) refuses `transport_retries > 0`, safety-bound (SDK re-sends of ambiguous paid outcomes are uncounted and could pay twice, Batch 4 Q2), not a decision-315 cap; the self-hosted WP8 route profile check requires the binding to equal `generation.images_edit_retries`. Sweep: Claude SDK retries are reserved by the ledger (321(2)); Gemini editor/generator/planner/diagnostic and every other paid OpenAI-SDK client send 0 or `attempts=1`.
- Q4: `weellm_cache_to_ram` is a bool that FLUX/Qwen workers refuse (`resource_limited`) unless `weellm_ram_budget_gb` covers the weight files; a symlinked or junction file or directory in those artifacts is refused (`setup_required`, review F3) because a link's size is not what WeeLLM caches. `guidance_mode` is removed as artifact-bound (`FLUX_GUIDANCE_POLICY`). Rejected: dropping it from evidence digests. `GenerationSettings.evidence_values()` re-adds it for FLUX, so policy digests and generator batch `measured_binding_sha256` keep their bytes (pinned to the HEAD digest); without it the 12 live-measured FLUX local profiles failed to load.
- Gemini (PM option a): required `max_tokens_per_reference_image`, an assumption from the media-resolution docs (refused below 1120, committed 2240); admission refuses `gemini_input_tokens_exceeded` and never trims ([N080](docs/note/N080-generator-prompt-tokenizer.md)).
- Also enforced: the per-request feather budget (`composite_feather_budget_exceeded`, pre-call and backstop), required warm-pool `approval_decision`/`profile_label` reported in residency status and checked by the qualifier, the VLM gateway's own temp/cache scope (`service_id`) and the production SAM copy distance. (The provisional generator batch refusing `seconds_per_call` was already enforced before Batch 5.)
- `max_reference_images` (369(3), refuse never trim): explicit references above it are refused now; the automatic-reference admission refusal is deferred to after the Phase A request-v2 merge (auto references are still trimmed, `dropped_by_cap`); allowlist `DEFERRALS` row checked by the detector. Superseded by decision 375 in R3-REQUEST-V2 (below): automatic references stay trimmed.
- Residual (not in this batch): the `LocalEditorSettings` WeeLLM fields, including `weellm_cache_to_ram`, keep class-wide source defaults (pre-existing pattern).
- Ignored local profiles: PM script `.tmp/pm-scripts/patch_local_profiles.py` (dry run by default; `--apply` needs `ruamel.yaml` in `.venv`).
- Evidence: CPU tests, scanner trio, 10 targeted mutants. Not run: GPU, live services, Windows/Linux dispatch, CI.

## 2026-10-15 R3-SERVICE-RESOURCES Batch B1 (R-254, R-255; decisions 315, 364, 366, 371, 373)

- DINO (`dino.resources`) and the managed embedding engine (`embedding.engine.resources`) use the shared `ResourceSettings` block; the embedding service has its own `embedding` section (`engine` + `api`, `STANDALONE_SECTIONS["embedding"]`). Old keys are refused by name (embedding: `device_ids, gpu_sharing, idle_timeout_seconds, max_ram_bytes, max_vram_bytes_per_worker, unload_when_idle, worker_count`; DINO likewise); six ceilings left with them (`worker_count 64`, `device_ids 64`, `cpu_threads 128`, `idle_timeout 600`, `idle_ram_tolerance 1 GiB`, `resource_probe_timeout 60`). Audit and the per-key tests: [task](tasks/archive/closed-20261231/R3_SERVICE_RESOURCES_TASK.md) "B1 Configuration audit".
- Admission (373): each GPU is charged `workers_per_gpu x (gpu_vram_budget_bytes + gpu_reserve_bytes)`; both services accept exactly one worker per device slot (one OS lease lock and one allocator baseline per GPU), so the 2-worker rows test the shared claim function and the services' refusal of 2.
- Embedding close now proves `allocator_zero` (`memory_allocated == 0`, fail closed) and admits a worker only with `budget + reserve` free; `cpu_threads` is applied with `torch.set_num_threads`. Both are new behaviour, not yet run on a GPU.
- Knowledge never hosts a managed embedding model (364(3)): `knowledge-serve` refuses it unless a test injects `managed_embedding_backend_factory`; production binds `embedding-serve` as an external `openai_embeddings` service.
- Interim (gpu-lease/2 stays until B2): a `gpu_lease` block beside `resources` (`lease_directory`, `lease_timeout_seconds`, `host_service_set`) feeds a derived `gpu_sharing` view; `exclusive` maps to the dedicated lease, `time_shared` to the host lease. The `le=3600` lease timeout (`GpuSharingSettings`, `GpuLeasePolicy`) is a `defect (B2 removes)` per U10, kept only because gpu-lease/2 and unmigrated services share it; the derived view still refuses a `gpu_lease.lease_timeout_seconds` above 3600 s until then.
- Fix round 1 (decision 336, review `tasks/archive/closed-20261231/R3_SERVICE_RESOURCES_B1_REVIEW.md`): (F1) the embedding capability tables (CUDA and CPU) no longer admit `unload: warm`, because no `warm_pool` binding exists and `check_warm_binding` has no caller; a profile asking for `warm` is refused ("does not support unload=warm") until an approved warm-pool block exists, and the scheduler idle-wait branch stays reachable only from tests that swap resources in with `model_copy`. (F2) The nine golden digests were already stale at base `a0b43de8` (S4 `b19684c3` added `scaling`); the B1 re-pin absorbed that, and `correction.example` moved with S4, not B1. (F3) The DINO ceilings are classified in the task file: `dimensions` artifact-bound; `norm_epsilon`, `max_image_pixels`, `max_image_bytes`, `max_patch_tokens` safety-bound; `max_batch_size`, `batch_window_seconds`, `max_queue_depth`, `max_images_per_request`, `request_timeout_seconds`, `close_timeout_seconds` are `defect`.
- Open (PM decision pending user review): `knowledge.embedding_service` is read by no served path (`known-defect` row); the remaining `ManagedEmbeddingSettings` and DINO deployment ceilings (`max_concurrent_requests 1024`, `request_timeout 3600`, DINO `max_batch_size 64`, and others) are `defect` outside the B1 key list; F4 (`workers_per_gpu == 1` class) and F5 (CPU DINO `process_exit`) remain PM decisions.
- Evidence manifests of the flux-http, qwen-http, served, capacity-one, global-edit and gemini-reference scopes gained 5 modules (`embedding_resources`, `resource_admission`, `resource_settings`, `service_signals`, `store_instance`); their hashes and the changed profiles' hashes are stale (list in the task file). Not run: GPU, live services, Windows/Linux dispatch, CI.

## 2026-10-16 R3-SERVICE-RESOURCES Batch B2 (R-254, R-255, R-261; decisions 315, 364, 366, 371, 373; pending review)

- `gpu-lease/3` ledger (`gpu_ledger.py`): `ledger.json` beside the phase locks, admitted under `ledger.lock`. Budgeted holders lock `gpu-<i>.lock` shared, whole-GPU holders exclusive. Each entry keeps a `holder-<token>.lock`, and a takeable holder lock proves death (U4; no PID probe). Release writes nothing, and the next admission prunes. The marker protocol stays `gpu-lease/2`. Rejected: PID liveness (reuse, containers) and a release-time write (a killed holder never writes).
- `resources.share: budgeted` (PM answers Q1, Q2) is enabled for DINO and OCR only:
  - It needs an enforced cap and a `host-resources/1` host file with declared per-GPU totals. The schema `0.1` is refused by name.
  - Capacity is the host total minus what non-budgeted members keep resident while idle. A worker refuses a declared total above its device's real total.
  - Host-set kinds gain `dino`, `ocr` and `reranker`; `reranker` was refused until B4 (Q3; B4 lifted it as an in-process pool member).
  - Each member is loaded with its own service's claim rules. DINO's rules moved onto the shared `config.DinoSettings` shape, so qualified evidence scopes import no DINO module.
- Locality (`local_filesystem.py`): lease, ledger and store-instance lock directories must sit on an allowlisted local filesystem on every platform: Linux mount types, Windows drive types 2/3/6, no UNC path. Rejected: a deny-list of network types, because an unknown type must fail closed.
- Decision 315: the `le=3600` lease ceiling is removed (7200 s accepted; 0, negative, non-finite and missing refused). The six DINO `defect` ceilings are required, uncapped values. The host-file caps (member count, path and id lengths) were also removed; only the GPU id 0-99 lease grammar remains.
- OCR:
  - F-S1: the budget is per worker, and the H200 profile is 20 GiB x 2 workers + reserve, a need of 48 GiB.
  - F-S2: OCR uses `resources` plus `gpu_lease`, and `ocr.gpu_sharing` is refused by name.
  - F-S3: the H200 replica text is fixed, keeping `max_replicas: 1`.
  - F-S4: the front re-decides each CUDA worker with `allocator_fraction`/`admit_free`, and a property test pins the worker's stdlib copy to them.
- Hosts (PM decision pending user review): the dev 8 GB total is the `nvidia-smi` reading (8151 MiB). The H200 total of 141 GB is the datasheet figure, unmeasured.
- Evidence and limits: Windows CPU and real multi-process tests, plus 11 targeted mutants run on Windows. The Linux `flock` rows are CI-only, `not_run` locally. No GPU run. Evidence manifests gained `gpu_ledger`, `local_filesystem` and `os_file_locks`, so their scope hashes and the eight changed service profiles' hashes (DINO dev-8gb, seven OCR) are stale. The runtime golden digests are unchanged. Audit: [task](tasks/archive/closed-20261231/R3_SERVICE_RESOURCES_TASK.md).

## 2026-10-17 R3-SERVICE-RESOURCES Batch B4 (R-254, R-255, R-261; decisions 315, 371, 373, 411, 413; pending review)

Full audit rows, commands and mutants: [task file](tasks/archive/closed-20261231/R3_SERVICE_RESOURCES_TASK.md), `## Batch 9: B4 report`.

- **Scope.** The reranker and the diacritics restorer are in-process members of the knowledge host's `ConceptModelPool` (decision 411), so B4 puts them on `resources` plus `gpu_lease` (`pool_member_resources.py`) instead of building a served reranker. OCR was on the block since B2: no OCR key changed, a test proves both OCR profiles pass `OCR_CAPABILITIES` and the host admission beside the pool members.
- **Removed, refused by name.** `device_ids`, `max_ram_bytes`, `max_vram_bytes_per_worker`, `gpu_sharing` (both members) and the reranker's `unload_when_idle`, `idle_timeout_seconds`, `api`, `client`, `max_concurrent_requests`, `max_queue_requests`. The `RerankerClient`, its TLS/API/lease classes and the `rerank-v1` request helpers were deleted (no caller outside their tests); the `rerank-v1` score marker stays in the identity digest so fitted thresholds keep their digest. Rejected: keeping the client "for a future served route" (a served route returns through a new decision).
- **Release proof (deviation from the brief's literal reading, pending user review).** A backend-level `allocator_zero` check would strand the lease during a healthy eviction, because two members share one process and the peer is still loaded. The proof is therefore the pool-level kind `allocator_zero_on_drain`: after the last model closes, with no load in flight, the pool reads `torch.cuda.memory_allocated`; anything but an integer zero keeps the lease and the next stop repeats the check. Rejected: a per-member probe (false negatives), `process_exit` (the pool does not exit). Admission treats it like `allocator_zero`: an idle CUDA context stays resident, charged as the reserve.
- **Budgets.** The VRAM and RAM budgets are the member caps the profiles always carried (the pool footprints equal them, they are not measurements). Measured peaks are comments only: reranker 1 839 202 304 bytes, restorer 950 009 856 bytes. The 1 GiB reserve is unmeasured. `cap: none`: neither backend sets an allocator cap; placement is the library `max_memory` map plus a free-memory check (`admit_free`).
- **Host admission.** Host kinds gain `restorer`. A host lists both pool members or neither; the pool validates the whole set at start. The committed 8 GB host lists neither: DINO (7 GiB) plus the two idle contexts is 9 GiB against 7.96 GiB, so the combined set is refused for bytes. The pool-only set is admitted at exactly 5 GiB. The H200 warm pool's 12 GiB residency is checked against the GPU total but not summed with peers in host admission (B5 / GPU round).
- **Validator-only keys.** Every key the detector flagged was classified once: removed (above), `RestorerSettings.allow_download` kept as a reviewed validation gate with a refusal test, `family` of both identities pinned as artifact-bound (the snapshot check now compares it), and the members' `gpu_sharing` views registered as derivations read by the pool host admission. `RerankerProfile` and `RestorerSettings` moved from the skipped roots to the scanned roots.
- **Not run.** GPU, H200, Linux, a live Paddle round (the venv exists but nothing was run in it), the full suite and the Ubuntu CI.
- **Fix round 1 (Sonnet and Gemini review, decision 112; task file `## Batch 9: B4 fix round 1 report`).** (F1) `peer_lease_labels` maps the host kinds `reranker`/`restorer` to the one pool label `concept-models`, so a host that lists the members no longer adds two peers nobody publishes. (F2) The proof now runs before every lease release: the on-demand starter keeps its lease from acquisition, so the manager's cleanup stop after a failed, timed-out or cancelled load probes first; the stopping member's own reservation no longer disables the warm proof. (F3) One source of truth for the lease wait is the pool's `gpu_sharing`: a member's `host_service_set` must be `null`, and its directory and timeout must equal the pool's (refused naming both); removal was rejected because `restore_prompts.py` takes the member's own lease. (F4) On demand a stranded member refuses its peer by name instead of a silent lease timeout; the reap is the member's next use or `aclose` (unblocking the peer was rejected as unsafe under fail-closed). Residual, labelled: the H200 warm 12 GiB is not summed with peers (B5 / GPU round); a peer's load that is reserved but not yet started skips the warm proof for a window of event-loop steps.

## 2026-10-15 R3-REQUEST-V2 (R-258, R-260, R-261; decisions 355 Phase A, 375; pending PM acceptance)

- Contract `generation-jobs/2` ([generation pipeline](docs/generation-pipeline.md#request-contract-generation-jobs2-r-260-f-13-decision-355-phase-a)); v1 is refused by name, never upgraded (Q2): a body without `schema_version` is `generation_contract_unsupported`, a stored v1 document `resume_request_schema_retired`. The digest binds raw `requested` and profile-`resolved` values, so None stays distinct from a default value (AC-07).
- Declared-but-not-consumed fields (`text_check`, `input_image`, `user_references`) are validated, transported and digested, then refused `<field>_unsupported` by an explicit build capability set (Q1 option A), never silently ignored. Their consumers are later Phase A tasks.
- Geometry (Q3, PM decision pending user review): each local generator profile carries `output_geometry` (a ratio -> exact size table plus a default); Gemini carries `allowed_aspect_ratios`. A measured batch refuses a size above its measured pixels (`size_exceeds_measured_capacity`), which keeps `seconds_per_call` an upper bound.
- Images travel as multipart parts bound by sha256 and media type. Header-only checks run at transport (listener pixel bound, a single frame including MPO, part names, `name`/`filename` exactly once). Bytes are kept unconverted for the consumer and stored as the purged `request_image` kind for resume.
- Decision 375 (user, supersedes 369(3) for automatic references): user references above a limit are refused by name before any work; automatic references above `max_reference_images` are trimmed lowest first (R-225), recorded `dropped_by_cap` in the result's `auto_references` overlay, and the edit still runs. A refusal was built, then reverted at the PM's order. `DEFERRALS` is empty because the key is effective (trimmed and tested). Rejected: refusing the job, because services always deliver the produced image with a status label.
- E2E plan `r3-e2e-generation-plan/2` adds per-case `aspect_ratio`/`size`; `method_comparison` still reads /1 run evidence with the same identity as /2 nulls.
- Residual: P3-4, no named memory budget for request image bytes (consumer tasks); `method_comparison` needs a bool `allow_cloud` while plans write null (pre-existing).
- Evidence and audit: [task](tasks/archive/closed-20261231/R3_REQUEST_V2_TASK.md). Not run: full suite (Ubuntu CI is canonical), GPU, live services, Windows dispatch.

## 2026-10-15 R3-NAME-IDENTITY (R-239, R-261; decisions 355, 374, 375, 380, 336; accepted after fix rounds 1-3 and the P3 round, `05fe2ef1`)

Behaviour, format, protocol and keys: [docs/retrieval.md](docs/retrieval.md#numeral-names-and-unreferenced-identity), [configs/README.md](configs/README.md). Evidence and reviews: [task](tasks/archive/closed-20261231/R3_NAME_IDENTITY_TASK.md), [review](tasks/archive/closed-20261231/R3_NAME_IDENTITY_REVIEW.md). No contract file lists the auto-bundle request, so `contracts/` is unchanged.

- **Decided.**
  - P3 `name-key-v1` in `auto-bundle-request-v2`, matched only on the service echo of an approved label or alias; P4 cap `identity_unreferenced`; quoted literal text exempt (decision 374); planner V14 identity typing.
  - Number words and Roman numerals (I-LXXXIX) in name form are record-gated (decision 380). Round 3 (PM decision): the key keeps the token boundary, with every numeral piece wrapped in `|`.
  - `name-key-v1` was amended in place because no stored record or merged branch holds it (checked; keys are derived per call from the frozen evidence document).
  - The cardinal number-word tables moved verbatim to `number_words.py`, because `knowledge_name_match` cannot import the gate (the gate imports `knowledge_auto_bundles`, which imports it).
- **Rejected alternatives.**
  - Refusing keys whose Roman letters could shift across a dropped separator (round 2, `fed69b59`): safe, but 131 of 306 name/numeral pairs lost their key (Edward VII, William II, Richard III, Michael VIII), which defeats decision 380.
  - Dropping a literal `|` in a query (P3 round): it would glue the numeral to the word before it ("Hari|II" would read "HariII") and lose a real numeral; it is a separator instead.
  - A worded-numeral overlap refusal (`number_word_overlap`): unneeded once "Fourteen" is one token.
  - Re-keying a key with the marks read as spaces as the server check: `|0|l` is the key of "0L" but "0 l" has none; the server checks the key's shape instead.
  - Capping every no-match ENTITY keyword (caps "a girl", "a dog"); a version bump of `name-key-v1` (nothing stores v1).
- **PM decisions pending user review (conservative, reversible).**
  - `name_numerals: refuse` stays the exact pre-380 behaviour (no key, no naming IDENTITY), for a v1-only service.
  - A plain-ENTITY name numeral ("Henry VIII" with no IDENTITY) is record-gated too, otherwise the planner's typing would bypass the gate.
  - An ENTITY in name form whose text has no key ("O'Neil VIII") is refused and capped.
  - A literal `|` in a query is read as a separator.
  - Consecutive numeral pieces get no key ("Audi A8 L", "Route 1 V"), as does a digit run split by a separator ("Route 1-10").
  - Punctuation ends a word on the query side only (so "Henry VIII." holds the key); a bare Roman or worded name ("XI") stays keyable.
- **Risks and residuals.** Fold collisions between two approved labels give one key; "anh Ba" and "anh Bà" share a key; labels above LXXXIX or with other languages' number words are plain name text; XML entities cap; the standalone correction service has no P4; the live planner V14 effect and a live knowledge service are `not_run`.
- **Local profiles.** The ignored local profiles (list in the task completion report) need the three keys `retrieval.name_numerals`, `acceptance.identity_without_reference` and `acceptance.quoted_identity_exempt`; they are user files and were not edited.

## 2026-10-16 R3-CI-FIX7 Ubuntu shard 4 stall diagnostics (R-261; decisions 159, 259, 261, 111; pending review)

- **Decision.** The stall of run 38840579565 (Ubuntu shard 4, 9432 of 9883 tests, 61 minutes silent) and its two `F` results are not named: the `-q` log has no test ids and no summary. Reproduction failed (whole shard 4 and the three windows around the `F` and stall points pass locally on Windows). The change makes the next stall self-describing instead of guessing a product fix.
- **Change.** Ubuntu only: `-v`, `-o faulthandler_timeout=600`, `-o faulthandler_exit_on_timeout=true`, `CI_HEARTBEAT_SECONDS=120` and a step `timeout-minutes` of 105 (job limit 120; Windows 80 under 90). Windows keeps `-q` and the CPython 3.12.10 timer refusal. `tests/support/ci_heartbeat.py` and three hooks in `tests/conftest.py` write one `[heartbeat]` line per pytest process (controller and xdist workers) with the running test, its age, RSS, available memory, swap and load.
- **Rejected.** `pytest-timeout`: a new pin needs a download and user approval, and installed pytest options cover the need. A longer `faulthandler_timeout`: the slowest passing Ubuntu test was 353 s, so 600 s separates a slow test from a stuck one.
- **Risks.** The hypothesis (late-run resource starvation or a runner freeze, outside a test body) is reasoned only; no Linux run was made here. A freeze of the whole runner stops the heartbeat too, so a silent log still means "runner", not "test". The local memory probe showed small growth (about 165 to 260 MB per worker over 8,400 to 9,800 tests) and no child growth, on Windows only.
- **Probe artifact.** A first whole-shard probe exported an empty `CUDA_VISIBLE_DEVICES` and failed 29 tests with "ambient GPU visibility remapping"; CI sets no such variable, so these are not the CI failures (the lesson "run pytest without CUDA_VISIBLE_DEVICES" already exists).
- **Evidence.** [docs/note/ci-stall-diagnostics.md](docs/note/ci-stall-diagnostics.md), [tasks/archive/closed-20261231/R3_CI_FIX7_TASK.md](tasks/archive/closed-20261231/R3_CI_FIX7_TASK.md).

## 2026-10-16 R3-ALWAYS-IMAGE B3b-2 P3 round (R-261; decisions 112, 375-378, 384, 404, 409; pending PM acceptance)

- **Pass gate (reviewer finding 1).** `_plan_candidate_deliverable` now refuses (`CorrectionJobConflictError`) any transition into `completed`, `completed_unverified` or `awaiting_candidate_review` that is not `best_effort=True` when the candidate record names a best-effort token. Refusing was chosen over demoting the label: an unplanned, unranked result has one legal delivery, and a refused automatic settle ends the job `failed` with no image (`candidate_not_deliverable`). Sibling sweep: `edit_label_for` is the only `passed` writer for edit jobs and its callers are the source and candidate plans; `record_automatic_pass` and `write_disposition` need state `completed`, which the guard now makes unreachable for a token record; the generation flow reads the stored deliverable label through `demote_unbound`.
- **Decision 409.** A plan-less edit adds a mandatory keep-it preservation binding for each false `allow_pose_change` / `allow_layout_change` (template values `_KEEP_POSE_TEXT`, `_KEEP_LAYOUT_TEXT`), records both permissions in the candidate summary, and the coordinator proves them against the stored request. A missing key is the request model's default (`CorrectionPolicy`: `False`, keep); a non-boolean is an unreadable request (refused). The `sdxl_clip_v1` projection omits preserved content by design, so an SDXL best-effort edit sends no keep line (the mask bounds the change). The label stays `unverified`.
- **Known gap closed.** E7 with SAM down and no runnable route names `best_effort_no_route` / `best_effort_cloud_not_allowed` in the old G23/G34 record.
- **Wording (finding 2).** The cloud gate of this route is `allow_cloud` plus one call per job (`_calls`); the Images Edit route has no call ledger, so `choose_route(cloud_calls)` is a second guard that the settings (`max_editor_logical_calls >= 1`) already imply.
- **Cleanup.** Removed the callerless `CandidateCoordinator.best_effort_enabled` and `best_effort_edit.planned_summary_mask`.

## 2026-10-16 R3-ALWAYS-IMAGE B6 integration and docs (R-261, R-225; decisions 336, 375-378, 384, 388, 402, 404, 411, 113; pending PM acceptance)

- **Header bound (B1 F7).** The count cap `MAX_HEADER_UNMET_REQUIREMENTS` (64) is replaced by a byte bound, `MAX_HEADER_VALUE_BYTES = 8000` (protocol-bound), cut at whole ids; `X-Image-Unmet-Truncated` carries the full count and the label must state `unmet_list_truncated`. The client accepts exactly the server's cut. The B1 review's 8190 figure is aiohttp's; this stack is uvicorn and h11 (16 KiB per block), so 8000 is an intermediary-safe transport bound, not a measured failure. Rejected: a 500 for a long list (loses the image, decision 375), a body fallback (second wire shape).
- **Trim record (E12).** `retrieval.reference_trim` is written once from the bundle (`reference_trim_of`), digest-bound and checked by the server (`bundle_integrity_failed`) and by the e2e reader. Not a cap, not a label input. The edit half is `not_run`: the correction receipt does not expose the allocation outcomes and no field was added.
- **e2e driver.** The `selected_candidate_unverified` workaround is removed (a record without a deliverable is `no_deliverable`); a job with no result reads `/deliverable` directly, bound to the digest its own record states (B2 F8). Depth inventory: the B4a row `region_verdict_from_preview` (`BOUNDED`) was missing; added.
- **E11** pinned per flow (`test_e11_reference_refusal.py`); generation's bound is the listener's `max_parts` (413), not a count in the pipeline.
- **Docs.** New owner `docs/note/R3-always-image.md`; links from `generation-pipeline.md`, `R3-correct-http.md`, `contracts/README.md`, `configs/README.md`, `architecture.md`. Open point recorded, not changed: with a capped job and `correct_when: not_passed` the correction still runs but cannot complete the job. Deferred to the GPU round (user, 2026-10-16): source-evidence module lists (G-F3), pixel-union check (S-F2), time reserve (S-F5). `AGENTS.md` and `CLAUDE.md` are unchanged.

## 2026-10-16 R3-CONCEPT-WIRING C2-C3 product concept source (R-258, R-261; decisions 359-362, 386-388, 399-403, 406, 407, 315; pending PM acceptance and review)

- **Design (PM Q1).** The fit-measured stack runs in the knowledge service behind `POST /knowledge-v1/concept-retrieval` (`concept-retrieval-v1`, scope `concepts:retrieve`); the correction and generation runtimes hold a thin `KnowledgeConceptSource`. Any failure returns no concepts (references drop, job capped), never a pass, no cloud fallback. Owner: `docs/note/R3-concept-wiring.md`.
- **Deviation, pending user review.** Reranker and restorer are in-process `ConceptModelPool` members of the knowledge host, not served processes (none exists; decision 399 approved the pool). The retrieval task's Gap 4 wording differs. A served reranker replaces the loader without touching the stack.
- **Interpretation, pending user review.** `sent_concepts` counts failed-check candidates too (PM Q3 "plus failed").
- **Design change.** `merged_vlm.concepts` and `knowledge.concept_retrieval` are `default=None` and omitted from dumps while null (precedent `edit_batching`), not required-explicit: required keys broke every re-validated dump (110 failures) and would move the nine pinned digests. A test pins that every committed profile declares both as null. Rejected: a hand-written digest exemption.
- **Catalogue.** Built from active concept records, keyed to the index `active_revision`, no vector cache; the directory must resolve under `data/` (the only approved root of `resolve_runtime_settings`).
- **Catalogue rights gate (fix round 1, F1).** The first catalogue ignored the production text-index rights gate (a denied or expired asset's text and id were retrievable). It now reuses the production predicates (`resolve_rights_policy`, `source_evidence_rights`, `text_index_permitted` in `knowledge_index`) for each asset and each assertion's source evidence at the service clock, with `knowledge.index.rights_class_uses`; a missing policy excludes the asset (production raises, the catalogue excludes); `rights_horizon` forces a rebuild when a granting policy expires. Rejected: copying the predicates; a per-request rights check (the catalogue is the shared state).
- **Edit-side summary removed (F2).** `PreEditorOutcome.merged_retrieval` and `MergedEditPlan.retrieval` had no reader and no edit record has a slot for them; removed, not wired. The generation job record keeps the `merged_vlm.retrieval` sibling key.
- **Identity unbound (F4).** An `ok` reply without a complete identity is the client code `identity_unbound`; generation treats it as `ledger_untrusted`, the edit gate blocks `planner_incomplete`. Stricter than a plain failure on purpose (pre-mortem 3.3); reversible by deleting the two reads of `concepts_unbound`.
- **Deadlines.** The caller's retrieval seconds run before the merged call, outside its timeout, so `validate_merged_vlm` adds them to both planning deadlines. Overlay values (8 GB 150.0 s; H200 proposal 20.0 s caller / 19.0 s service, see the budget table of the task) are unmeasured proposals. A deadline shorter than a cold model load aborts the load, so the pool would never warm (open point 5 of the note). **Superseded by [R3-CONCEPT-BUDGET](#r3-concept-budget-2026-10-17):** a warm pool now owns its loads, so a request deadline no longer aborts a load and the pool warms; H200 values are 20.0 caller / 19.0 service (unmeasured), not 30.0.
- **Not run.** Live model, GPU, network, H200 and Linux runs; the full suite (CI is canonical). `AGENTS.md` and `CLAUDE.md` are unchanged.

## 2026-10-17 R3-SERVICE-RESOURCES Batch B3 (R-254, R-255, R-261; decisions 315, 364, 366, 371, 373; pending review)

- **Scope.** SAM 3, the VLM and the editors (SDXL, FLUX.2, Qwen-Image) read the shared `resources` block plus `gpu_lease`; the pre-B3 keys are refused by name. Owner of the key list: [configs/README.md](configs/README.md) "Shared resources block"; evidence, audit rows and residuals: [tasks/archive/closed-20261231/R3_SERVICE_RESOURCES_TASK.md](tasks/archive/closed-20261231/R3_SERVICE_RESOURCES_TASK.md) "Batch 6: B3 report".
- **PM decisions pending user review (Q1-Q5).** Heavy models allow `exclusive|time_shared` and refuse `budgeted`; no runnable committed profile is refused; budgets come from cited board measurements, otherwise `unmeasured`; removed clamps and floors are refused by name; SDXL RAM is checked at admission only; the VLM budget covers its footprint; lifecycle semantics are unchanged.
- **WeeLLM mapping.** Budgets are integer bytes; WeeLLM receives `bytes / 2**30` (exact below 2**53). The budget excludes the reserve, so the parent check `free >= budget + reserve` equals the pre-B3 `free >= budget_gb`. An old-vs-new `float.hex` equality covers the 16 committed WeeLLM listeners: 15 are bit-identical; the H200 FLUX listener is a new admission, because the old envelope refused it (`minimum_device_vram_gb: 80.0` above the requested 64.0), so its 60 GiB budget plus 4 GiB reserve has no pre-B3 value to preserve and is unmeasured.
- **Allocator caps.** SDXL and SAM 3 children set `torch.cuda.set_per_process_memory_fraction` before the model loads (ordering tests); SAM 3 also checks free VRAM and host RAM in the child. The VLM (`cap: none`) gets a sizing check: admit before spawn, board-use delta after readiness (`vlm_budget_exceeded`).
- **Behaviour changes.** The 85% clamps are gone (admit exactly or refuse), so H200 FLUX is now admitted; `ram_budget_bytes` is per worker; the VLM gets `--threads` from `resources.cpu_threads`; a SAM count dump takes each GPU's budget from `segmentation.resources` and refuses a GPU without one; the managed VLM devices must equal the set of `execution.gpu_ids` (ascending `resources.gpu_ids`, host order kept).
- **SDXL 8 GB margin.** The SDXL free check is 7 GiB (budget 7 GiB, reserve 0) against the recorded free 7,240 MiB, a 72 MiB margin; desktop use of the GPU above that refuses SDXL on the 8 GB board. Labelled `unmeasured`, requalified in the GPU round.
- **Fix round 1.** A failing resource probe in the VLM sizing check (before spawn or after readiness) is a `QwenSizingError("resource_limited")`, not a raw `ResourceProbeError`, and the child is still stopped; a CUDA call failing inside the SAM 3 allocator cap is `Sam3AdapterError("setup_required")`; the SDXL cap already maps to `LocalEditorError`. The SDXL qualification (`sdxl-base`) and concurrency (`sdxl-service`) evidence is stale too (`editor_smoke.py`, `local_editor.py`, `resources.py` and `SdxlBackendConfig` changed).
- **Rejected.** Keeping GB floats with rounding (not bit-exact); a second free check in the SDXL child (its own CUDA context already took part of the reserve).
- **Not run.** Every GPU part (allocator caps on hardware, VLM sizing against a live llama-server, H200), Linux and the full suite (CI is canonical). `AGENTS.md` and `CLAUDE.md` are unchanged.

## 2026-10-17 R3-SERVICE-RESOURCES S1 `service-signals/1` adoption (R-254, R-255, R-261; decisions 315, 336, 364, 371, 373, 413; accepted after fix round 2)

Detail, audit rows and checks: `tasks/archive/closed-20261231/R3_SERVICE_RESOURCES_TASK.md`, `## Batch 5: S1 report`. Wire: `contracts/README.md`.

- **One shared front.** `service_signal_front.py` builds every service's `/ready`, `/metrics`, `signals` block and `Retry-After` from a `SignalSource` of counters, through S0's `CapacitySnapshot`, so derived fields cannot disagree with counts. Rejected: eight hand-written routes (they drift).
- **PM defaults Q1-Q5 (approved in decision 413).** Block under service-info `signals`, existing `capacity` keys untouched (the editor's is pinned by hashed evidence); `limit_concurrency` dropped except on the VLM gateway; OCR adopts the shared front; `ready_public: true` only in a standalone service profile; existing routes and health words kept, `/health` added beside correction's `/health/live`.
- **`limit_concurrency` removal.** It counts every open connection and answers a plain-text 503, so it capped pollers, not requests, and the capacity-one qualification's reserved slots existed only to work around it. The in-application cap is the only cap now; a test pins that idle connections do not consume a capacity-one admission. The VLM gateway keeps `max_open_connections`; pollers count against it (documented).
- **`Retry-After` is allowlist-driven.** The editor marks every error `retryable: false`, so that flag cannot decide. A 429 is advised unless its code is in `PERMANENT_429_CODES` (`resource_limited`); a 503 only when its code is in `TRANSIENT_503_CODES`. The `/ready` handler sets its own header for `service_starting` and `service_draining` (`ADVISED_READY_REASONS`), because the public body has no reason to read; `failed`, `closed` and a stranded resource carry none (fix round 1: a restart, not a wait, helps). The body peek is bounded (4096 bytes, `loads_bounded`) and a larger or unparsable body is passed through unadvised; the service's own 503 bodies are small (a test bounds them). An existing header is never overwritten.
- **`starting` is a labelled double.** uvicorn runs lifespan startup before it binds the socket, so no HTTP-observable `starting` producer exists. Cold-start fields are `null`/`0` (unmeasured) until S6; `loading` is not tracked.
- **Ledger view.** `GpuLeaseManager.ledger_view()` serves the keyed embedding service-info, called off the event loop. It never waits for the mutex and returns a fixed `error` code instead of paths or OS text. Fix round 1 (F8): it no longer calls `snapshot_ledger` (which creates the directory and mutex file and writes the pruned ledger); it opens the mutex without `O_CREAT`, reads under it and drops dead holders from the answer only, so a ledger removed after the existence check is not recreated, and an `OSError` on the check is the fixed `unavailable`. Rejected: a no-create flag on `snapshot_ledger` (an S0 module with its own evidence scopes).
- **Fix round 1 (R3-SERVICE-RESOURCES S1; class 13, local in-flight accounting).** A slot is released exactly when it was taken: knowledge's timeout drain released a slot for signal requests that never took one (count -1, `/ready` 503 until restart); the drain now owns the slot (if one was taken) before the first await, so a failed 504 send cannot free it early. The DINO, embedding and knowledge releases are synchronous (a lock wait in a `finally` could be cancelled away); the VLM count is taken directly before its `try`. The editor's `requests_free` is 0 while the capacity-one global projection's own slot is taken. Tests: a Hypothesis model over request sequences for the four counting boundaries, and one admission regression per service. Detail: `tasks/archive/closed-20261231/R3_SERVICE_RESOURCES_TASK.md`, `## Batch 5: S1 fix round 1 report`.
- **Fix round 2 (same class, outer cancel).** The work task is shielded, so a cancelled caller (a disconnect, a wrapper, a graceful shutdown) used to free the slot of embedding and knowledge while their work still ran. Both now cancel the work and keep the slot until it has stopped (past the cleanup deadline the work is still not abandoned and the slot stays taken, as DINO and OCR already did); the embedding timeout branch shares that helper. The VLM gateway's upstream thread cannot be interrupted, so a cancelled or timed-out handler hands the slot to the thread's completion callback instead of waiting. The property now counts running work in the scripted app and asserts `running <= count <= cap` after every step (red before for embedding and knowledge). The editor's `requests_active` stays derived (`requests_limit - requests_free` is a `CapacitySnapshot` invariant), so it reads as the limit while the global slot is taken; a real count of active requests with only `requests_free` at 0 would need a wire change, which the brief did not ask for (accepted by the PM; the real count is `active_endpoint_requests` in service-info). Detail: `tasks/archive/closed-20261231/R3_SERVICE_RESOURCES_TASK.md`, `## Batch 5: S1 fix round 2 report`.
- **Merge with CONFIG Batch 6.** Batch 6 removed the `server_workers` keys, so S1's "more than one worker refused under signals" validators were dropped at the merge; the key is now refused by name ("Extra inputs") and `LISTENER_SERVER_WORKERS` stays the single source.
- **Hash scopes.** The root `signals` block changes `config_sha256` of all 48 profiles (nine golden digests re-pinned); source edits stale the evidence scopes listed in the S1 report.
- **Not run.** Live HTTP behind a real load balancer, GPU, H200, Linux runs, the full suite. Metrics text is an unmeasured format assumption.

## 2026-10-17 R3-SERVICE-RESOURCES S3 client endpoints and dispatch (R-254, R-255, R-261; decisions 315, 371, 373, 413; pending PM acceptance)

Detail, audit rows and checks: `tasks/archive/closed-20261231/R3_SERVICE_RESOURCES_TASK.md`, `## Batch 10: S3 report`. Rules: `contracts/README.md` (client side).

- **State machine, no I/O.** `client_dispatch.py` holds readings, cooldowns, in-flight counts and identity per endpoint and answers `send`, `probe`, `wait` or `stop`; the three HTTP clients and the two SDK dispatchers (`sdk_dispatch.py`) do the I/O themselves, so the pool starts no thread or task. Decisions stay the pure functions of S0 (`next_attempt`, `choose_endpoint`). Rejected: a background poller (a thread to stop, and a reading is only needed when a call is made).
- **Evidence-bound sections keep one URL (PM Q1).** Editor routes and `GenerationClientSettings` hash their `base_url`; the job client binds a service identity. They take one endpoint (the first two refuse `endpoints`/`dispatch` by name). A second replica there needs an evidence re-binding task.
- **`max_attempts` is gone (PM Q2).** `dispatch.max_endpoint_attempts` is the only total; the `le=5` ceiling went with it. Behaviour (polish round 1, PM decision pending user review): after 502/504 or a lost reply (ambiguous) an idempotent `pure_compute` call (the DINO client) is re-sent up to `dispatch.max_endpoint_attempts`, with no source cap on ambiguous re-sends (decision 315); each re-send prefers an endpoint that was not ambiguous for the call and goes back to one only when every endpoint was, so one endpoint retries itself as before S3. A `paid` or non-idempotent call still stops at its first ambiguous attempt and a job submission still goes back to its own endpoint with its own idempotency key. A connect error or connect timeout is `not_sent` in the VLM, embedding, SAM 3 and DINO clients (`client_dispatch.connect_failed` accepts the `httpx` 0.28.1 and `httpx2` 2.12.0 classes, because openai 3.13.0 raises `httpx2`; httpcore and httpcore2 raise both only while the connection opens, before any request byte is written); the generation job client keeps every transport error `ambiguous` (same endpoint, same key), and a pool timeout, write or read timeout and reset stay `ambiguous` everywhere.
- **Default cooldown only where a choice exists.** With one endpoint or `readings: none` the profile cooldown would only delay the caller's own backoff, so it applies when the pool polls; a server `Retry-After` is honoured everywhere.
- **Identity baseline is sticky.** The first identified endpoint in list order fixes the identity; a later endpoint that differs is excluded for the client's life (a restart re-reads). Rejected: majority vote (needs all replicas up).
- **Embedding evidence stays bound to the first endpoint** (probe and service-info evidence name `base_url`); other replicas are used after an identity match only.
- **Hash scopes.** `endpoints`/`dispatch` change `config_sha256` of every committed profile with a client section (nine golden digests re-pinned, old/new prefixes beside each pin); source edits stale the evidence scopes listed in the S3 report.
- **Not run.** Live multi-replica run, GPU, H200, Linux runs, the full suite.

## 2026-10-17 R3-SERVICE-RESOURCES S2 graceful drain (R-254, R-255, R-261; decisions 315, 336, 371, 373; PM decisions on Q1-Q5 pending user review; pending PM acceptance)

Detail, audit rows and checks: `tasks/archive/closed-20261231/R3_SERVICE_RESOURCES_TASK.md`, `## Batch 7: S2 report`. Wire: `contracts/README.md` (Drain).

- **Own server subclass, not stock uvicorn.** Installed uvicorn 0.52.4 sets `should_exit` on the first signal, closes the listener before the lifespan shutdown and lets a second Ctrl+C set `force_exit`, which skips the shutdown (D4); a failed shutdown still exits 0 (D5). `DrainingServer` holds `should_exit` until `DrainController` has closed the service, ignores `force_exit` and exits 4 on a failed close or missing release proof. Rejected: a lifespan-only drain (listener already closed, `/ready` never observable as `draining`).
- **One controller per process.** SIGTERM, SIGINT, SIGBREAK and keyed `POST /v1/drain` call `DrainController.request`; the deadline counts from the first trigger; a repeated POST is idempotent, a later signal only expedites. The close runs once (cached) and must return a release proof (generic `counters_released`, or worker `cleanup_verified` for SAM 3 and the editor).
- **Reads during drain.** Correction and knowledge serve `GET`/`HEAD` while draining (Q2); reads are tracked but not waited for, cancelled before the close. SAM 3 and the editor pass unkeyed work through to the handler (`authorized` hook) so it gets 401, not the drain state.
- **Deadline floor (Q3).** `scaling.drain_deadline_seconds` is required in every profile and refused when shorter than the longest served request or job-step timeout (`RuntimeSettings.drain_floor`); each committed profile cites the key it covers. A correction job running at the deadline is cancelled in process and settles `needs_review` (planning) or `failed`/`candidate_outcome_ambiguous` (candidate), never `passed`; `recover_interrupted` remains the hard-stop path only.
- **No Windows console-close handler (Q4).** Windows allows about 5 s after `CTRL_CLOSE_EVENT`, too short for an unload with proof; `CTRL_BREAK` and `POST /v1/drain` are the graceful paths.
- **Ceilings removed (Q5).** Seven shutdown keys lost their `le=600`/`le=3_600` source ceilings; lower bounds stay.
- **Retry-After.** `drain_cancelled` joins `TRANSIENT_503_CODES`; string-shaped errors (`{"error":"<code>"}`, correction) are now advised.
- **Risk.** ECS Fargate documents a 120 s `stopTimeout` maximum, below the 1400 s correction deadline (docs/deployment.md section 6).
- **Not run.** Linux SIGTERM child test (skipped on Windows; Ubuntu CI runs it), GPU, live load balancer, the full suite.
- **Merge with S1 fix rounds and CONFIG Batch 6 (PM).** `TRANSIENT_503_CODES` is `ADVISED_READY_REASONS` plus `drain_cancelled` (S1 fix round 1 narrowed the ready reasons; the `/ready` handler sets its own advice, so the middleware no longer reads a not-ready body's `reason`); the editor signal source takes the global admission (S1) and keeps S2's release proof.

## 2026-10-17 R3-CONFIG-EFFECT-FOLLOWUP Batch 6 (R-254, R-261; decisions 315, 354, 364(3), 411; Step 0 choices approved in decision 413)

- **Retired.** The legacy top-level `retrieval:` block (`RetrievalSettings`) had no runtime reader; it and the dead embedding client factories (`embedding_client_from_settings` and siblings) are removed, and a profile that still declares the block is refused ("Extra inputs"). One reader the first grep missed (`wp8_evaluation.validate_loopback_dependencies`, found by mypy) is removed too; the knowledge embedding loopback check stays.
- **Safety-bound, removed from the profile.** `server_workers` on the three listeners (source constant `LISTENER_SERVER_WORKERS = 1`, as in Batch 4), `allow_download` on the knowledge and standalone embeddings (offline loading is hard-wired), `knowledge.store.failed_import_blob_policy` (committed blobs are content-addressed and retained; only temp files are unlinked).
- **Schema-pinned.** `knowledge.index.{lexical_backend,dense_backend,fusion_algorithm}`: the index format identity is in the snapshot digest.
- **Unpinned.** `knowledge.embedding.transport_retries` is a profile value passed as the SDK `max_retries` (sync and async). Load refuses `(1 + n) x embedding.request_timeout_seconds` above the enclosing deadline (`concept_retrieval.retrieval_seconds` when present, else `knowledge.api.request_timeout_seconds`).
- **Deviation, pending user review.** `n = 0` is exempt from the fit check: the literal PM formula would refuse the committed H200 overlay (`retrieval_seconds: 19.0` against a 60 s attempt timeout) although a single attempt is bounded by the call timeout. The check ignores SDK backoff and `Retry-After`.
- **Protocol-bound.** `max_prompt_characters` keeps `le=65_536`; a test pins it to `MAX_WIRE_TEXT_CHARACTERS`.
- **Evidence.** Capability evidence does not depend on `transport_retries` (test). The `test_auto_reference_off_golden` profile digests and the evidence hash-scope digests are re-recorded because `config.py` and the other knowledge modules are in the hashed scopes.
- **Not run.** Full suite, live providers, GPU, Linux symlink cases; reranker/restorer validator-only keys (decision 411) stay a separate task.

## R3-HAIKU-ARM (2026-10-17)

Decision 412: Haiku 5.5 may answer the merged VLM call in the 8 GB window, at most 40 calls, retries excluded. Contract, ledger window, manifest and report rules: [note](docs/note/R3-haiku-primary-arm.md); steps, pre-mortem map and audit: [task file](tasks/archive/closed-20261231/R3_HAIKU_ARM_TASK.md).

- **PM reading, pending user review.** "Not counting retries" means SDK transport retries only; a strict repair is a call and counts toward the 40. Rejected: excluding the repair (it is a billed, distinct request). Reversible: the user can widen the window only through a new decision id; the code never reads the reading from a profile.
- **Window keyed on the decision, not on `arm_id`.** Rejected: summing per `arm_id` (a renamed profile would open a fresh 40), a time window (clock steps, rolling-day edge). The ceiling is the single `safety-bound` literal `AUTHORIZED_ARM_CEILINGS = {"412": 40}`; the profile value is a validated number no larger than it.
- **Role switch is the route key.** `merged_vlm_primary` on means null local attempt settings (a value there would be ignored, a gate failure under decision 315) and `candidate_check: structured_only`. Rejected: a new `merged_vlm.route` key (blast radius over 26 profiles). Consequence: the arm profile makes no local VLM check call at all.
- **Labels.** `default_route`, not `qwen_local`, is the non-Haiku arm: a profile may use Gemini or Claude planner routes, so "Qwen" would mislabel it. Missing label is `unlabelled_legacy`, never inferred.
- **Window widened to 60 (R3-HAIKU-60, decision 423).** `AUTHORIZED_ARM_WINDOWS["412"].ceiling` 40 -> 60 and nothing else in the grant; the key stays `412` because the create-only manifest pins it. Safe only because no `claude_arm_windows` row existed yet (the ledger refuses a ceiling that differs from the stored one, tested). Overlay day caps 30 host / 30 key are a PM reading pending user review; they have no source ceiling. Rejected: a new decision key `423` (would orphan the pinned manifest). [task](tasks/archive/closed-20261231/R3_HAIKU_60_TASK.md)
- **Defect caught by the new tests.** The manifest first named generation jobs `generation`; the merged step says `generate`, so no generation job would have been admitted. The manifest modes are the step's `MergedMode` values and a test registers a job through the step's own digest.
- **Not run.** Live Claude call, key read, GPU, network, the full suite and the Ubuntu CI. Haiku plan quality and cost are unmeasured.
- **Review fix round 1 (F1-F6).** Window bound to one ledger: the registry now holds `ArmAuthorization(ceiling, ledger_path)` as a read-only mapping, the profile and the ledger both refuse another path, and a witness file beside the ledger refuses a deleted, replaced or rolled-back ledger. Rejected: reading the sealed job manifest for a call count (it is digest-pinned input and records no calls); a post-commit witness write (it races a reader on Windows). The witness is written inside the reservation transaction, so a failed commit leaves it one ahead and the arm refuses (fail closed). Residual named in the note: ledger and witness deleted together; another project root has its own ledger.
- **Labels by code (F2/F5).** `hidden_arm_identity.run_directory` replaces the hand-written label: the generator reads `vlm-arm.json` and `run-summary.json` of that run, refuses a hand-written or missing label that the run does not back, and refuses a case whose images sit in a labelled run without naming it; the unblinder re-reads the same files. A row arm is the route that planned it; the first arm call is `PlannerAttemptKind.NORMAL`, which the evidence validator admits only with the `primary_vlm_route` label. The planner, edit, WP runners and the HTTP driver now stamp the arm.
- **Closed codes (F3).** `escalation_arm_window_exhausted` classifies as `prompt_or_system`; a test enumerates `PlannerEscalationFailureCode` against the cause table.

## 2026-10-17 R3-SECRETS-DACL native Win32 ACL read (CLAUDE.md section 6, R-135, R-198; decisions 130, 315, 336; pending PM acceptance)

- **Decision.** The per-load PowerShell ACL probe is replaced by in-process `ctypes` Win32 reads (file SDDL for OWNER|GROUP|DACL, process-token SID, its SDDL spelling). Cause: the probe hit its 30 s bound on a starved CI runner ([R3_CI_FIX15](tasks/archive/closed-20261231/R3_CI_FIX15_TASK.md)). Evidence, fixtures, mutants and the audit: [task file](tasks/archive/closed-20261231/R3_SECRETS_DACL_TASK.md); contracts and measurements: [note](docs/note/R3-secrets-dacl.md).
- **Choices.** Process token, not thread token (parity with the old child, and the service is the principal). `load()` opens first, checks the held file (Windows: name-based attest while the handle blocks delete/rename/replace, then a non-zero `(st_dev, st_ino)` match; POSIX: `os.fstat` on the descriptor) and reads from the same handle; `validate_file` stays name-based. The timeout constant moved to `POWERSHELL_DACL_WRITE_TIMEOUT_SECONDS` for the two writers, which still use PowerShell.
- **Validator tightened (PM decision pending user review).** Default-deny for an unknown ACE type, an unparsable ACE group, text after the DACL and malformed owner text, with one ACE-type table. Strings Windows can emit were accepted before and are now refused: a callback ACE with nested or quoted parentheses followed by a broad allow ACE, and a NULL DACL behind DACL flags (`D:PNO_ACCESS_CONTROL`). A non-ASCII literal in a callback condition is refused by design (fail-closed).
- **Rejected.** A handle-only design (breaks the five patched seams), thread-token-first, a retry or longer timeout.
- **Risks.** Five evidence builders hash `secrets.py` and `windows_acl_adapter.py` and go stale until requalified (nothing regenerated). Ubuntu import and run are unproven locally. The PowerShell DACL writers keep the same CI exposure; a native writer is a proposed follow-up.

## 2026-10-17 R3-SERVICE-RESOURCES S5 vLLM and SGLang attach mode (R-254, R-255, R-261; decisions 315, 371, 373, 407-410, 413; PM answers Q1-Q5 pending user review; pending PM acceptance)

Details: task file Batch 11, protocols in [R3-s5-backend-protocols](docs/note/R3-s5-backend-protocols.md).
- **Attach, not launch.** `deployment_mode: attached` (loopback only) fronts a server the operator started; the gateway polls `/health`, `/v1/models` (exactly the alias), the version route (`/version` or `/server_info`) and an optional `/metrics`, and serves only on a fresh ready reading. Identity stays `declared`: the chat `model` echo only checks consistency because both servers echo the request's name. Rejected: a gateway-launched vLLM/SGLang (no lease, no release proof to give), a `failed` state for a swapped backend (it fails `/health`, so liveness would restart a gateway whose backend is wrong), trusting `/metrics` for readiness.
- **Keys.** No duplicate key for one fact (Q1): the brief's kind, version pin, sequences, context and quantization are `runtime`, `runtime_release`/`runtime_revision`, `server_parallel_slots`, `context_size` and `weight_quantization`; the new `vision.backend` block holds `parallelism`, `max_queue_requests`, `image_limit_per_prompt` only and is `null` outside attach mode (stated in all 23 profiles). `server_parallel_slots` lost its source `le=16` (decision 315); a managed `llama-server` keeps its 2..16 check in the validator because that is its supervised wire limit.
- **Resident member.** `resources.lifecycle.unload: resident` with `release_proof: none` (valid exactly together) lets the host file admit the operator's server bytes (exclusive, budget plus reserve against the GPU total) without the gateway claiming a release. Only the attached capability table offers it. Residual: the declared bytes are unmeasured and never checked against the real board.
- **Inline-only media** is the existing `data:image/(png|jpeg|webp);base64` rule, now classified `safety-bound` (SSRF: vLLM and SGLang fetch http(s) and file media); no `media_fetch` key (Q5).
- **Drain.** The attached pool plugs into the S2 close hooks unchanged: `busy_replicas` counts its leases, `stop()` ends the poller, a closed pool reports no backend load in `slots_busy` so the `counters_released` proof does not wait on other clients of the shared server; the backend is never touched.
- **Unchanged:** the llama.cpp supervised path (its adapter passes every answer through; its 503 pass-through test still holds). Client dispatch (S3) was untouched in the first S5 build and is integrated below; the drain gained the `stopped_resident` outcome in fix round 1.
- **Not run.** Any live vLLM or SGLang server, GPU, network or paid call; the full suite and the Ubuntu CI. The test bodies are doubles reconstructed from the pinned sources.

## 2026-10-17 R3-SERVICE-RESOURCES S5 integration with S3 (R-254, R-255; decisions 112, 130, 315, 416(4-5); pending PM acceptance)

Details: task file "S5 integration with S3".
- **Merge.** `vision` keeps S5's `attached` mode and `backend` block and S3's `endpoints` / `dispatch`; `base_url` is S3's read-only property. A managed-local or attached gateway is one process, so it takes exactly one endpoint (an external VLM may list several). The two attached example profiles carry `endpoints` / `dispatch`.
- **Client classification.** `service_starting` and `upstream_unavailable` are 503 with `Retry-After`, so the existing 503 path already treats them as try-later refusals bounded by the call's deadline. `backend_identity_mismatch` (503 before any work, 502 on an answer; no `Retry-After`) keeps its status classification and also excludes the endpoint for the rest of the call (`finish(..., exclude_for_call=True)`, set by `sdk_dispatch.is_backend_mismatch`): never retried on that endpoint, another endpoint only as the retry class allows. Decision (pending user review): the exclusion is per call, not per pool; the pool already cools an unready endpoint through its `/ready` poll. `BACKEND_MISMATCH_CODE` moved to `service_signals.py` so a client does not import a server module.
- **Exit status 5.** No client, script or reading in this repository reads a drain exit status or takes `closed` for a release (grep of `src`, `scripts`, `tools`); the test through the real dispatch shows a stopped-resident gateway reads `closed`, `loaded: true` and is never sent to. S6 must treat only exit status 0 as a release.
- **Review P3-1.** A profile whose derived freshness window `poll + 2 x 4 x probe` is not finite is refused (a finite pair can overflow the sum; an infinite window would trust a dead backend's last reading). The same class: a finite window above the platform wait limit (`threading.TIMEOUT_MAX`) raised `OverflowError` in `Thread.join` / `Event.wait`, now capped there (`protocol-bound`, a platform limit).
- **Review P3-2.** Rule: an HTTP 200 whose body the pinned protocol refuses (another alias or release, an unreadable model list or version, an oversize body) is a configuration fault, operator-visible like the F2 mismatch (fault code, no `Retry-After`, gauge, one log line per episode); a non-200 or a transport failure on any route, a single version-route 404 included, is transient (`backend_unhealthy`). Residual: a route that permanently returns non-200 stays transient and is visible only in the keyed `backend.reason`; separating it from a long outage needs a threshold that is not added.

## 2026-10-17 R3-SECRETS-DACL-WRITERS native current-user DACL writer (CLAUDE.md section 6, R-135, R-198; decisions 130, 315, 336; PM answers Q1-Q5 approved in decision 419; accepted, Sonnet + Gemini READY)

- **Decision.** Both PowerShell DACL writers (`b3_cluster_smoke`, `knowledge_curator_pin`) now call one stdlib-`ctypes` `restrict_file_to_current_user` in `windows_acl_adapter.py`: handle-based `SetSecurityInfo` with `DACL | PROTECTED_DACL`, one built ACE `(A;;FA;;;<process-token SID>)`, then an exact read-back by the R3 native reader; the callers keep their `SecretLoader` check. No new dependency, POSIX unchanged. Evidence, probes, mutants and audit: [task file](tasks/archive/closed-20261231/R3_SECRETS_DACL_WRITERS_TASK.md); contracts: [note](docs/note/R3-secrets-dacl.md).
- **Parity.** The SDDL equals the old writers' in four starting states (differential test against the legacy writer, one batched child). SYSTEM and Administrators are not granted, as before.
- **Tightening (PM Q1/Q2, approved in decision 419).** A file whose DACL does not grant `SYNCHRONIZE` to its own user (an explicit deny, or a DACL that simply omits the user, such as one holding only an `SY` ACE) now fails closed (`CreateFileW` adds that right); a reparse point, a directory or a link count other than 1 is refused. One fixed message, file untouched.
- **Removed.** `POWERSHELL_DACL_WRITE_TIMEOUT_SECONDS` and the PowerShell helpers left `src`; they live in `tests/unit/legacy_powershell*.py` for the differential and the reader's own tests only.
- **Deviation.** The finish-line check "no `powershell` (any case) in `src`, `scripts`, `tools`" holds for `src` (no hit) and for the deleted names everywhere. `scripts/` and `tools/` still match the word in unrelated agent-workflow tooling (tool guard and monitor, `agy-runner` setup scripts, the `r3_e2e` README's shell snippets); none is a DACL writer, so none was changed. The tracked test `test_no_production_file_references_powershell_or_the_deleted_names` greps `src`, `scripts` and `tools` for the deleted names and `src` also for the word.
- **Risks.** The four evidence builders that hash `windows_acl_adapter.py` (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`) go stale until requalified (nothing regenerated; Q5). Ubuntu import and run, a real file-symlink refusal, and elevated or domain tokens are not proven locally.

## 2026-10-17 R3-SERVICE-RESOURCES S6 cold start and scale-to-zero (R-254, R-255, R-261; decisions 315, 364, 371, 373, 383, 386, 412, 418; pending PM acceptance)

Details: task file `### S6 build (steps 2 and 4)`.
- **Scale-to-zero is a profile choice (decision 418).** `scaling.workload_class` (`latency_gated|batch`), `scaling.min_replicas` and `scaling.idle_period_seconds` are required in every YAML profile and `None` only in memory, all three together (the `drain_deadline_seconds` pattern). `latency_gated` needs `min_replicas >= 1`, `min_replicas <= max_replicas`, and `min_replicas: 0` needs `idle_period_seconds >= 1` (a zero period would stop a process between two requests). No ceiling anywhere. All 50 committed profiles carry `latency_gated` / 1 / 300; the 300 is unmeasured and inert while `min_replicas == max_replicas`.
- **`min_replicas` counts processes, not weights.** Weights still load on demand and unload when the queue drains; a warm model needs its own `warm_pool` profile. For an attached VLM the backend is resident and external, so the count is the gateway only (said in both attached profiles, `configs/README.md` and the `ScalingSettings` docstring). The host files have no `scaling` block (they list member profiles), so they needed no key.
- **Demand gauge.** `service_demand_waiting{service}` counts S3 dispatch runs whose last step was `probe` or `wait` (no endpoint to send to yet). It is computed from live registrations (a run leaves on `send`, `stop`, `abandon_probe`, `close`, a raising step, and at its deadline if its caller vanished), so it cannot go negative or leak. The label is the target service (a closed set of five), unlike the other gauges, whose `service` label is the publishing process, because an autoscaler keys on the service it must start. Its values are the targets' own front labels (`sam3-segmentation`, `qwen-vlm-gateway`, `managed-embedding`, `dino`, `local-editor`; fix round 1, F5), so a scraper joins the demand on a target to that target's own series on one string; the Images Generations client names `local-editor`, the front of the image service it calls (editor routes have no pool yet). Only the correction process passes the process gauge to its front; other services export nothing. Tradeoff: the pools of every service kind report to one process-wide gauge, so a test that builds a pool with `service=` and no private gauge leaves a declared (zero) kind in it; only a front given the gauge exports it.
- **Harness exit 5.** Only exit 0 is a drain and release. An attached gateway counts no cold start (zero counted, figure `null`), so it used to fail `measurement_missing` before the drain and was killed; the harness now drains any service that counted none (never kills it) and reads the exit: 5 is its own cycle status `stopped_resident` (no timings, no GPU claim, run ends), never `measured` and never a cold-start sample of the backend; 0 is `measurement_missing`; other non-zero codes stay `exit_status_nonzero`. More than one counted cold start is still refused before the drain (fix round 1, F2; option (a) chosen over refusing attached profiles at setup, because the exit-5 branch is then exercised on its real producer and the S5 rule "exit 5 is no release" is tested end to end).
- **Bounded JSON.** The harness's service-info read and the probe-file read use `loads_bounded` instead of `json`/`response.json`, so the depth inventory gained two BOUNDED rows instead of two open parsers.
- **Evidence scopes.** `service_cold_start.py` and `service_demand.py` joined the four top-scope manifests (the signal front and the client pools import them); the nine golden profile pins were recomputed with the test's own procedure.

## 2026-10-17 R3-QUAL-SIGNALS qualification fixes found in the 8 GB window (R-254, R-255, R-261; decisions 112, 130, 315, 336, 419; accepted)

Details: `tasks/archive/closed-20261231/R3_QUAL_SIGNALS_TASK.md`, reviews `tasks/archive/closed-20261231/R3_QUAL_SIGNALS_REVIEW.md` (Sonnet and Gemini READY).
- **Served capacity digest.** The FLUX and Qwen HTTP runners hashed `asdict(config)` (with `warm`), while the listener serves `editor_capacity_wire(config)` (without it), so every live FLUX HTTP qualification failed `capacity differs`. Both now hash `editor_capacity_wire`. `warm` stays bound through `configuration_sha256`; a live check of the served residency mode by the HTTP runners stays a follow-up.
- **`signals` in Images Edit service-info.** The S3/S6 signal front added a top-level `signals` block that the closed projection refused, and the readiness loop retried that refusal until timeout. `signals` is now validated with a closed schema built from the producers' constants (`CapacitySnapshot`, cold-start wire keys, `DEMAND_SERVICES`, `StoreInterface`), scanned for the credential and dropped, not persisted (no report schema bump; PM answer Q1). A shape refusal (`ServiceInfoShapeError`) ends readiness at once with the field name; transport, non-200 and truncated reads keep the bounded retry.
- **Rejected:** persisting `signals` (schema `_v8`) — no consumer needs it; cross-checking `signals.capacity` against the top-level `capacity` — follow-up (Q2).
- **Process:** the separate pre-mortem was skipped (PM decision, window blocked); the author's attack catalogue became the attempt-1 tests plus two Hypothesis properties; two fresh reviewers.

## 2026-10-17 R3-WINDOW-D7D8 FLUX global-edit plan and external embedding probe (R-254, R-255, R-258, R-261; decisions 112, 130, 299c, 336, 364(3), 424; pending PM acceptance)

Details: `tasks/archive/closed-20261231/R3_WINDOW_D7D8_TASK.md`, note `docs/note/R3-window-d7d8-embedding-probe.md`.
- **D7.** The shared Images Edit plan demanded a `strength` from the listener's `extension_fields` even for the FLUX global projection, which never takes one (decision 299c); `accepts_strength` now also requires that the binding is not the global projection. Tests call the real plan (the earlier global tests replaced it).
- **D8.** New `embedding-probe` command and `external_embedding_probe.py`: one real probe per the profile's extension policy, evidence written under `runs/` into a new directory, printed path and sha256, no profile edits. The consumer (`load_external_embedding_capability_evidence`) must accept the written bytes before the run reports success.
- **Prompt owner (PM Q1).** A service defaulting to `query` applies the Qwen instruction to header-less documents, so the window knowledge profile uses `server` + `input_kind_header_v1` + `instruction: null`. The tracked `external-knowledge.example.yaml` is still `client` + `forbid`: queued with the tracked-profile follow-up.
- **Rejected:** a default `--probe-text` (hidden default); the probe editing the profile (hidden write); a dummy key under `runs/` (the secret loader accepts only `.secrets/<name>`).
- **Risk:** keyless-listener behaviour with a client bearer key and the 8 GB VRAM sharing during arms are not verified live.

## 2026-10-21 R3-VN-ALIASES-IMPORT labels and aliases for 16 approved concepts (R-225; decisions 130, 434-438; attempt 1, pending PM acceptance and two reviews)

Details: `tasks/archive/closed-20261231/R3_VN_ALIASES_IMPORT_TASK.md`, docs in `docs/knowledge-platform.md`. Nothing was written to the live store.
- **Path.** An ACTIVE concept has no edit route, so `set-concept-labels` writes one ACTIVE-to-ACTIVE revision per concept (labels and aliases only) in one store transaction, behind the `decide` gate (development profile, listed curator, terminal, PIN). The data is a sha-pinned table plus an approval record quoting decisions 436 and 438; both are profile values (`concept_labels`), as are the bounds and the banned aliases.
- **Re-import (Q2).** `infor.txt` stays unedited (ignored user data). The profile table binds the keyword, old or new label, to the fixed concept id, labels and derived `version_id`, so the preflight sees the stored concept as already present. Without the table the same re-import conflicts, which a test pins.
- **Rejected:** a generic "no accent-free alias" rule (it would refuse the approved `Ha Long Bay` and `Landmark81`; the user's exclusions are an explicit list); editing `infor.txt`; a file copy as backup (WAL pages); a PIN flag or environment PIN.
- **Deviation from the pre-mortem:** none of its invariants was dropped except the accent-free rule above. The record-author check of `decide` is skipped on purpose: the new revision is authored by the curator who approves the user's own table.
- **Fix round 1 (reviews: Sonnet F1-F8, Gemini F-01..F-03).** `*.csv text eol=lf` in `.gitattributes` (a CRLF checkout changed the pinned sha; a test pins the rule for both pinned files). `pho bo` dropped: it is accent-free Vietnamese the draft tagged english, decision 436 drops every accent-free alias (PM decision, pending user review); table now 102 aliases, both pins changed. A failed or unverified backup removes its folder. Console and report JSON keep Vietnamese readable. Recorded, not fixed: store-collision check not repeated after the PIN prompt (F3), no `trigram_fold` compare for store collisions (F4).
- **Risk:** the index must be rebuilt and re-embedded after the write (labels are in the embedding text); not part of these commands. A restore needs every store process stopped.

## 2026-10-22 R3 batch 3 merge: route A (W1, W2), run gate, IPv6 canon (R-261, R-225; decisions 112, 113, 130, 315, 365, 434-442; QA fix round 1 done, READY)

- **What merged:** the route-A guard result (component FAIL kept on record), W1 (`concept-pool-v1`, request v3), W2 (pick stage, `ARM_ROLE_WINDOWS`), the `route_a` run-gate check, `canonical_ip_host`. Evidence and findings: [R3_BATCH3_QA.md](tasks/archive/closed-20261231/R3_BATCH3_QA.md); note [R3-route-a](docs/note/R3-route-a.md).
- **Cross-branch contract (checked, not assumed):** the W2 request builder and the W1 service use the same normalizer (`normalize_ingress_text`), job id and `pool_sha256`; the W2 refusal set equals the six codes the service can refuse a v3 keyword with; both overlays validate on `configs/dev.yaml` (guard prompt and v01); a real record of each writer passes the gate. No new code renders an IP host without `canonical_ip_host`.
- **Deviation recorded:** the merge ships with 21 red tests, each caused by one branch alone (W1: a `min()` on one float in `_validate_embedding_retries`, a reader-inventory row; W2: three pins that do not know the new role or fragment). Not fixed in the first pass (brief: integration failures only); fixed in the PM-authorized fix round 1 (W1 `min` shape and a pool-client inventory row, W2 oracle and two sweeps), see the QA file. The pool client's read was proven bounded before its inventory row was added.
- **Rejected alternative:** re-pinning any profile digest. With route A off no digest moved (`test_auto_reference_off_golden` green), so none was touched.

## 2026-10-22 R3-MULTIREF-SIZE per-route `reference_size_policy` (R-261; decisions 315, 447; attempt 1, pending PM acceptance and review)

- **What changed:** every FLUX.2 Klein reference route states `reference_size_policy` (`one_size | per_reference`) next to its cap, on the Images Edit binding and the managed listener (required key, null exactly where the cap is null, binding must equal listener). `one_size` keeps the fail-closed refusal (`reference_geometry_mismatch`); `per_reference` keeps each reference's own size. Under `per_reference` the native-mask adapter installs an instance hook on the pinned `Flux2KleinInpaintPipeline` that preprocesses each reference at its own size. Evidence and design: [R3-multiref-size](docs/note/R3-multiref-size.md), task [R3_MULTIREF_SIZE_TASK.md](tasks/archive/closed-20261231/R3_MULTIREF_SIZE_TASK.md).
- **Deviations and assumptions:** the hook is bound to the LF-normalised SHA-256 of three pinned Diffusers files plus class identity (no site-packages edit, no re-pin); a re-pin fails closed until the hook is re-reviewed. The HTTP report schema is 0.6 (adds the policy). The route capability id includes the policy, so existing reports are stale (they were already stale through `IMPLEMENTATION_FILES`). Qwen is unchanged: upscaling a small reference is upstream behaviour known by code inspection, tested live only in the H200 round.
- **Rejected alternatives:** a global default policy (hidden material default); a subclass of the pipeline (does not cover the loader paths); a Diffusers re-pin (download plus compatibility round); dropping the guard on every route (the inpaint pipeline still crops).
- **Risks:** the VAE encodes N batches of one instead of one batch of N, so GPU outputs of same-size sets may differ in the last bits; mixed-size VRAM and latency are inferred (0.19-0.20 MiB per reference token), not measured. No GPU step was run; the GPU plan (runs A-G'') is in the note and awaits the PM's schedule.
- **Fix round 1 (Sonnet review READY, 5 x P3):** flatten and same-size equivalence tests now run the real pinned `prepare_image_latents` against the unhooked path (a labelled VAE stand-in replaces only the VAE forward); the stale-evidence list is a 13-scope table in the note; the served report schemas moved (served v8, capacity-one v5, global edit v2, TLS v9/v6) and the reader refuses a missing or foreign `reference_size_policy`; PM decision: the external vLLM-Omni bindings (`linux-h200.yaml`, both examples) go back to `one_size` until that runtime's per-reference handling is read from its source (open item in the note; N041 was a summary).

## 2026-10-22 R3 batch 4 integration: reference send (downscale), per-route size policy, fallback prompt preflight (R-261; decisions 55, 59, 315, 437, 439 B, 442, 447)

- **What changed:** three branches merged into `r3-batch4-20261022` (downscale `1267c654`, pf-fallback `d8de50e4`, multiref `bef1d941`). Generation references reach a self-hosted FLUX.2 generator downscaled to the profile's `generation_pipeline.reference_send` bound (correction path's Lanczos; `record.reference_send`; survivors renumbered 1..N; acceptance judges the originals); the Images Edit routes state `reference_size_policy` (`one_size | per_reference`) and the native-mask adapter installs a pinned-hash-bound per-reference hook; the run preflight proves a fallback prompt as the plain prompt or the original plus the recorded roster. Details: [generation pipeline](docs/generation-pipeline.md#reference-send-to-a-self-hosted-generator-r3-gen-ref-downscale-decisions-55-59-447), [QA task](tasks/archive/closed-20261231/R3_BATCH4_QA.md).
- **Interplay defect found at integration (fixed):** the runtime composes the roster from the renumbered survivors, the digest-bound `reference_trim.sent` lists the whole bundle, and the fallback check compared the two, so any dropped reference gave a false `prompt_roster_unbound`. The preflight now binds the roster to the trim less the plan's left-out references and requires the plan to verify against the trim.
- **Also added at integration:** `reference_send_absent` (references sent to a self-hosted generator under a profile that declares the block, no record); `GenerationPipelineSettings` refuses `reference_send.max_decode_pixels` above an enabled client's `reference_generation.max_reference_pixels` (acceptance would otherwise fail after generation); a test that no committed profile pairs a generation `per_reference` with a `one_size` edit binding on one endpoint; tests for the reseed round's sent hashes and for `transmitted is False`.
- **Deviations and assumptions:** the generation `size_policy` and the edit `reference_size_policy` are independent values on different request paths (regular pipeline versus native-mask inpaint pipeline); the committed generation value is `per_reference` in every profile, read from the pinned Diffusers source, not yet run on a GPU. A pre-change job without `lineage.roster` or `reference_send` fails closed.
- **Rejected alternatives:** recomputing the roster from the bundle's original numbering (would name a reference that was not sent); a distinct code for retrieved-but-not-sent jobs (reviewer's optional P3, kept `prompt_roster_unbound`).
- **Risks:** FLUX evidence is stale (`config.py`, `flux2_editor.py` and others changed); the GPU step list is in the QA task; mixed-size numerics, VRAM and latency are unmeasured; the external vLLM-Omni per-reference handling is an open item (bindings stay `one_size`).

## 2026-10-22 R3-ROUTEA-CONTEXT route A sees the keyword's sentence and spends its cap in score order (R-261; decisions 315, 445 A, 446 A; attempt 1, pending PM acceptance and review; merge only after run 439 ends)

- **Built:** the stage fetches every pool first (`pool_concurrency`, retrieval only), ranks usable pools by `order_policy` (`score_desc`: top pool score descending, ties in planner order) and spends `max_calls_per_job` from the top; `context_mode: keyword_sentence` sends the keyword's planner segment (`route_a_context.py`, from the planner's source offsets, no per-language rule); `missing_context` `keyword_only` (committed) or `skip`; record version 2 (new fields, version 1 still parses); prompt `concept_select_guard_pc_r2` (project-side `CONTEXT_REGISTRY`, harness registry and `pc_r1` digest unchanged); run gate proves the profile equality, each sentence (recomputed from the plan text), the rank order and the cap spend; read-only `list_zero_reference_jobs.py`. Run 439's behaviour and bound hashes are unchanged (main overlay values are the 439 ones).
- **PM answers applied:** Q1 pc_r2 added, unmeasured, no separate paid measurement; Q3 global `score_desc` as a profile value; Q4 `missing_context` profile value, committed `keyword_only`; Q5 `pool_concurrency`, today 1.
- **Assumption:** top retrieval scores of different keywords are comparable. The rerun report must show per job whether the top-scored pools were the right ones.
- **Rejected alternatives:** a per-language sentence splitter (violates the language-neutral rule; the planner's `segment_prompt` is reused); storing the sentence in the record (digests plus offsets let a verifier recompute it and keep records small); widening the window by cutting around a recorded window (a verifier must recompute from the keyword span, so `span_start`/`span_end` are recorded); a global tie-break or score normalization (no evidence).
- **Follow-up in the same branch (R3-ROUTEA-REPLY-INVALID, user-approved):** every route-A `reply_invalid` records `reply_failure` (closed code plus a redacted, capped excerpt with sha256; profile value `reply_excerpt_bytes`, committed 512, a PM-changeable choice). Decisions: a route-A wrapper around the SDK client factory (`route_a_reply_capture.py`) names the provider causes and keeps the reply text, so `claude_client.py` and `requirement_planner.py` stay unchanged (fix round 1 reverted the first design, which edited both); the coarse `not_json` is refined by the strict parser on the same text; `refusal` is not a `reply_invalid` cause (it is `claude_refusal`); redaction recognises whole fragments only (partial quotations of the prompt are not detected). Rejected: storing the unredacted reply (prompt echo and credential risk); a free-text reason (not closed). Other `reply_invalid` sites (`generation_reference_verification.py`, `merged_vlm_equivalence.py`) are a follow-up.
- **Fix round 1 (two reviews, PM-read plan):** (1) the long-sentence window used the whitespace nearest the keyword and collapsed to the keyword alone; it now snaps to the farthest word edge inside the window, gives the width the left snap lost to the right edge, and falls back to a mark-safe character cut where no whitespace exists (width is at least the limit minus the longest word and a space; a Hypothesis property pins it, NFD included); a snap never starts or ends on a continuation mark. (2) A sent `caller_enhanced` sentence is recomputed from a plan case `enhanced_prompt` when one hashes to the job's enhanced digest, otherwise the run gate refuses it (`context_enhanced_unverifiable`); a real run has no such row (all committed profiles use `keyword_source: original`). The gate cannot compare the keyword span with the ledger's offsets (the ledger is in the job store, not a gate-readable file); the span stays code-derived. (3) Redaction is one case-insensitive pass over spans of the original text (escaped, upper-case-hex and `\/` forms; a surviving credential shape withholds the excerpt), a sentence as long as the query is redacted too, a reply holding the key in any form stores no text, a version-1 record carries no `reply_failure`, and an excerpt that is credential-shaped is refused by the schema. (4) Hash scopes: `claude_client.py` and `requirement_planner.py` are byte-identical to base, but `config.py`, `generation_references.py` and `concept_selection_prompts.py` sit in all five evidence scopes (gemini-reference, flux-http, qwen-http, served, capacity-one), so a merge stales those five reports whatever else is done; the scope lists also gained `concept_selection_schema.py` and `route_a_credential_shape.py` (the closure test failed without them). `MANIFEST.json` already pins older bytes than base.
- **Risks:** `pc_r2` and the effect of the sentence on false matches are unmeasured; a longer user message raises the Claude input tokens per call (no change to the call cap); a Hangul or Indic cluster that is not marked by a combining mark or jamo could be cut inside the limit window (the cut then falls back on the whitespace edge, but a text without whitespace is only protected for marks, joiners and jamo); the 439 registry ceiling is outside this task.
- **Mutation testing (12 mutants on a scratch copy):** 10 killed at first run; M6 (preflight limit boundary) and M7 (cluster guard) survived and were killed after two added tests; M3 (whole-segment boundary `<=` to `<`) survives as an equivalent mutant (a segment of exactly the limit is cut by the window path to the same text).

## 2026-10-22 R3-PCR2-MEASURE provider-neutral route A and the pc_r1/pc_r2 harness (R-261; decisions 450, 451, 452, 445/446, 315; implementer attempt 1, pending PM acceptance; merge only after run 439 plus one requalification, decision 448)

- **Built:** `route_a_provider.py` puts the route-A model behind one interface chosen by `provider_id` (`claude-api`, the metered arm moved without change; `vlm-role`, a configured VLM role over `AsyncQwenClient`, text only, no ledger). The prompt, strict parser, `missing_context` and `reply_failure` capture are shared; a local record is `experimental_local_route_a` with no arm or window. `pcr2_items.py` and `pcr2_measure.py` freeze 20 items (gold: PM-confirmed `kb-keyword-map-v1.json`, not user-labelled) and judge them with `pc_r1` and `pc_r2` in the separate window 451 (ceiling 1000) behind `--confirm-paid`, `--max-calls`, the profile `call_budget` and the frozen file's sha256. The run gate (`preflight_check.py`) checks a local block without an arm. Excerpt 16384 only in the rerun and measurement overlays (decision 452).
- **Decisions of the implementer:** the harness runs each arm as its own runtime profile (the context overlay makes `pc_r2`), so the decision-423 day cap paces the arms; the replay rebuilds a job-bound validated pool per item (the live pool digest is job-bound and cannot be replayed); a credential-shaped successful local reply is refused whole (`credential_in_reply`), after a probe showed it would otherwise be stored in `reading`; the harness is outside the mypy scope (scripts).
- **Rejected alternatives:** widening window 439 (an opened window cannot be widened, and run 439's evidence stays separate); a second paid arm inside one day (the day cap of 30 holds one 20-call arm, so the PM paces two days unless the user raises it); using the frozen planner output as spans (not available without the planner call; spans are hand-frozen and labelled so); making the merged call, the verifier and the count route provider-neutral here (Q2: follow-up rows F1-F3 with the exact change).
- **Risks:** a local record's `ledger_calls` is an in-process tally (no crash-resume); `pc_r2` accuracy is unmeasured; the item set is small (20 items, 15 gated positives) so a difference of one item is not a result; the gold is the PM's, so agreement with it is not a user-judged intent rate.
- **Evidence:** CPU only, labelled doubles: new 126 + 37 tests, route-A/ledger/preflight/config sweeps (6892 and 1744 passed on the final bytes), `ruff` and `mypy` clean on the changed modules, 9 mutants all killed, `claude_client.py` and `requirement_planner.py` byte-identical to `78ff1049`. `not_run`: `build-items`, `smoke`, `judge`, `report` on real data, CI.
- **Pre-existing miss fixed in passing:** `test_no_committed_profile_or_example_still_declares_the_root_block` failed on the context overlay before this task (a stacked fragment without `enabled`); it now treats every `route-a-*` overlay like the first.

## 2026-10-22 R3-Q2-PARSERS closed failure reasons for the reference verifier and the equivalence check (R-261; decisions 449, 450, 452, 130; attempt 1, pending PM acceptance and review; merge after run 439 with the decision-448 A requalification)

- **Built:** `reply_failure_evidence.py` (leaf): per-role closed code sets, the versioned `RoleReplyFailure` (route A's `ReplyFailureRecord` plus `schema_version` and `cap_bytes`, one subclass per role) and `role_reply_failure`, which takes `(code, text)` from any provider and reuses route A's `redact`, `credential_shaped` and `reply_failure_row` (now `allowed=`). `generation_reference_verification.py`: `parse_verdicts_with_code` (accept set pinned equal to the old parser by a Hypothesis oracle), `ReferenceVerifierError.capture`, `ReferenceVerificationResult.reply_failure`, evidence key `reply_failure`; `failure` string and bundle bytes unchanged. `merged_vlm_equivalence.py` / `merged_vlm_edit.py`: `EquivalenceReplyError.failure_code`, `MergedEditRewriteEvidence.reply_failure` (omitted when None). Two required keys `reply_excerpt_bytes` (`reference_verification`, `merged_vlm`), 512 in the base profiles, 16384 in the three R3 run overlays (decision 452 measurement value, noted in each).
- **Decisions:** provider-neutral seam, no Claude transport (none of the two stages has one; decision 450 says Haiku is only a model name); excerpt only in run-record / outcome evidence, never in the hash-bound bundle (old bundle bytes and hashes identical); one cap per role (each block owns its role's evidence and validates alone); the equivalence role records the finer JSON codes instead of a bare `not_json`; route A's own cap in the two route-A overlays was raised 512 to 16384 as well (452: store the whole redacted reply; PM to confirm). Rejected: copying route A's redaction (drift); a shared top-level cap key (a third home and a cross-block rule); an excerpt inside `GenerationReferenceVerificationRecord` (hash-bound).
- **Risks:** a 16 KiB excerpt per refused reply makes job records larger (bounded by the profile value; lower it from the observed lengths); the redaction recognises whole fragments only; `read_strict_reply` now measures size with `surrogatepass`, so a lone-surrogate reply no longer raises there (route A behaviour change on a malformed input only).
- **Hash scopes:** `merged_vlm_edit.py` and `merged_vlm_equivalence.py` sit in the four evidence scope lists, and those lists gained `reply_failure_evidence.py` and `route_a_reply_failure.py` (the closure test failed without them), so a merge stales the four qualification reports (already in the decision-448 A requalification set); nine profile-digest pins moved by the keys alone.
- **Mutation testing:** 12 mutants on a scratch copy, all killed at first run (focused tests only).
- **Merge into the route-A line (PM, 2026-10-22):**
  - The run-439 overlay `route-a-generation.example.yaml` keeps 512 and carries no `reference_verification` block, as the R3-PCR2-MEASURE pin requires.
  - Both 16384 values (route A and `reference_verification`) live in `route-a-generation-context.example.yaml`, the 446 rerun overlay.
  - `claude-haiku-primary-arm.example.yaml` keeps `merged_vlm` at 16384. It is inert while `candidate_check` is `structured_only`.
  - Fix rounds 1-2 closed the split-key class. The PM accepted after two review rounds (decision 130) on a probe replay; the details are in the task file.

## 2026-10-22 R3-Q2-EDITOR mixed-size case, reference tensor bound, one-time scope parse (R-261; decisions 447, 448 A, 449; attempt 1, pending PM acceptance and review)

- **What changed:** (1) a `per_reference` served report with two or more reference slots must carry a load-verified `reference_mixed_sizes` case (landscape + portrait, own floor-16 size, no pad, no crop); served schema v9, capacity-one v6, TLS forms v10 and v7. (2) `_bounded_tensors` enters `_ReferenceSet`, so reference tensors reach the finite-value scan. (3) The generation-scope closure and its file hashes are computed once per process; the digest is the code loaded at startup. Per request: 8,571 ms before, 0.84 ms after (laptop CPU, 302 files). Details: [R3-multiref-size](docs/note/R3-multiref-size.md), task [R3_Q2_EDITOR_TASK.md](tasks/archive/closed-20261231/R3_Q2_EDITOR_TASK.md).
- **Deviations and assumptions:** the PM wording "old reports stay parseable" is implemented as the existing exact-schema check (an old v8 report is refused as not the current kind; all were stale by hash anyway). The tensor sizes in the report are the driver's expectation from the sent sizes, not an observation. Capacity-one moved to v6 with the shared builder although it can never carry the case. A per_reference route with fewer than two reference slots needs no case.
- **Risks:** the live tensor shape and the mixed-size GPU run are `not_run` (multiref plan runs C and G). Freezing the digest drops the per-request detection of a source file edited after startup (accepted, decision 449). A reference set longer than 16 entries is scanned for its first 16 only (existing bound).
- **Mutation testing (11 mutants on a scratch copy):** all killed; M6 (floor check of the mixed case) survived at first because the dev listener multiple (16) hid it, killed after one added test (`test_a_side_the_pipeline_would_floor...`).

## R3-CEILING-SWEEP C-C (decision 315 / N088)

- Rule, measured platform limits and decisions: [docs/note/R3-CEILING-SWEEP.md](docs/note/R3-CEILING-SWEEP.md); inventory, counts and audit rows: [tasks/archive/closed-20261231/R3_CEILING_SWEEP_TASK.md](tasks/archive/closed-20261231/R3_CEILING_SWEEP_TASK.md).
- Q2: cross-service wire constants keep their value with the mechanism next to them; `MAX_EDITS_PER_EDITOR_REQUEST` is gone and `pin_min_length` is bounded by the vault parser bound `PIN_MAX_CHARS` (128), not a hidden 64. Q3: one-shot repair caps stay artifact-bound with the code location in the comment. Q4: `supported_languages` is a validated code list (profile value `[en]`).
- New `wait_limits.py` joined the `IMPLEMENTATION_FILES` of the Gemini, FLUX HTTP, Qwen HTTP, served and capacity-one top scopes and of `gemini_smoke`; those evidence hashes changed and the PM requalifies them (list in the task file).
- Risk: the language-table check runs only when the language data root is configured (the profile loader does); a bare `PlacementSemanticGuardSettings` built without it checks the code shape only.

## 2026-10-23 R3-VLM-IMAGE-TRANSFER provider-neutral VLM image fit (R-261, R-225; decisions 280, 315, 383, 420, 439, 442; run 439 `req-gen-02`, pending PM review)

- **What changed:** the 4096x2430 reference of `req-gen-02` (2.5 MB JPEG) became an 11.99 MB lossless PNG derivative (15,988,072 base64 bytes), over the Claude snapshot's 10,000,000, so `ClaudeStageClient.prepare` refused it before the ledger and network and `_dispatch` reported only `visual_verifier_unavailable`. Every VLM image now goes through one fit (`image_transfer.py`): unchanged when it fits, else a uniform Lanczos downscale to PNG (aspect within `max_aspect_error`, never an upscale or a crop), else a closed refusal (`image_transfer_unfittable` / `image_transfer_undecodable`). Required profile blocks `claude.image_transfer` and `vision.image_transfer` ([configs](configs/README.md#vlm-image-transfer-keys-r3-vlm-image-transfer-run-439), [note](docs/note/R3-vlm-image-transfer-limits.md)). Claude's single choke point (`_normalise_image`) covers verification, identity, count route, escalation, merged call and planner; the local client fits its three wire paths. Per image and call: original and transfer sha256 and size (Claude receipt `images` manifest; `OwnedRawResponse.image_transfers` locally).
- **Failure reporting:** `VisualVerifierError.reason` (allowlisted closed code, else `transport_error`), `claude_request_refused` for a Claude local refusal (not in `_LOCAL_FAILURE_CODES`, so it is not read as a local-VLM outage), and `VerifierJobRecord.failures`; messages and image bytes never reach the record (test).
- **Classification:** the snapshot's 10,000,000 base64 bytes and 8000 px edge are artifact-bound (documented API limits); the profile bound must fit under them. PNG compress level 6 is protocol-bound. `min_edge_px` 512, `max_aspect_error` 0.01 and the vision `max_edge_px` 16384 are configurable profile values.
- **Deviations and assumptions:** the Gemini diagnostic (`vlm_diagnostic.py`) and Gemini editor are not fitted: evaluation-only, identical images to every arm, own closed 20 MiB inline refusal (PM review pending). `min_edge_px` 512 has no earlier value (proposal, PM review pending). The OCR VLM reader sends its own prepared PNG under its own bounds and is not in scope. Local per-call transfer records are copied into the generation job record (`record.verifier.image_transfers`) and the reference-verification evidence; the correction-flow planner is the residual.
- **Rejected alternatives:** lowering the PNG compress level or switching to JPEG (changes pixels or only moves the bound); a source constant for the new bound (decision 315); cropping or tiling (loses content the verdict is about).
- **Risks:** every config digest and `config.py` / `claude_*` / `qwen_client.py` / `visual_verifier.py` / `generation_verifier_route.py` bound artifact changed, so qualified evidence bound to them is stale (list in the task file, section 10b); a downscaled image may lower VLM accuracy on fine detail, unmeasured.
- **Fix round 1 (after two NOT READY reviews of `7bce296f`; task file 10d):** no original-byte check precedes the fit (the 19 MB lossless 6 Mpx PNG is fitted and sent on both routes; disk reads keep only the 128 MiB memory guard); `I;16*` is rescaled by range, `I`/`F` refused; the original is recorded in the oriented frame by one function on both routes; a set over the total bound is fitted jointly or refused (`image_transfer_total_unfittable`); multi-frame inputs and bomb headers are refused with closed codes (no profile value allows first-frame use: a fidelity change is not a deployment choice); guarded references are recorded; the Claude job record carries the receipt entries; a transfer refusal maps to `visual_image_transfer_refused`, outside the escalation allowlist (decision 456 item 6), so it reserves no paid call. Residual: the Gemini Flash-Lite planner (`gemini_flash_lite_planner.py:232`), editor and diagnostic are not fitted. Observation: Pillow's TIFF plugin reports an already-oriented size (TIFF is not an admitted media type).
- **Fix round 2 (after the delta review; task file 10f):** `image_transfer` joins the count-route identity of both readers (`ROUTE_VISION_FIELDS`, `CLAUDE_ROUTE_FIELDS`), so a count report qualified at one transfer bound no longer attests another; the joint fit water-fills (a small image returns its unused room); the entry names the 16-bit rescale (`tone_transform`); the read guard states its own memory reason and the guarded/boundary/guard lines have killing tests. Risk: stored count reports with an old route digest no longer match (none is bound by a tracked profile).

## 2026-10-23 R3-CONFIG-CLEANUP A4 other bounds, defaults and float finiteness (R-265; decisions 315, 457, 462; attempt 4, pending PM acceptance)

- Rule, sweep results and flags: [docs/note/R3-CEILING-SWEEP.md](docs/note/R3-CEILING-SWEEP.md) (section A4); inventories: [`le=`](tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md) (294 rows, 0 configurable) and [other bounds and defaults](tasks/R3_CONFIG_CLEANUP_BOUND_SCOPE.md) (56 rows); task file: [tasks/archive/closed-20261231/R3_CONFIG_CLEANUP_TASK.md](tasks/archive/closed-20261231/R3_CONFIG_CLEANUP_TASK.md).
- Decisions: the 19 remaining configurable `le=` rows were traced one by one (7 dropped, 9 protocol-bound, 3 artifact-bound); `reference_send.max_pixels` lost its `le=` and the FLUX.2 area bound moved to a pipeline validator; `max_rounds` has no ceiling; the hard-wired 60/20 reference-review ledger ceilings are `review.max_ledger_*`; `scripts/` caps keep only API page sizes, seeds and the Celsius scale. The ratchet now also covers `lt=`, scripts and numeric `Field(default=N)`.
- Finiteness: every float of every pydantic model of the package refuses `inf`, `nan` and a bool (123 fields accepted `inf`/`nan`, 25 a bool before; fixed by `allow_inf_nan=False` in about 45 model configs and `StrictFloat`); a type-based test replaces reliance on the timeout name regex.
- Assumptions and risks: model-level `allow_inf_nan=False` also rejects an `inf` written in YAML for any float of those models (none is used in a tracked profile); every edit to the `image_generation` implementation closure and to `config.py`, `claude_*`, `wp8_*`, `flux2_*`, `qwen21_qualification`, `gemini_*` and the SAM contracts stales qualified evidence bound to them (A2-A4 are one requalification event, list in the task file). Open for the PM: `CorrectionPolicy.max_extra_vlm_calls` request default 1 versus a deployment cap of 0; `ReviewConfig.model_id` single-value pin in `scripts/`.

## 2026-10-23 R3-REFVERIFY-B reference-verifier provider and refill (R-261, R-265; decisions 454, 457, 477; attempt 1, uncommitted, pending PM review)

- **Behaviour:** `reference_verification.provider_id` (`local` | `claude`, required) selects the VLM of the check, independent of `verification.provider_id`; `claude` is the metered arm verifier (new arm role `reference_verify_primary`, granted only in window 439, one counted ledger call each, no local fallback, not attestation). `max_refills_per_concept` (required, committed `1`, `0` = 286b) refills a verifier drop with the next approved same-keyword `dropped_by_keyword_limit` extra; each candidate is verified by its own call before it is sent. Details: [N085](docs/note/N085-generation-reference-verification.md); task file with the pre-mortem map and the Configuration audit: [tasks/archive/closed-20261231/R3_REFVERIFY_B_TASK.md](tasks/archive/closed-20261231/R3_REFVERIFY_B_TASK.md).
- **PM answers applied:** a failed refill call stops refilling and keeps the first round (`refill_verification_unavailable`); a first-round failure or exhausted window makes the whole verification unavailable with the specific reason; EXIF orientation is transposed, not failed; a fresh event loop per Claude call.
- **Decisions of the build:** the optional record fields (`provider_id`, `max_refills`, `refills`) are excluded from the digest at their defaults, so a profile without refill keeps its bundle bytes; the refill rows carry a closed `drop_reason`; preflight reads the A to B replacement from an explicit `verified` refill chain only.
- **Hashed scopes moved:** the settings digests of `configs/dev.yaml` and `configs/linux-h200.yaml` (golden test) and the eight compositions of `test_vlm_provider_neutral.py` (only the two new leaves, proven by a leaf-drop test); the window-439 grants are code-side. Every edit to `config.py` and `claude_*` stales qualified evidence bound to them (see the A4 entry above).
- **Not run:** any live Claude reference call, live refill quality, Windows/Ubuntu CI.

## 2026-10-23 R3-OBJECT-FIT opt-in margin around a replaced object (R-022, R-051, R-193/R-194, R-261, R-265; decisions 473, 474; pending PM acceptance)

- Rule, geometry, refusals, record and requalification impact: [docs/note/R3-object-fit.md](docs/note/R3-object-fit.md); task file [tasks/archive/closed-20261231/R3_OBJECT_FIT_TASK.md](tasks/archive/closed-20261231/R3_OBJECT_FIT_TASK.md).
- Decisions: `correction.object_fit {enabled, factor, per_side_cap_px, keep_aspect}` is required and `enabled: false` in the 12 tracked profiles; the margin is built in provider-neutral `support_assembly.py` (never an adapter); a HOST_SUBREGION target's margin is also clipped to its parent host; a disabled block is normalized to `None` so stored authorization bytes stay unchanged; a fully clipped margin keeps the silhouette and records the reasons.
- Rejected: a dilated silhouette (not measured; the R4/R5 evidence is a box); a source ceiling on `factor` (decision 315); a clamp or silent skip for plural, relation, count, placement and global regions (closed refusals instead).
- Risks: every profile's config digest and the source digests of `config.py`, `support_assembly.py`, `correction_pipeline.py` change, so served evidence bound to them is stale after merge (PM requalifies after run 439); the quality effect of the margin is unmeasured (no GPU run).

## 2026-10-23 R3-FEATURES-E1 request images, canvas, place label, variants (R-260, R-261, R-265; decisions 346, 349, 351, 352, 357, 384, 467; uncommitted, pending PM review)

- Behaviour and codes: [docs/generation-pipeline.md](docs/generation-pipeline.md) (request images), [docs/knowledge-platform.md](docs/knowledge-platform.md) (variants sidecar); task file [tasks/archive/closed-20261231/R3_FEATURES_E_TASK.md](tasks/archive/closed-20261231/R3_FEATURES_E_TASK.md).
- Decisions of the build: `input_image` and `user_references` are consumed (admission no longer refuses them; `text_check` still is); a mask is never a reference (decision 384); the edit flow adopts the (resized) input as candidate 0 with no seed and no generator call, so it needs `n == 1`, correction `after_generation` and no `resume`; `reference_as_canvas` shares that path and the edit-source long side; `reference_long_side: null` refuses an over-bound reference (decision 349); the new labels are job-record annotations (the deliverable label vocabulary is a closed wire set); `variant_ambiguous` is a cap a correction cannot lift. All values are validated profile values with override and refusal tests; `request_images`, `place_identity`, `variant_selection` and `variants_filename` are optional and leave the settings and bundle bytes of a profile that omits them unchanged.
- PM decisions pending user review: `reference_as_canvas` is a separate labelled arm, default off (Q2); strict text is NFC then exact (Q4, E2 scope, not built); the 351 place label is profile-based (roles, landmark names, and from E1b the knowledge concept kind); variant selection reads the whole original prompt, not the keyword's sentence; 2048 for `linux-h200` belongs to the r3-vast-prep merge.
- Hashed scopes moved: the `settings` digests of `configs/dev.yaml`, `configs/linux-h200.yaml` and the two 8 GB generation examples (only `reference_send.reference_long_side`); nothing else (the `reference_send` record body gains the key only when set; untagged assets, bundle entries and drafts serialize as before).
- Not built / not run: see the E1b entry below (the follow-ups were built there, except `input_image` with `user_references`); any live or GPU run; Windows/Ubuntu CI.

## 2026-10-23 R3-FEATURES-E1b follow-ups to E1 (R-260, R-261; decisions 349, 351, 475; uncommitted, reviewed together with E1)

- Behaviour and codes: [docs/generation-pipeline.md](docs/generation-pipeline.md) (request images), [docs/editors.md](docs/editors.md) (route reference long side), [docs/knowledge-platform.md](docs/knowledge-platform.md) (concept kind on the asset); examples, audit and mutants: [tasks/archive/closed-20261231/R3_FEATURES_E_TASK.md](tasks/archive/closed-20261231/R3_FEATURES_E_TASK.md) (E1b).
- Built: edit-flow acceptance gets the retrieved references of the job (never the user's), so an identity requirement is capped `identity_unreferenced` only when none exists; the correction-service Images Edit route takes an optional `reference_long_side` through the same pure function and refuses an over-bound reference when it is absent (a capped route that shrank silently before now refuses; the four committed capped routes state the value); the 351 kind signal reuses the knowledge concept kind, carried as an optional asset, bundle-entry and record field, stamped only when the importer profile sets `stamp_asset_concept_kind`; a landmark inside the original ledger's denied texts (word-bounded, no word list) or under an unproven negative scope is not named.
- Built later in E1c and decision 506 (this E1b entry first recorded it as not built): `input_image` together with `user_references`, including multi-pass and batched edits. The question it raised was: the correction path takes references only as rights-reviewed, requirement-bound automatic references (decisions 4 and 17, the frozen bundle), and `submit_in_process` refuses explicit ids; a user-supplied class with its own binding, rights note and allocation is a new contract. Proposal in the task file: class `user_supplied` bound to the whole job, allocated to every reference-capable edit, user references first, local editors only. The admission refusal `user_references_with_input_image_unsupported` stayed only until E1c.
- Hashed scopes moved: the `settings` digests of `configs/linux-h200.yaml`, `configs/r1-private-flux-evaluation.example.yaml` and the two vLLM-Omni examples (the added `reference_long_side` key); the Images Edit route config dump gains the key only when set. Asset, bundle-entry and generation-record digests move only when an import opts in with `stamp_asset_concept_kind`.
- Behaviour change to review: an Images Edit route that caps references and states no `reference_long_side` now refuses an over-bound reference (`reference_too_large_for_hardware`) where it shrank before (decision 349: refuse under `null`).
- Not run: any live or GPU run; Windows/Ubuntu CI.

## 2026-10-23 R3-QUALITY-FIXES Batch B CPU part (R-261; decisions 475, 481; uncommitted, pending PM review)

- **Edit-proposal pair (8 GB jobs a5, c1, c3; PM reading of "c1/c2" = the `response_validation_failed` jobs of the 8 GB report):** replaying the stored raw replies (`runs/r3-gpu4/20261017-w4/arms/haiku-edit3/*/correction/vlm`) through `parse_edit_proposals` reproduced the refusals. `edit_schema` offers every operation with every scope; the parser refused `whole_image` unless `operation == "none"` (reported as the misleading `global_edit_not_permitted`) and `existing_object` with `none`. A non-repairable `ObservationAuditError` skips the repair call (`qwen_client.py:857-861`), so the job ends as `response_validation_failed`. a5 (a legitimate "indoors" lighting edit), c1 and c3 proposed `whole_image` + `replace`; c2 proposed `existing_object` + `none` for 15 fragment rows. Fix: a whole-image proposal needs a listed operation value and permission, the value is otherwise ignored; `existing_object` with `none` stays refused. Replay after the fix: a5, c1, c3 accepted, c2 still refused. Caveat: c1 and c3 are fragment rows ("Hình ảnh", "và", "một"), so they now reach the editor path instead of stopping at the parser; the planner-side filter of non-visible rows (8 GB report fix 3) is the open root cause and is not built.
- **Strength at 4 steps:** `get_timesteps` starts at `int(steps - steps * strength)`, so any strength in (0.75, 1.0) runs all 4 steps from pure noise (discretisation, not a defect). FLUX candidates now carry `provenance.denoise_schedule` (`requested_strength`, `inference_steps`, `start_step`, `executed_steps`, `effective_strength`), checked against the installed pipeline in `tests/unit/test_denoise_schedule.py`. The strength is never refused (the user's value); profile comments say so.
- **Hashed scopes moved:** `flux2_editor.py`, `editor_contracts.py`, `observation_audit.py` and `config.py` are in the FLUX listener and served-evidence source scopes (`flux2_private_http.py:168-185,399`, `images_edit_served_evidence.py:199,249,421`), so qualified FLUX evidence bound to them is stale until re-qualified (GPU). The FLUX provenance bytes gain `denoise_schedule`; other backends omit it (serializer drop at `None`), so their digests are unchanged. Profile edits are comments only.
- **Fragment rows (PM read, decision 481):** the verdict call's system text gains one language-neutral sentence telling the model to answer "not applicable to an image" for a requirement a picture cannot show (no word list, no knob); its revision is `OBSERVATION_AUDIT_OBSERVE_V02`, the edit call keeps V01, and the Qwen and Claude/Haiku paths share `render_observation_prompt`. That sentence plus the label is the only cause of the verdict-prompt digest change. Existing assembly turns an N/A row into `review` with 0 edits. It ships with the parser change and merges only after GPU check G4 (14 edit prompts: N/A on c1/c3 fragments, none on real rows, over-use rate). **Rejected alternative:** edit a counted or dependent row only when its bound entity row is satisfied; it would block "add 2 cats" when no cat is present, the case that needs an edit.
- **Dropped from this batch:** the box margin (item 2) is object-fit, decision 474, branch `r3-object-fit-20261023`. Task: [tasks/archive/closed-20261231/R3_QUALITY_FIXES_TASK.md](tasks/archive/closed-20261231/R3_QUALITY_FIXES_TASK.md). Merged before run 439 by decision 488; G4 runs in the requalification round right after the merge.

## 2026-10-23 R3-VLMN-R3 `gemini` provider, route A consumer, pinned client (R-261, R-265; decisions 130, 450, 454, 456, 457, 458, 475; A1-A3, pending PM acceptance)

Note: [R3-gemini-vlm-provider](docs/note/R3-gemini-vlm-provider.md); task file: [tasks/archive/closed-20261231/R3_VLMN_R3_TASK.md](tasks/archive/closed-20261231/R3_VLMN_R3_TASK.md).
- Decisions: `gemini` is a registry provider with its own ledger (`gemini_vlm_ledger.py`; the Claude and older Gemini ledgers are untouched), settings (`gemini_vlm`, off when absent) and job manifest; route A is the first consumer. Records keep the lowest version that can name the provider (`gemini` 4, `claude`/`local` 3), so run 439 evidence is byte-identical and no pinned `"3"` changed. The Gemini route-A block repeats no value of the `gemini_vlm` block: it must equal its model and window. A Gemini failure wears `provider_*` codes; `claude_*` stays for provider `claude`. A 5xx, network error or timeout after dispatch settles `ambiguous` (spent). `model_version` must equal the profile model byte for byte, else `model_unverified`. A job id reused under another registered job is `job_not_admitted`.
- Security bug class (decision 130): `GOOGLE_GEMINI_BASE_URL` sends an unpinned SDK client's key to any host. All nine `genai.Client` sites in `src/` now go through `gemini_client_pin.pinned_gemini_client` (origin pinned, `vertexai=False`, foreign host or caller HTTP client refused); an AST ratchet over `src/`, `scripts/` and `tools/` fails on any other way to reach the SDK client class (aliases and `importlib` included).
- A4 review fixes (P2 + 5 P3): redirects were pinned for httpx only, while `google-genai` 2.23.0 sends the async path through aiohttp when it is importable (it drops `follow_redirects`, sets `trust_env=True`); the pin now supplies the async client itself (an `httpx.AsyncClient` with redirects off, which forces httpx) and proves the built client, tested with a fake `aiohttp`. **User decision 479:** `trust_env` is not hard-coded. It is a required `gemini_vlm.transport.trust_env` profile field (bool, no source default; the example overlay says `false`) and a required keyword of `pinned_gemini_client`; `false` keeps `HTTP(S)_PROXY`/`SSL_CERT_FILE` out and pins certifi, `true` lets httpx and the SDK read them (the certifi pin is then not applied), and the origin pin and redirect refusal hold for both. A custom httpx `transport` would have switched the env proxies off (`allow_env_proxies = trust_env and transport is None`), so none is used. The proxy guide is in the note and `configs/README.md`. The other eight Gemini sites now read the same required `trust_env` from their own block (PM follow-up: `editor.gemini`, `requirement_planner.gemini_fallback`, `vlm_diagnostic`, a `kind: gemini` generator entry; `false` in every committed profile; `pinned_gemini_client_from_environment` removed, `pinned_gemini_client_from_options` reads the value the site wrote into both argument dicts and refuses a missing or disagreeing one); nine profile digests and eight composition digests were re-pinned. Key files are also compared by real path and file identity at project resolution. The inline request is checked before key, row and network against 20,000,000 bytes (decision 479: Google writes "20MB" without saying MB or MiB, so the stricter decimal reading fails closed); the shared constant also lowers the diagnostic's `max_total_image_bytes` ceiling, and `dev.yaml` moves 20971520 -> 20000000 (dev digest re-pinned). The key and client stay before the reservation on purpose (setup failure leaves no row); the order is pinned by a test.
- Assumptions and risks: the real `model_version` echo, hosted prices and real error replies are unverified (no live call, decision 365); the 439 harness `pcr2_measure.py` fails closed for `gemini`; `vlm_arm.py` adds a role row but no distinct arm label (open for the PM). The hash scopes of `flux2_private_http`, `images_edit_served_evidence` (served and capacity-one), `qwen21_qualification`, `gemini_reference_smoke`, `gemini_smoke` and `scripts/wp9_gemini_diagnostic.py` now include `gemini_client_pin.py` (and, with decision 479, the edited `gemini_editor.py`, `gemini_smoke.py`, `gemini_reference_smoke.py`, `vlm_diagnostic.py`, `config.py` where they are in a scope): evidence bound to them earlier is stale (the branch merges after run 439).

## 2026-10-23 R3-FEATURES-E3 three-verdict judging report, 342 likeness block, R-259 and 401 plans (R-259, R-261; decisions 342, 401, 475, 489, 493; pending PM acceptance)

Task file: [tasks/archive/closed-20261231/R3_FEATURES_E_TASK.md](tasks/archive/closed-20261231/R3_FEATURES_E_TASK.md) (E3 worker section). Notes: [R3-R259-change-kind-plan](docs/note/R3-R259-change-kind-plan.md), [R3-401-bf16-measurement-plan](docs/note/R3-401-bf16-measurement-plan.md).
- **R-261 report** (`judging_report.py`, `judging_report_html.py`, `scripts/r3_e2e/judging_report.py`, profile `configs/evaluation/r3-judging-report.example.yaml`): one static page per run folder with automatic, PM/agent and user verdicts; a missing verdict is pending, never pass; the PM/agent column never feeds T1-T3; verdict files are bound by `run_id` and `report_digest`; the canvas arm (`reference_used_as_canvas`, decision 493) has its own table; every threshold is a profile value; Vietnamese labels, English code. Page safety: all text escaped, two script elements, no `on*` attributes, a CSP without network.
- **PPUR (pending user review):** the latency percentile is nearest-rank p95 (R-249/285 say p95, R-261 is silent); the generate+edit per-step limit is inferred from the flow total (a total at or under the limit proves each step; a longer total stays pending); images are linked by relative path, not embedded; the 8 GB numbers are report-only (decision 430).
- **342 likeness block** (`likeness_block.py`, `generation_pipeline.likeness`): built on request text, not a planner flag, because planner contract v3 has no `named_person` field and adding one moves every pinned digest. Required block, committed `false` and `[]` in six profiles (their config digests move by this one key); with the block on, a listed name in the prompt or the enhanced prompt is refused `named_person_likeness_blocked` (400) before a job exists. Best-effort, not a safety control. Not covered: Images Edit, aliases and descriptions, a planner-derived flag (needs a user go for the wire bump).
- **Open items:** the driver does not yet write `labels` into `terminal.json` (the cases file carries the canvas label until it does); the page script is not executed by the CPU tests (no JavaScript runtime); R-259 and the 401 flip are plans only, nothing was run.

## 2026-10-28 R3-FEATURES-E1c reference-guided edit (R-261; decision 497; uncommitted, reviewed together with E1/E1b)

- Behaviour, codes and wire: [docs/generation-pipeline.md](docs/generation-pipeline.md) (request images); examples C1-C13, config audit and mutants: [tasks/archive/closed-20261231/R3_FEATURES_E_TASK.md](tasks/archive/closed-20261231/R3_FEATURES_E_TASK.md) (E1c). Supersedes the E1b "NOT built" item above: `input_image` together with `user_references` is built and the admission refusal `user_references_with_input_image_unsupported` is gone as an admission code (it now names the per-editor outcome of an editor that takes no references).
- Built: `user_supplied` reference class bound to the whole job (no rights review, not requirement-bound); `CorrectionHandoff.user_references` -> the correction request's digest-bound `upstream_metadata` declaration (`user_reference_sha256s`, `user_reference_subjects`) plus one `user_reference_image` artifact each (stored before planning); every route attempt re-reads and re-hashes them (`CorrectionRequestAssets.user_references`), `attach_user_references` puts them on the support request (a route-only field like `user_mask`, never in an authorization), support assembly sends them first, then reviewed, then automatic references, with the automatic allocation capped to what is left (`allocate_references(reserved_slots)`).
- Decisions taken without the PM (reversible; each named in the task file): the editor-facing role is the existing `illustration` with a neutral description (PM decision pending user review); the declaration lives in `upstream_metadata` instead of a new request-digest part (the user mask's digest path was not mirrored); a multi-pass or batched edit with user references was first refused rather than approximated (superseded by decision 506: every pass now carries them); a plan-less best-effort edit refuses them. PM answers (same attempt): role `illustration` accepted; the generation-flow correction of a generated candidate now also gets the references, as an optional set (`user_reference_mode: optional` in the digest-bound metadata; an editor that cannot take them runs without them and the route stores a `user_reference_disposition` artifact that the record names `user_references_not_sent`); the multi-pass refusal stayed until the user answered (2026-10-28, decision 506): multi-pass and batched edits now support user references. E1 admission, not decision 497, made `test_e11_reference_refusal[4-202]` fail (hosted-style double without a reference family): the test now names a reference-taking generator.
- Decision 506 (user: "Tui nghĩ nên hỗ trợ nha"): every pass and batched item sends the job's user references first. `run_reference_passes` reserves the user slots before planning (`cap - len(user)`), puts the user ids first in every `ReferencePass.reference_ids` (and in a re-edit round's narrowed scope), dedupes the whole-request reference list by id, and writes `user_reference_ids` into the pass and whole reports; a chain that cannot carry the set refuses labelled before any editor call (`references_unsupported`, `user_references_over_reference_limit`, or the existing no-capacity codes). The old refusal code is removed. A latent single-pass bug was fixed with it: the pipeline's own `_request_binding_problem` did not know the user ids (`CorrectionPipelineInput.user_reference_ids`, omitted while empty). Details, examples C19-C23, mutants: task file "Round 3". Rejected: per-pass partial sends (a set goes whole or the chain refuses). Risk: the whole-manifest dedupe applies to every chain.
- Hashed scopes moved: none. A job without user references keeps request bytes, digest, artifacts, support evidence and authorization bytes (pinned by tests).
- Not run: any live or GPU run (editor capability behaviour is by contract, not by an observed model run); Windows/Ubuntu CI.

## 2026-10-28 R3-CONFIG-499 permissive rights default, automatic placement, labelled partial result, resume-fence P3s (R-261, R-230; decisions 498, 499; pending PM acceptance)

- Task file and audit: [tasks/archive/closed-20261231/R3_CONFIG_499_TASK.md](tasks/archive/closed-20261231/R3_CONFIG_499_TASK.md); docs: [retrieval](docs/retrieval.md#lexical-forms-and-rights-classes), [knowledge platform](docs/knowledge-platform.md#importing-keyword-folders-import-infor), [configs/README.md](configs/README.md).
- **Decisions of the build:** every committed non-evaluation knowledge profile (11) declares `rnd_noncommercial` with all seven uses; the evaluation profiles `r3-gen-8gb`, `r3-gen-8gb-correction` and `r3-concept-cards` keep their restrictive maps. The curator import profile gets a required `cloud_use: denied|granted` (user choice B, Q3): `granted` writes `send_to_cloud: granted` and `cloud_retention_allowed: true`, `denied` is the earlier policy, and a row can never grant `send_to_cloud`. `require_cloud_retention_permission` stays true. The 70 records already imported are not re-imported and stay blocked for all four record-gate consumers (Gemini generator references, cloud editor and cloud verifier bundle projections, automatic-bundle `cloud` destination, production cloud path). **CF-2:** a `granted` import grants every record of that import; the only opt-out is a `denied` import (no per-row field), pinned by a test.
- **Q1 finding:** `placement_approval: review_required` is unchanged everywhere. Automatic ADD already works under it (decision 148: `approved_scope` routes additions to review, `review_required` + `automatic_add` ends `completed_unverified`), so S4 is tests only, limited to the route-`none`/no-independent-verifier case; no decision-148 revision was started.
- **Partial result:** `policy.allow_partial_result: true` in the five committed profiles with automatic review (`dev`, `linux-h200`, `services/correction.example`, `r1-gemini-planner-e2e`, `r1-white-mug-e2e`) and generation `permissions.partial_result: true` in `dev` and `linux-h200`. A partial record is `passed: False` and `corrected` stays False, so it never counts as a pass (CF-9; tests: `test_partial_result.py`, the adapter/stage tests, the CF-10 property in `test_r3_config_499.py`).
- **Digest determinism fix:** `KnowledgeIndexSettings.rights_class_uses` is serialised sorted (`field_serializer` over `canonical_rights_class_uses`); before, a frozenset's iteration order followed the hash seed, so `runtime_config_sha256` could differ between processes and a resume would refuse with `config_changed`. Tested with three hash seeds in subprocesses. Narrowing a map changes the digest, so a job stored under the wider map is refused on resume (CF-3, tested).
- **Spoofed marker (CF-1):** a `license_id` that reads as `rights-class:` after NFKC, casefold and removal of format and whitespace characters, with Unicode dashes folded to `-`, but is not the exact prefix, is treated as a class with an invalid name and permits nothing (fail closed). `Rights-Class:x` used to be an ordinary licence; it is now refused for every use.
- **Resume-fence P3s (Part B):** `add_artifact` refuses on a terminal job (`job_already_terminal`, before the stale-epoch check); a refused write that created its content-named file removes it under the write lock unless a row uses it; `_write_terminal` returns `already_terminal` so `start()` does not list a job a successor ended (an unknown error followed by an already-terminal answer still counts as this writer's row, CF-8); a file removed by a refused writer between the publish and the verify is published again (CF-7).
- **Rejected / residual:** the closed list of Creative-Commons jurisdiction ports (CF-5) is not added: no offline primary source, recorded as an accepted residual in the task file. Re-importing the 70 records was rejected (it needs the curator's decision per record). Merge order (CF-13): T-CFG first; T-PLACE rebases and re-pins the golden profile digests.
- **Risks:** every profile's config digest moved (golden digests re-pinned here); served evidence bound to those digests or to the changed source files (`config.py`, `rights_classes.py`, `generation_jobs.py`, `generation_pipeline.py`, `knowledge_curator_import.py`) is stale. Not run: any live cloud call, Windows/Ubuntu CI, GPU.

## 2026-10-28 T-PLACE post-edit verification of an automatic placement (R-261, R-073, R-193 to R-195; decisions 130, 148, 315, 457, 502; attempt 1, uncommitted, pending PM review)

- Rule, invariant and reason codes: [R3-auto-add.md](docs/note/R3-auto-add.md); task file [tasks/archive/closed-20261231/R3_PLACE_502_TASK.md](tasks/archive/closed-20261231/R3_PLACE_502_TASK.md). Code: new `placement_verification.py` (pure judge, stored-evidence reader, `check_facts`), `PreEditorOutcome.placement_answerers` and `AuditExecution.answerers` (every answering model of the placement, not only the last receipt), `candidate_coordinator._placement_verification`, `automatic_review` (optional `placement_verification` disposition key), `config.PostEditVerificationSettings`.
- Decisions of the build: scope is the stored `AUTOMATIC_PLACEMENT` record without an F4 child (not a result flag); the count is judged only after the placement is verified (a refused placement spends no paid reading); legacy planning evidence with no answerer set is `placement_identity_unbound`; the verifier's normalised model id (NFKC, casefold, no whitespace or `Cf`) must differ from every placing model; `plan_bound` requires the stored plan ids to equal the ledger ids, every stored status in `satisfied`/`violated`/`unverifiable`/`not_applicable` (QA F1/F4: a placer-written `not_applicable` is never an exemption and does not unbind the plan; the required set is every plan id, and the independent report must give it `satisfied`, else `placement_verification_unconfirmed_not_applicable`) and at least one ADD edit; the per-service `placement_mode` and `approved_scope` meaning are untouched.
- Rejected: a load-time check that the listed verifiers include the configured `verification` provider (every committed profile lists the Haiku arm while `verification` is `local`; the arm arrives via overlay or merged escalation); a source ceiling or single-value pin on the verifier list (decision 315).
- Residuals: a quantisation or family alias of the planner model is an admin error (decision 457); no live verifier or editor call ran; G16 relation envelopes and editor-placed mode are outside 502. `test_count_attestation.py` row `placement=True` moved to `test_placement_verification_coordinator.py` (a bare `{}` record is now unbound by design).
- Hashed scopes moved: `config.py`, `candidate_coordinator.py`, `audit_service.py`, `correction_gate.py`, `automatic_review.py`, `correction_production.py` and the five committed profiles change, so config digests and the golden digests of `test_auto_reference_off_golden.py` are stale; per PM answer 7 they are regenerated once after the T-CFG rebase.

## 2026-10-29 T-PLACE-NA the independent verifier judges placer-not_applicable ids (R-261, R-073, R-193 to R-195; decisions 130, 148, 315, 457, 483, 502; attempt 1, uncommitted, pending PM review)

See [tasks/archive/closed-20261231/R3_PLACE_NA_TASK.md](tasks/archive/closed-20261231/R3_PLACE_NA_TASK.md) and [docs/note/R3-auto-add.md](docs/note/R3-auto-add.md).

- Deviation (observation protocol): no new revision label. The schema and system text change only on calls that offer the answer (a listed kind on an edit), so a call without the feature is byte-identical; the `verify.md` header moves `VERIFY_V06` to `VERIFY_V07` (PM-approved, Q5) and the pins were recomputed.
- Assumption: `automatic` on `RegistryResolvedPlacement` is the discriminator between an automatic ADD and an F4 child (both mint the type); it is registry-minted, a bool, never decoded from the wire.
- Missed consumer found by the new coordinator test: `automatic_review._frozen_flags` refused an applicable row answered `not_applicable`, excluding the candidate as `report_unverified`; open rows are now exempt from that equality, and ranking still counts them unmet.
- Residuals: (1) Q3: a planner that types a mood phrase `attribute` keeps the clause required, so the job stays `completed_unverified` (over-refusal, measured by the next live round; the planner is unchanged). (2) Under `full_payload_v06` a reply that answers `not_applicable` on an applicable non-flagged row fails the payload contract (hard failure, still fail-closed) because that protocol cannot read it as `unverifiable`. (3) The verdict text is not interpreted: for a listed kind a `not_applicable` whose evidence describes a violation still passes if the gate, preservation and independence checks pass; the kind list is the control. (4) Pre-mortem row 9: the refusal reason for a same-provider verifier on the NA path is `placement_verification_unconfirmed_not_applicable` (the decision-502 `satisfied` path for that verifier is unchanged).
- No new model, call, timeout, path, device, worker or budget; doubles only, no live verifier call.

## 2026-10-29 T-PROV source and licence entries on every delivered result (R-238, decisions 240, 512; attempt 1, uncommitted, pending PM review)

- Rule, shape and paths: [generation pipeline](docs/generation-pipeline.md#licence-provenance-of-a-delivered-result-r-238-decisions-240-512), [contracts](contracts/README.md); task file [tasks/archive/closed-20261231/R3_PROV_238_TASK.md](tasks/archive/closed-20261231/R3_PROV_238_TASK.md). New leaf modules `licence_provenance.py`, `correction_licence.py`; changed `generation_pipeline.py`, `generation_correction.py`, `auto_references.py`, `auto_reference_evidence.py`, `correction_jobs_api.py`, `rights_classes.py` (`is_rights_class_license`).
- Decisions of the build: the old `_has_duty` (any of licence id, holder, duties) recorded CC0 and every class record; the rule is now "not a class marker and a non-blank duty or a `CC-BY*` id". An edit entry is built from the allocation outcome `sent` of the attempt, so a cap-dropped or refused reference adds nothing. `uses` is additive beside `use` (a legacy entry reads as its one use). The job-level merge happens only when the correction's image is the delivered one.
- Fail-closed choices: an unreadable, hash-mismatched or malformed stored report raises and surfaces as `licence_unreadable: true`; it is never an empty list. A spoofed look-alike class marker still records its duty (over-record).
- Rejected: a schema version bump (decision 512); a structured URL field on the rights policy (needs an importer and bundle change, outside this task); recording the identity judge's views (verification, not use).
- Residuals: "sent" is the allocation outcome in the attempt, not proof the provider received the bytes; no live editor call ran, doubles only. Hashed scopes moved: the changed `src` files re-key served evidence bound to their digests.

### T-PROV fix round 1 (two failed reviews of `01af2f79`; sweep and tests in [the task file](tasks/archive/closed-20261231/R3_PROV_238_TASK.md))

- A claimed pass with no stored edited deliverable now sets `licence_unreadable` (`delivered_licence(..., must_deliver=True)`); malformed stored licence data always raises `LicenceProvenanceError` (type checks in `merge_licence`, `licence_from_summary`, `_collect`; Hypothesis property over arbitrary JSON); multi-pass entries follow execution order; `licence_duties` gets every reference; the dead `edit_rounds` key was removed (no producer: `edit_rounds.py` refuses automatic references).
- PM ruling on the caller `reference_bundle` route: the record branch is unreachable (frozen bundle entries hold rights ids, the correction service has no registry, adding terms would change `reference_bundle_v1`), so the job says `licence_unreadable: true` when the bundle offered the editor a reference. Rejected: a registry read from the correction service (breaks the independent-deployment rule); a bundle schema bump (decision 512).

## 2026-10-29 R3-FEATURES-E2a-E2c text check judge, OCR reader client and `text_verification` block (R-262; decisions 130, 315, 346, 347, 348, 458, 512; uncommitted in the E2 worktree)

- Built: `text_check.py` (judge and `verify_text`), `ocr_client.py` (`ocr-v1` client and blocking adapter), the optional `text_verification` block with `TextReaderSettings`, `ocr_identity_of`, an example overlay. Details, wire rules and verification: [R3 text check](docs/note/R3-text-check.md); keys: `configs/README.md`.
- Decisions of the build: lenient drops `Mn` only after a Latin base (decision 512); a reader that fails, is refused, is incomplete or forges model, reader or identity is excluded and never votes; two readers with one id or identity make the call `unverified`; an absent block is omitted from dumps so no digest moves.
- Found while testing: `OcrResponse` is a strict model, so its JSON array did not validate as a tuple when parsed from a Python object; the client validates the JSON text after a bounded pass.
- Deviation: `text_check` stays refused `text_check_unsupported` (the plan said the admission refusal lifts in E2c). Lifting it before a coordinator stage and an expected-text carrier exist would accept a field and ignore it (decision 315). The five new keys are `known-defect:R3-FEATURES-E2E` rows in the config-effect detector until E2e reads them.
- Risk: E2e needs the expected text from E2d (TEXT requirement kind bound to the T-R259 `text` change kind); E2d waits for T-R259. No live OCR was run.

## 2026-10-29 R3-FEATURES-E2f model-memory pass (no R-row owns it, decision 347 does; decisions 130, 315, 347, 352, 355, 457, 475, 514; uncommitted in the E2 worktree)

See [docs/note/R3-model-memory-pass.md](docs/note/R3-model-memory-pass.md) and [tasks/archive/closed-20261231/R3_FEATURES_E_TASK.md](tasks/archive/closed-20261231/R3_FEATURES_E_TASK.md).

- Built: `model_memory_pass.py` (pure judge, verdict grammar, record binding), `model_memory_stage.py` (call cap, timeout, served-model check), the optional `generation_pipeline.model_memory_pass` block, a new Claude arm role `model_memory_confirm`, the hook in `generation_pipeline.py` before the caps are recorded, the judging-report label count, an example overlay.
- Decision of the build: the waiver removes only `IDENTITY_UNREFERENCED` from `run.caps` before acceptance, so `_verdict_gate` sees one consistent cap set; the record is bound to job, candidates, keywords and confirmer identity and verdict hashes; resume replays it only after re-verification; correction cannot take over a waived pass.
- Decision 514 (user: not strict, default false): `require_distinct_providers` is a required profile value, committed `false`.
- QA fix (decisions 315, 514): the first build read an absent block as off, a hidden default. The block is now required in `GenerationPipelineSettings` (a missing block or field is refused) and the six committed full profiles declare it with `mode: off`, `confirmers: []`, `min_confirmers: null`, `require_distinct_providers: false`; their dumps and settings hashes moved once. Partial overlays inherit it; the example overlay carries `mode: "on"`.
- Hashed scopes moved: four evidence-scope manifests list `model_memory_pass.py` because `config.py` imports it.
- Risks: aliases of one cloud model and local gateways fronting a cloud model are undetectable; recall is not evidence (shared wrong belief). No live call ran; a live Claude confirmer needs a new window decision and the user's per-run go.

## 2026-10-29 T-R259 change-kind permissions and the R-028 calibration binding (R-259, R-028; decisions 130, 315, 489, 512; attempt 1, uncommitted, pending PM review)

- **Built** (decision 512 rulings): [R-259 note](docs/note/R3-R259-change-kind-plan.md) "As built". New pure module `change_kinds.py`; required `policy.change_kind_ceiling` and `permissions.change_kind_ceiling` in every profile (translation of today's flags; `identity`, `age_or_gender`, `expression`, `viewpoint`, `text` off); `CorrectionPolicy.change_kinds` (omitted while empty); planner `change_kind` tag (wire-v5, `REQUIREMENT_LEDGER_V15`); `EditOperation.change_kind` and the gate in the plan validation context; runtime admission refusal; `structure_calibration` for `structure_verified` (R-028).
- **Decisions of the build.** (1) The three flags stay real fields; validators keep them equal to what the ceiling implies (pose/layout entry present, any whole-image entry) in both directions, so a profile cannot say two things. (2) New request and ledger fields are excluded from dumps while empty (precedent `binding_evidence`, `editor_placed_permitted`), so `policy_sha256`, the ledger digest and stored plan bytes are unchanged; only the planner prompt and wire-schema pins moved, by design. (3) The gate lives in the plan validation context and is built from the trusted ledger, never from the model's edit text; `EditOperation.change_kind` is stamped by `observation_audit` as the common kind of the bound requirements, else empty (refused). (4) A negative requirement drops any tag and authorises nothing. (5) A harness invocation with no ceiling builds no gate; an AST test pins that all three production `AuditInvocation` sites set it.
- **Fix round 1** (QA on 45e2866c): (1) the decision-276 repair hold also compares change kinds (atomic, split and entity items), so a repair cannot move an excerpt from a gated to an ungated kind; (2) `AuditInvocation.change_kind_ceiling` is a required field and `UNGATED_CHANGE_KINDS` the named opt-out, used only by the Sprint 4 evaluation builder; (3) a test pins that the gate's request side is the request policy, not the ceiling; (4) R-028 stays a shape check, residual: no calibration report location exists, so `report_sha256` is not yet verified against a file. Negatives stay fail-closed (open choice a); `EditOperation.change_kind` stays optional on the model-facing schema (open choice e).
- **Rejected:** a keyword table or per-language lexicon for kinds (R01, multilingual); splitting a mixed-kind global requirement in the assembler (refused `change_kind_binding_ambiguous` instead); defaulting a missing ceiling to today's flags (decision 315: refused at load).
- **Risks / open:** a 2B planner mis-tagging a kind produces a refusal (fail closed), never a grant; the live effect of the tag is `not_run`; a violated "no X" requirement is refused `change_kind_not_permitted`; a legacy full-plan audit without a ledger is refused `change_kind_untagged` once a ceiling is set.
- Evidence: unit tests only (`test_change_kinds.py` with Hypothesis, `test_change_kind_plan.py`, `test_change_kind_config.py`, runtime admission tests); no model, GPU, network or paid call. Checks and mutants: [task file](tasks/archive/closed-20261231/R3_R259_TASK.md).

## 2026-10-29 F-REMOVAL: the planner's `requested_edit` flag on a negative item (R-259, R-262; decisions 130, 514, 315; PM rulings pending user review; uncommitted, pending PM review)

- **Built** (PM rulings Q1-Q3, option b): a negative item may carry the planner-set strict boolean `requested_edit` (wire `requirement-planner-wire-v6`, prompt `REQUIREMENT_LEDGER_V16`); omitted while false so every stored ledger digest is unchanged. Contract text: [REQUIREMENT_PLANNER](contracts/REQUIREMENT_PLANNER.md), [AUDIT_PLAN](contracts/AUDIT_PLAN.md); design and gaps closed: [task file 3d](tasks/archive/closed-20261231/R3_R259_TASK.md).
- **Invariant.** An edit bound to a negative is authorised only if every bound negative is flagged with a kind in `ALLOWED_NEGATIVE_CHANGE_KINDS` (`object_remove`, `object_replace`, `text`) and the edit's operation is `remove` or `replace` (`NEGATIVE_LIFT_OPERATIONS`), plus the unchanged tag, scope, ceiling and request checks. A repair may keep a flag but never turn one on, also after an unreadable first reply (the cost is a review, never a grant). The merged-VLM equivalence check compares the flag. A plain "no X" (decision 514) and the count-removal path are unchanged.
- **Decisions of the build.** (1) A flagged negative of any other kind is demoted to a plain unflagged negative at binding instead of failing the ledger: it can only lose authority. (2) A flag on a non-negative item is a validation error, so the whole reply is refused and repaired. (3) Two items with the same span and different flag or tag reuse `change_kind_conflict`, so no attribution row is added. (4) The classification of the new literals: `ALLOWED_NEGATIVE_CHANGE_KINDS` and `NEGATIVE_LIFT_OPERATIONS` are safety-bound, the wire/prompt identities protocol-bound, the probe list test-only; no profile value is added (Configuration impact: None).
- **Rejected:** (a) a keyword or verb table for removal in any language (multilingual, decision 315); (c) typing the order as an affirmative event only (it does not reach a negative-bound edit and leaves the model free to drop the negative).
- **Risks / open:** the live effect on the local 2B planner is `not_run`; the pre-registered 30-prompt probe (`scripts/removal_flag_probe.py`, `tests/fixtures/removal_flag_probe_v1.json`, English, Vietnamese, Japanese) and the round-504 evidence wait for a PM-scheduled GPU slot. A weak planner that never flags leaves today's refusal; a weak planner that over-flags is bounded by the allowlist, the operation, the ceiling and the request grants, and the probe's pass rule is zero false flags.
- **QA round 1 (F1 P1, F2 P3).** The repair hold existed only in the planner service; the merged-VLM Claude escalation (`per_request`, `primary_vlm_route`) repaired through `_accept(hold=True)`, which checked verdict loosening only, so a strict repair could turn the flag on. Fix: one shared hold, `flagged_negative_spans` and `repair_raises_edit_flag` in `requirement_ledger.py` (a repaired flagged negative must lie inside a span the first reply flagged), used by the planner `_hold_repair_to_first_reply` and, through `repair_flag_refusal`, by `_accept(hold=True)` (closed code `repair_raised_edit_flag`; after an unreadable first reply no flag may appear). Containment, not overlap, so a repair cannot flag a broader span. Class sweep and per-path tests: [task file 3f](tasks/archive/closed-20261231/R3_R259_TASK.md). The model-facing repair prompt is unchanged (the hold is application-side).

## 2026-10-29 T-AUTO-GAPS D1+D2 planner clarification and the failure-exit audit (R-260, R-070; decisions 130, 315, 512; attempt 1, uncommitted, pending PM review)

- **Built (D1).** Planner wire `requirement-planner-wire-v6` / prompt `REQUIREMENT_LEDGER_V16`: an optional `clarification {interpretation: usable|none, question}` (payload contract stays v3, absent while unused, so stored ledger digests are unchanged). Required `correction.clarification {enabled, max_question_characters}` in the 12 correction-capable profiles (`true`, `200`). The gate honours the field only when the profile enables it, the ledger is COMPLETE and TRUSTED and the question fits (a longer one is ignored, never cut). `none`: the gate ends before the audit call; the runtime settles gate G04 `request_ambiguous` (FAILED, the question is the result). `usable`: the job continues and a would-be pass becomes G22 `interpretation_unconfirmed` (`completed_unverified`, label `unverified`) with the question beside it. The question is a stored `CLARIFICATION` artifact (`correction-clarification-v1`) and the job receipt carries `clarification` in exactly those two cases.
- **Decisions of the build.** (1) No new gate and no new job state: G04 and G22 already mean these outcomes, so the A1 sweep and `AUTOMATIC_GATES` are unchanged. (2) An over-limit or untrusted-ledger question is ignored (fail closed, advisory field only). (3) A stored record that does not match its job state or vocabulary reads as absent. (4) The generation-side passthrough of the question is not built (listed `not_run` in the task file). (5) Digest pins of four suites moved by the new required block alone; recomputed with each test's own procedure, and deleting the block reproduces the old pin.
- **D2 audit.** [Task file](tasks/archive/closed-20261231/R3_AUTO_GAPS_TASK.md) lists every exit from three scans (gate table, AST scan of direct FAILED/TIMED_OUT writes, generation decision functions). One hole fixed: an automatic result bound to another job wrote FAILED directly and dropped an earlier route's retained candidate; it now returns through G14. Held for the PM, not changed: G34 `route_refusal` ends FAILED even if an earlier route kept a candidate (hard-refusal rule).
- **Rejected:** a new `needs_clarification` job state (violates R-070); cutting an over-long question; keyword rules for ambiguity (multilingual).
- **Risks / open:** a 2B planner may over- or under-use `none` (live effect `not_run`); ignored local profiles (`*.local.yaml`) without the new block are refused at load.
- Evidence: unit tests only (new `test_clarification_*.py`, `test_failure_exit_audit.py`); no model, GPU, network or paid call. Checks and mutants: [task file](tasks/archive/closed-20261231/R3_AUTO_GAPS_TASK.md).

## 2026-10-29 MERGE-1029c: F-REMOVAL and D1+D2 planner revisions merged into one wire-v7 / prompt V17 (R-260, R-070, R-259; decisions 512, 515, 516, 522; no new decision; uncommitted, pending PM review)

- **Why.** Both entries above took the next planner revision for their own change (each called it wire-v6 / `REQUIREMENT_LEDGER_V16`), so they conflicted textually and could not both be V16. Neither draft was ever released alone. The merge is one new revision, `requirement-planner-wire-v7` / `REQUIREMENT_LEDGER_V17`, payload contract still "3", carrying both: the optional `requested_edit` on the dependent negative branch and the optional root `clarification`. Every "v6 / V16" in the two entries above names its own draft; current text is in [REQUIREMENT_PLANNER](contracts/REQUIREMENT_PLANNER.md) and [prompts/README](prompts/README.md).
- **Resolution.** Prompt text keeps the F-REMOVAL `change_kind` / `requested_edit` sentences first and the clarification sentences second; the contract and prompt docs keep both paragraphs (the older v5 sentences the clarification side repeated are kept once, in their F-REMOVAL form). `requirement_ledger.py` takes both imports (`unicodedata`, `Iterable`). Literal sweep: source, tests, probe fixture and script, prompts, contracts, `docs/note`; task files and the two notes entries above stay as written (history).
- **Pins.** No profile or stack digest moved by the merge itself: F-REMOVAL moved none of the four digest-pin suites, and the merged digests equal the D1+D2 ones. Against the F-REMOVAL parent every pin differs by the required `correction.clarification` block alone (digest minus that block equals the parent pin); the run-439 pinned overlays and the 412/429/439/451 manifests are byte-identical. Detail: [task file](tasks/archive/closed-20261231/R3_AUTO_GAPS_TASK.md).
- **Interactions tested** ([test_planner_v7_interactions.py](tests/unit/test_planner_v7_interactions.py)): a repair carrying a clarification cannot raise a flag (planner service, both providers, and the merged-VLM Claude repair, both triggers); a flag survives a repair only inside a first-reply flagged span, whatever either reply asked; a flagged negative with an honoured `none` question ends `request_ambiguous` before the audit call; a `usable` question leaves the flag untouched. Live behaviour of the combined prompt on the local 2B planner is `not_run`.

## T-AUDIT-NEUTRAL: provider-neutral audit stage (R-261, R-236, R-262; decision 555; attempt 1, uncommitted, pending PM review)

- **Decision:** the audit stage is selected by the validated profile key `requirement_planner.audit_provider_id` (`local`, `claude`, `gemini`) and runs through the one `QwenAuditService`; Claude and Gemini are adapters with exactly one counted call per stage and no repair. A neutral `audit-execution-v2` receipt (provider, per-call model identity, prompt revision, request and response hashes, artifact) is verified by one function for every consumer; the Qwen v1 receipt is untouched. Detail: [note](docs/note/R3-audit-neutral.md), [task](tasks/archive/closed-20261231/R3_AUDIT_NEUTRAL_TASK.md), [pre-mortem](tasks/archive/closed-20261231/R3_AUDIT_NEUTRAL_PREMORTEM.md).
- **Scope change 2B (PM):** editor-placed ADD, automatic count removal, placement planning, region re-plan and auto-reference placement receipts work with every provider and are tested with Claude and Gemini doubles; nothing was silently refused.
- **Pre-mortem corrections taken:** guards key on `audit_provider_id`; per-call `model_id`; fixed stage sequences per protocol; artifact names derived from stage, position and hash; a v2 receipt with `local` refused; verification uses the verifying profile's audit provider; the reviewed-authorization missing-receipt path closed; new binding keys omitted when `None`; the extra-call limit enforced for cloud audits; a finite audit limit below the protocol's call count refused at load; capture names carry the provider and are ASCII-safe for lone surrogates.
- **Found and fixed on shared code:** the Gemini schema projector refused `prefixItems` and an integer `const` (both used by the placement and edit-proposal schemas); `gemini_vlm_provider._reply_text` raised `UnicodeEncodeError` on a lone-surrogate reply text. A new bounded JSON read in `audit_provider_clients.py` is listed in `tests/fixtures/r3_depth_inventory.json`.
- **Pins moved:** the two new required planner keys move every resolved profile digest; the digest-pin suites were re-pinned with old to new proof (the pin differs from its parent by the two new blocks alone).
- **Reported gaps (not among the five features):** auto-reference inline and negation judges stay on the local VLM; a reviewed fork of a Claude- or Gemini-audited plan is refused with `fork_parent_audit_provider_unsupported`; the verifier cannot cross-check edit presence against the plan (a trailing-call drop is a valid sequence); no overlap check of the audit capture directory with `claude.evidence_directory` or a job `vlm/` directory.
- **Evidence:** CPU tests with labelled doubles (scripted SDKs, real ledger files); no live call, no network, no GPU. The PM runs the demo with the audit on Claude in the local demo profile only, after merge.

## T-VLM-EDIT-NEUTRAL: provider-neutral edit permission, window and attesting verifier (decisions 526-528)

- **Decision:** the edit-cloud gate, the per-decision window and the attesting post-edit verifier read the profile's window through `provider_windows.py` (adapter table `EDIT_ADAPTER_ROLES`, closed refusal reasons) instead of a Claude literal; the edit verifier is booked as `verification_primary` in the planner's window ([note](docs/note/R3-vlm-edit-neutral.md), [task](tasks/archive/closed-20261231/R3_VLM_EDIT_NEUTRAL_TASK.md)).
- **PM decision pending user review:** the four byte-pinned legacy windows (412/429/439/451) are exempt from the load-time "listed placement verifier differs from the arm model" check and never grant the edit verifier; the committed `dev` stack lists Haiku as a placement verifier and cannot load otherwise (83 failures). The run-time placement judgement (decision 502) still refuses that pairing, so it never attests.
- **Deviation from the review's suggestion (F4):** the evaluation-purpose Claude verifier stays guarded by the loader only; the run-time branch is not re-checked against a declared window (residual, loader path closed). A non-Haiku explicit edit-window example overlay is not shipped (needs a decision and a v2 manifest).
- **Rejected:** relabelling every ledger error as `window_exhausted` (review F2): only a ceiling that admitted nothing leaves the edit unverified; other ledger errors stay failures.
- **Evidence:** CPU tests with labelled doubles; 8 + 3 targeted mutants killed; no live call, no GPU. Gemini edit planner/verifier adapters: `edit_provider_unsupported` until T-GEMINI-EDIT-VLM.

## T-GEMINI-EDIT-VLM: Gemini as edit planner and attesting edit verifier (R-263, R-261, R-236, R-244; decisions 526, 528, 456, 454, 502; attempt 1, uncommitted, pending PM review)

- **Decision (user 526, applies to every VLM provider):** Gemini plans an edit through the merged VLM call (stage `edit_planner`, merged route label `gemini`, additive to `local`/`claude`) and attests the post-edit result through the verifier (stage `edit_verifier`, evidence source `gemini_live`), both booked in the one `gemini_vlm.window`; the verifier call is reserved before dispatch and a repair is its own call. Stored `claude_calls`/`claude_failure` field names and the Claude literals are unchanged. Route-A concept selection still never attests ([note](docs/note/R3-vlm-edit-neutral.md), [task](tasks/archive/closed-20261231/R3_GEMINI_EDIT_VLM_TASK.md)).
- **Decision:** `gemini_vlm.edit_planner.repair_attempts` (0 or 1) is a profile value declared exactly when the stage is listed (`GeminiVlmModel.stage_only_fields`), not a hidden 0 in the composition. `stage_limits` must name exactly the listed stages; `max_calls_per_job` must hold plan + repair + verification.
- **Decision (PM ruling Q2):** the legacy Gemini planner surfaces stay refused for `allow_cloud` edits by surface (`LEGACY_UNMETERED_PLANNER_MEMBERS`), even when a granting window lists `gemini`; a window that lists only route-A concept selection is `no_window`.
- **Deviation:** `minItems` joined the local-only schema keywords of the Gemini projection (the merged schema was refused otherwise; `maxItems` stays on the wire, so the bound is checked locally on the reply). The verifier's frozen (mappingproxy) schema is thawed before projection.
- **Defect found late (sweep):** the `gemini` verifier rule row made `configured_verifier_rule("gemini")` non-None, so a placement verifier and a reference verifier named `gemini` loaded silently. `config.py` refuses both by name (no placement or reference adapter).
- **Rejected:** a Gemini verifier for generation or reference checks (no pre-registered evidence shape); a hard-wired repair count; relabelling window refusals as failures (they leave the edit `unverified`, provider-neutrally, never a pass or a fallback).
- **Evidence:** CPU tests with labelled doubles; 13355 passed, 5 skipped, 0 failed over the named sets; 16 mutants killed; Hypothesis `ci` and one `explore` run; ruff, `ruff format --check`, mypy strict clean. Four evidence-scope manifests gained 8 modules (closure equality).
- **Residuals:** no live Gemini call (paid smoke needs the user's per-run go, decision 365), so structured-output behaviour of this model for the merged and verifier schemas is an assumption; the job manifest `configs/evaluation/gemini-edit-vlm-jobs.json` and its sha are PM-registered (overlay ships a zero placeholder and `enabled: false`); tracked-config tests see the overlay once committed.

### T-GEMINI-EDIT-VLM fix round 1 (review F1 P1, F2 P3, F3 P3)

- **Defect F1 (class: attester authorization never read on the edit path):** `verification.attesting_providers` was read only by the generation COUNT gate (`generation_acceptance._count_row_attested`), so on the edit path an unlisted verifier of any provider attested. Decision 537 (option A, every provider): the one check is `verifier_may_attest`. `PipelineVisualVerifier` takes the required keyword `provider_attests` (the factory passes the profile's verdict for local, claude and gemini); when it is false, `_verify` raises `VisualVerificationUnverifiedError("verifier_not_listed")` before any call, `complete_inline` refuses, and the pipeline records the edit as unverified (never a pass, no other verifier). The loader refuses an unlisted `gemini` verifier (it only verifies edits) and a `count_verification.claude` counter without `claude` listed. Claude and local profiles still load, so the byte-frozen 412/429/439/451 stacks keep loading.
- **Decision (537, explicit approvals, nothing frozen edited):** the decision-527/528 Claude edit attester is written into `attesting_providers` in the `edit_window_raw` test profile and in the new overlay `claude-edit-attest.example.yaml` (`[local, claude]`, edit profiles only). Stopped for the PM: the frozen stacks 439/451 (`claude-haiku-primary-verifier.example.yaml`, sha ff9cf0bb...) over `dev` list `[local]` and now give an unverified EDIT result with `verifier_not_listed`; their generation behaviour is unchanged (the listing is not consulted for ordinary generation rows, and adding `claude` to `dev` would let a bound Claude qualification attest COUNT rows, contradicting the tested decision-309 behaviour). The git-ignored local smoke profiles of decision 527 need `claude` added by their owner.
- **Finding F2 (disproved as stated):** `fit_encoded_image` forwards an image that fits the transfer bounds byte for byte, EXIF tag included; `exif_transpose` runs only on the re-encode path, so it does not make a preflight unnecessary. Added `VisualVerifier._gemini_preflight` (cloud policy, no guarded automatic reference, canonical orientation; closed `gemini_*` codes). `_claude_preflight` is untouched.
- **Finding F3 (proved, no code change):** no route-A selection schema carries `minItems` (so the shared projection changes nothing for it); `concept_cards.card_response_schema` is no input of any VLM route and `parse_card_response` re-checks the exact caption count.

### T-GEMINI-EDIT-FIX2 (fix round 2 of 3; decision 537 on every attesting path)

- **Defects (class: a verdict trusted without the provider being listed):** F1 the decision-236 Claude escalation returned a trusted Claude edit verdict with `claude` unlisted (`visual_composition._verify`, factory); F2 generation ordinary rows (`generation_acceptance` pass check) and the reference verifier read no list. Fixed as one class: load refuses `claude.escalation.roles.verification` (edit and generation share the flag) and a running pipeline's `reference_verification.provider_id` when unlisted; `PipelineVisualVerifier(escalation_attests=...)` refuses an escalation for an unlisted `claude` (visible `ValueError`, the factory computes the verdict); `judge_candidate` checks every verifier behind a report (a merged escalation report holds two) against the gate's list and ends `completed_unverified` with `verifier_not_listed` (`CandidateVerdict.verifier_listed`, fail closed, no gate = nobody listed); `reference_verifier_from_settings` and the Claude reference composition refuse an unlisted provider (the model-memory confirmation keeps its own confirmer list). F3 rotated-reference preflight test added.
- **Decision (537, approved behaviour written explicitly):** `claude-escalation` and `claude-merged-escalation` overlays carry `verification.attesting_providers: [local, claude]`; `claude-edit-attest.example.yaml` (applied last) is the explicit listing of the Haiku generation stacks 439/451 (decisions 412, 423, 439, 478, 491) and the edit smokes (527, 528). The 412/429 arms verify locally and need nothing. Not done and left for the PM: git-ignored local profiles (`r3-smoke517-*.local.yaml`, decision 527 edit-vn-02) need `claude` listed by their owner; no committed profile names an attesting verifier that no decision approved.
- **Evidence moved (recorded):** one pin moved, `claude-escalation` resolved stack `7bb6770e...` -> `6dacb044...` (one leaf, `verification.attesting_providers`; reverting it reproduces the old pin, test `test_writing_claude_into_the_list_moves_a_stack_by_that_one_leaf_only`). Two pins added, none moved: `439-attest` `4c6d1795...` and `451-attest` `59d7562b...` (reverting the leaf reproduces the 439 and 451 pins). The byte-frozen overlays (`PINNED_OVERLAY_SHA256`) are untouched. COUNT behaviour of 439/451 is unchanged: no qualification is bound (`use: qualify_only`), so a COUNT row stays unverifiable even with `claude` listed.
- **Known effect:** a profile that lists only `[claude]` (no `local`) while running a local reference verifier is refused at load; the primary-unlisted guard in `_verify` still stops the window-routed escalation too (conservative).

## 2026-10-30 R3-FEATURES-E2d expected-text carrier, merged with T-PLANNER-OBS (MERGE-E2D; R-262, R-261, R-259, R-263, R-028; decisions 514, 515, 524)

- **Built (E2d):** `text_carriers.py`, `text_expectations.py`, the carrier binding in `requirement_ledger.py` (`unbound_text_items`, `text_unbound`, `resolve_planner_credit`, `TextBaseline`, `carry_unbound_text`, `repair_changes_text`), the repair hold on the planner service and the merged route, the optional `expected_text` request field (refused in production until E2e), `text_verification.max_expected_texts` / `max_expected_text_characters`, planner prompt `REQUIREMENT_LEDGER_V18` text sentence. Docs: [R3 text check](docs/note/R3-text-check.md), [contract](contracts/REQUIREMENT_PLANNER.md), [prompt guidance](prompts/vlm/requirement-planner.md).
- **Merge with T-PLANNER-OBS (the two conflicted files):** both sides kept. One resolver core `_resolve_planner_reply` returns bound items, issues, credited spans and the trace; `resolve_planner_payload` (2-tuple), `resolve_planner_payload_traced` (trace) and `resolve_planner_credit` (credit) keep the parents' signatures. `text_unbound` joins the single `PlannerIssueCode` (non-blocking); the duplicate definition of E2d was dropped. Without that value `PlannerDetailIssue(code="text_unbound")` fails validation inside `analyse_planner_reply` and a reply with an unbound text would crash its attempt: a defect of the plain union, found by reading, pinned by `test_planner_obs_text_paths.py`.
- **Decision (PM answer 1):** a skipped ambiguous present text is an unlocated detail item (length and sha256, no span, no text) and its `text_unbound` issue names the item (`item=index`, never rendered into a repair prompt). Rejected: recording the first occurrence as its span (it names a place the resolver refused). The item span of a bound carrier is its final span, after the relocation.
- **Decision (PM answer 2):** the closed code set only grew; no schema or contract version moved; stored attempts that predate the code load unchanged (tested). No contract schema file pins the code set.
- **Planner prompt budget:** root's T-PLANNER-OBS changed no prompt text; headroom is 307 bytes on all 14 committed profiles with vision, planner, context size and slots, measured after the merge (`.tmp/merge-e2d/headroom.py`). No further condensing.
- **Pins:** no pin moved. Root declared no digest-bearing block (its profile yamls and pin tables equal the merge-base's); E2f/E2d's declared block is `generation_pipeline.model_memory_pass`. Three-way proof on 33 pin rows (golden, object-fit, call-limit, VLM-neutral): dropping it reproduces the merge-base pin, dropping nothing reproduces the E2d-side pin, dropping only it reproduces the root-side pin. Overlays and manifests byte-identical before and after.
- **Residuals:** live planner effect of V18 `not_run`; a text piece repeated verbatim stays ambiguous; E2e wires the stage and `expected_text` admission.

## T-LEGACY-GRANTS-DATA: the legacy arm grants leave the source (R-263, R-028; decisions 529, 530)

- **Decision:** `LEGACY_ARM_GRANTS` (windows 412/429/439/451) is the sha-pinned data file `src/image_correction/legacy_arm_grants.json`, read when `claude_settings` is imported (`read_legacy_arm_grants`, pin `LEGACY_ARM_GRANTS_SHA256`, artifact-bound; package data in `pyproject.toml`). A missing, unreadable, altered or malformed file raises `LegacyArmGrantsError` at import; there is no empty-table fallback. The roles per window, the placement-rule exemption (529) and the edit verifier's absence are unchanged ([task](tasks/archive/closed-20261231/R3_LEGACY_GRANTS_TASK.md)).
- **Kept byte-identical:** `claude_arm_manifest.py` (its base-ledger pin test passes); the module-level name `LEGACY_ARM_GRANTS` stays, now built by a call. A new window never edits the file: it writes `granted_roles` in its profile.
- **Evidence scope hashes moved (only `claude_settings.py` differs in each; old/new/diff in the task file):** `flux2_private_http.IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES`, `images_edit_served_evidence` `MICRO_BATCH`, `CAPACITY_ONE` and `GLOBAL_EDIT`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`. The data file is bound transitively: its digest is a literal in `claude_settings.py`.
- **Evidence:** CPU tests only; 7 targeted mutants killed; no live call, no GPU, no paid call.

## 2026-10-30 T-RETRIEVAL-UNTRUSTED approved references while the planner ledger is untrusted (R-261, R-029, R-234, R-259; decisions 130, 315, 457, 531, 532; attempt 1 + fix round 1, Gemini + Sonnet PASS, delta re-review PASS)

- **Why:** smoke 517 `gen-vn-02` reached generation with 0 references because an untrusted ledger skipped retrieval, `reference_items` and the roster; standing rule S25 says "references 0 = pipeline bug" and the user chose hybrid BM25 + dense retrieval (decision 531). Answers (decision 532): a concept found by several windows is sent once; a negation judge `unknown`, failure or timeout retrieves nothing for that keyword (cap `negation_scope_unproven`); the block is on in every committed profile whose retrieval is not off.
- **Design:** `generation_untrusted_keywords.py`. The keywords are the `word_windows_v1` SEGMENTS of the raw prompt (clause-level kept spans after the denial-cue scopes), not every window: this bounds the judge input at `untrusted_ledger.max_keywords` and matches the existing "prompt and segments" lexical design. Each query is the service's normal form (`normalize_ingress_text`), the roster subject is the cleaned segment (`_subject`: no number tokens, longest prefix passing `generation_subject_is_safe`). A new `surface_refusal` runs the keyword gate's surface rules without its numeral and deixis rules (those would refuse "Một bát phở"). One text-only judge call (the reference-verifier VLM callable, inside `deadlines.retrieval_seconds`) answers `affirmed | negated | unknown` per segment with a digest-bound strict reply; only `affirmed` is requested (`unknown_policy: exclude`), `negated` always excludes. Scripts the cue tables cannot read go to the judge (S27, no per-language word list).
- **Job outcome:** the ledger cap stays and acceptance refuses an untrusted ledger (`generation_acceptance`), so the job is `unverified`, never a pass. No enhancement, no route-A pick (record `concept_selection: skipped`, `ledger_untrusted`), no merged-verdict apply; the roster is appended by code (`untrusted_prompt` stage, no `enhancement_timeout` cap), references are sent as `kb_references`, and the verifier sends no ledger requirements and never refills a `drop_conflict` for an untrusted ledger.
- **Pre-mortem (Gemini, `.tmp/retrieval-untrusted/premortem-gemini.md`) rows fixed:** P0-1 `reference_items` skip (`CAP_REFERENCE_NOT_ASSIGNABLE`), P0-2 spurious `CAP_ENHANCEMENT_TIMEOUT`, P0-3 `keyword_source` copied from the profile, P1-1 profiles, P1-2 route A bypass, P1-3 no refill on `drop_conflict` (untrusted only; decision 477 stays for trusted ledgers), P2-1 `unknown_policy` is a validated two-literal choice, P2-2 over-limit prompt refused visibly with cap `retrieval_unavailable`, P2-3 empty verifier requirements, P3-1 one record key for the route-A skip.
- **Fix round 1 (reviews of `ddcb56ab`: Gemini PASS, Sonnet PASS with F1 P2, F2/F3 P3, Gemini P3-1):** (F1) a list tail after a cue ("no scallions, onions, or lime", "không hành, tiêu, ớt và chanh") is a separate clause no cue table reaches; every segment in a sentence that holds a cue-excluded span (sentence ends are punctuation, not words) is `negation_exposed`: the judge payload says so (template digest moved to `e2578f94`, prompt contract mirrored) and for it `unknown`, failure or timeout excludes under both `unknown_policy` values, so `retrieve_unverified` cannot request it. (F2) a committed sweep merges every `configs/overlays/*.yaml` onto each generation profile and requires a non-null `untrusted_ledger` wherever retrieval is on. (F3) one trust verdict, `PlanOutcome.ledger_trusted` (`plan_ledger_is_trusted`: ledger test plus complete concept identity), read by the pipeline, the retrieval stage and the reference verifier (`verify_generation_references(ledger_trusted=...)`; the inlined predicate and its pin test are gone). (P3-1) the dedupe key of a segment with no ingress query is its raw text.
- **Assumption (code-read):** the knowledge service ingress checks keyword length, script and count but looks up no requirement id in a ledger; segment ids (`segment-N`) pass. Interpretation: the window limit refuses retrieval for that job (capped), it does not fail the job.
- **Residuals:** the judge on the 2B local VLM is `not_run` (the L40S gate measures it); `retrieve_unverified` can retrieve an unproven (not judge-negated) segment, capped; under a `claude` verifier provider the judge call counts in that provider's budget window; the merged-concept verdict apply is skipped for segment keywords (they bind to no concept row).
- **Pins moved (config digests):** exactly one cause, the required `generation_pipeline.retrieval.untrusted_ledger` block. Three-way proof on 19 pin rows: deleting the block from the identity payload (or the stack dump) reproduces the previous pin, keeping it gives the new pin, and no other row moved (`test_auto_reference_off_golden`, `test_object_fit_config`, `test_vlm_provider_neutral`, `test_call_limit_null`; table in `tasks/archive/closed-20261231/R3_RETRIEVAL_UNTRUSTED_TASK.md`). The FLUX requalification needs the new pins of `dev`, `linux-h200` and the eight composed stacks.

## 2026-10-30 T-AUDIT-GATES: four mechanical gates for standing rules S25, S08, S23, S03/S06 (R-261, R-028; PM rulings pending the user's review; fix round 1, Gemini delta re-review PASS)

- **Built.** G1 `preflight_check.py` refuses `references_zero` (retrieval `auto`, none sent, no reason in the required `zero_reference_allowed_reasons`; a skipped retrieval is never allowed). G2 `previous_job_gate.py` + `pm_verdict.py`: the required `--verdict-gate` of both drivers refuses a run while an earlier job (config `scan_roots` + the plan's `output_root`, minus the starting run) lacks a `pm-verdict.json` bound to job id, case id, prompt digest and the re-hashed deliverable (an edit also to its original input). G3 `tests/unit/test_src_no_literal_tables.py` ratchets literal grant tables in `src/` against `tests/support/literal_table_inventory.json` (16 reviewed rows; `LEGACY_ARM_GRANTS` is the one `defect-pending` row, owner decision 530; a stale row fails, proved on a synthetic tree). G4 `question_guard.py` checks the `checked_against` line and repeated options of answered questions (`reopens` + `user words:` evidence).
- **Decisions (PM rulings 1-5, pending the user's review).** G2 applies between runs (decision 508), never inside a batch; `question_guard` stays `warn` (decision 503) while G1/G2 refuse; `--verdict-gate` is required with no default and every committed caller passes it; D1-D5 of the task file accepted.
- **Rejected.** A gate inside one batch run (would stop the unattended L40S round by its own flows); a verdict gate that only scans the plan's `output_root` (smoke runs use one root each, so gen -> gen2 would be missed); a source default for the allowed reasons or the verdict names (S23).
- **Fix round 1 (Gemini review: 2 P2, 2 P3).** G3 also finds tables written as tuples or lists of pairs and comprehensions over id literals (kind `decision-pairs`; each spelling of the old `LEGACY_ARM_GRANTS` is a test); integer keys are not scanned (14 false rows from code points and HTTP codes). The lister's `references_unrecorded` cause and an allowlist in the gate close the "non-integer count counts as sent" fall-through. `question_guard` fails closed on a non-object mirror file. An edit verdict's `original_input_sha256` is now bound to the `source_sha256` in the run folder's `plan.json` (the digest the driver verified before the first model started); an edit job without a readable `plan.json` case is refused.
- **Risks / open.** A verdict file binds hashes and states `opened_original`; it cannot prove the PM looked (for an edit it proves the PM hashed the planned source image, not that they viewed it). The G3 scan is syntactic: a table built from non-literal keys or integer keys is invisible, and a function-local dict of provider names is a record, not a table. Ignored callers not visible from Git are `not_run`: `.tmp/**/chain-*.ps1`, `.tmp/pm-scripts/*`, `runs/**` launch scripts, the main checkout's `configs/evaluation/r3-preflight-439.local.yaml` (lacks the new required field). `USER_STANDING_RULES.md` check column is left to the PM at acceptance.
- **Evidence.** CPU unit tests only (no model, GPU, network or paid call): details and mutants in [the task file](tasks/archive/closed-20261231/R3_AUDIT_GATES_TASK.md).

## T-PLANNER-WF-FIX (decision 533): word-edge matching, order-bound repeats, V19 prompt, repair feedback

Task and audit: [R3_PLANNER_WF_FIX_TASK](tasks/archive/closed-20261231/R3_PLANNER_WF_FIX_TASK.md); diagnosis: [R3_PLANNER_WORKFLOW_DIAG_TASK](tasks/archive/closed-20261231/R3_PLANNER_WORKFLOW_DIAG_TASK.md); contract: [REQUIREMENT_PLANNER](contracts/REQUIREMENT_PLANNER.md#word-edge-matching-and-repeated-words-decision-533-v19). Defects 1, 3 and 4 of the diagnosis; defect 2 (decision 93), 5 (NFD) and 6 (repair hold) untouched.

- **Decision (neutral word-edge rule, pre-mortem P0):** a cut is inside a word only between cased letters or decimal digits (Unicode categories Lu, Ll, Lt, Nd) or before a combining mark; all other scripts keep the matching they had. Rejected: `east_asian_width` exemption (Thai and Lao are width N and would be refused), script-block lists (per-language, S27), refusing apostrophe-split fragments (`cat` for `cat's` is natural). Limit: spaced uncased scripts (Arabic, Hebrew, Hindi, Korean) get no whole-word protection.
- **Decision (exact spelling wins, items no binding names only):** `Một` and `một` are two words; the case-insensitive set is used only when no whole-word place spells the excerpt. Carriers keep the broad set. **PM ruling corrected, decision 535 (fix round 1, Sonnet review F2):** exact case no longer disambiguates a binding endpoint. `Red car, red tree` with `red` depends_on the car bound to the tree's `red` and was trusted, which V18 refused; now an endpoint is unique only after whole-word matching in any case (`excerpt_is_ambiguous(any_case=True)`), else `binding_ambiguous`. Cost: a correct plan whose endpoint word recurs in another case (`Một` ... `một`) is refused and must be extended, as before decision 533; the prompt rule says so. Gemini P3s: Turkish fold test now exact (`[0]`), headroom test asserts the exact bound (system 3705 bytes, slack 25 on all 15 profiles). Reviewer P3s: the carrier `on_unit_boundary` branch has a tracked test again, the mixed-script "never looser" property is tracked.
- **Decision (PM ruling Q2):** order binding only for an item no binding names, from one pool across kinds; a surplus item is `binding_ambiguous`; a binding endpoint stays unique-or-ambiguous. Risk kept: an out-of-order reply binds the wrong place for coverage-only items without an issue (the prompt says "in prompt order").
- **Decision (carriers, pre-mortem P2):** one whole-word rule for ledger and text check, so a carrier is never bound inside a longer word; `test_pre_mortem_6` second half now ends `planner_unavailable`.
- **Decision (prompt, Q1):** `context_size` and `max_output_tokens` untouched; system text 3423 to 3705 bytes by condensing and replacing the English chalkboard example with a Chinese one; repair rule only in the repair text; headroom 25 bytes on 15 profiles (the earlier count of 14 missed `external-sam3.example.yaml`). **Correction (decision 534):** the user writes in many languages, so the first go replaced it with a Vietnamese example and was reversed; the rules stay language-neutral (function words incl. case markers; a whole word in any script) and the examples are an English and Chinese pair.
- **Pins moved:** prompt revision V18 to V19 (four literal asserts changed); every planner request digest; the implementation hashes of the four routes that list `prompt_segments.py`, `requirement_ledger.py`, `requirement_planner.py` (computed from bytes: earlier qualification evidence of those routes no longer matches). Not moved: `MERGED_VLM_TEMPLATE_SHA256`, the wire schema (v7).
- **Residuals:** live effect of V19 `not_run` (no model call made); the English and Chinese examples are not registered set prompts (tested against `configs/evaluation/*.json`, `tests/fixtures/*.json`, `tasks/*.md`); edit-planner repeated-word case `not_run`.

## T-COUNT-REFS (decision 538, R-261, R-234, R-263)

- **Cause (scout report `.tmp/scout-gen3-refs0/report.md`):** gen-vn-02 requested no phở bò keyword because `_exclusion` returned `count_unproven` for "Một bát" (the count grammar reads digits and English numerals only); the reason sat in the bundle artifact but not in the job record, so the refs-0 gate saw `reason_unrecorded`.
- **Decision (user, 538; PM go):** an unreadable count excludes nothing; only `negated`, `removed` and a proven zero (`trusted_count` below 1, or a count text with at least one Unicode `Nd` decimal digit in which every such digit is zero, in any script (every number is zero exactly when every digit is, so no separator handling is needed); non-`Nd` numeric characters never prove a zero; no numeral list, decision 534). Zero or negation in words keeps meeting the planner typing, the cue screening and, on the edit path, the optional VLM judge. `retrieval.excluded` records every exclusion and every `query_unsupported` / `keyword_limit_exceeded` keyword; the gate shows it as `excluded_reasons` and allowlists nothing.
- **Rejected:** widening `_clauses_proven` (English grammar); reusing the generation cue screening on the edit path (circular import, FLUX-bound gate file, swaps the T4 allowlist for a denylist); a new allowlisted `zero_reason`.
- **Residuals:** (1) an unreadable zero in a script with no cue list, not typed NEGATIVE by the planner, fetches references for an absent object (the count is still verified). (2) Edit path without `negation_judgement.mode: vlm` (all committed profiles except `configs/overlays/vast-arm-negation-vlm.yaml`): a non-English prompt ends `negation_scope_unproven` (recorded, capped, decision 532). (3) `max_keywords: 4` leaves "bàn gỗ" of gen-vn-02 as `keyword_limit_exceeded` (now recorded).
- **Pins moved:** `auto_reference_keywords.py` is in the FLUX `IMPLEMENTATION_FILES`; the PM requalifies after merge.

## T-VLM-GAPS-1A (decision 555 part 1A; R-261, R-236, R-262)

Note: [R3-vlm-gaps-1a](docs/note/R3-vlm-gaps-1a.md); task and pre-mortem: `tasks/archive/closed-20261231/R3_VLM_GAPS_1A_TASK.md`, `tasks/archive/closed-20261231/R3_VLM_GAPS_1A_PREMORTEM.md`. Attempt 1; no live call, no key read, no GPU.

- **Decision (PM go, answers 1-5):** four parts. A: count route and method-B source counter `gemini`. B: `vlm.enhancement.provider_id` (`local`/`gemini`). C: `correction.references.judge_provider_id` (`local`/`claude`/`gemini`) for the planning judges. D: failure-capture directories may not overlap owned directories or the request `output_dir`. Every committed profile keeps `local`; a missing key is refused.
- **Decision (conservative, logged as PM decision pending user review):** Part C covers the negation and reference-audit judges only (the identity judge belongs to the route's visual verifier); `claude` is refused at load ("not available yet"); a cloud judge is refused beside generation retrieval; a cloud judge makes the bundle `destination: cloud`; Gemini count is `qualify_only` (no qualification report exists, so it cannot attest, 309) and needs `gemini` in `verification.attesting_providers` (537).
- **Receipt:** `judge-execution-v1` binds every planning judge call of one request to the ledger digest and the reply digests (`verify_judge_receipt`); local evidence bytes are unchanged (the cloud fields are excluded when `None`). `finish` refuses a receipt entry without a ledger row (fail-closed).
- **Stage modes:** `GEMINI_VLM_STAGE_MODE_SETS` (reference_judge: generate, edit); `admission_refusal` binds (mode, digest) to the asyncio task so concurrent generate and edit jobs never share a mode.
- **Part D class fix:** one shared predicate (`capture_directory_guard.py`: component-wise, NFC, fold through upper case and back, trailing dot/space, backslashes) used by the load validator, the audit capture and the planner capture; a write re-resolves real paths before and after the directory is made. Found by Hypothesis: a dotless `i` equals `I` on a case-insensitive file system, so the fold goes through upper case.
- **Rejected:** a string-prefix overlap test (sibling `runs/a` vs `runs/ab`); clamping a stage limit in source; a silent `local` default for a missing key; letting a Gemini count join the agreement route.
- **Residuals:** planner capture has no run directory (neighbour guard only); a cancelled SDK call inside `GeminiSourceCounter` is untested; negation mode `vlm` is refused beside the Gemini merged edit planner and reachable only in a judge-only window (tested, no committed profile); `method_comparison.py` `count_route` label text still lists `vlm, claude, sam, agreement, none` (editing it moves the hash scope of four route manifests; text only, left for the PM requalification); live effect of every Gemini stage `not_run`.
- **Pins moved:** `gemini_count_route.py`, `auto_reference_judge_receipt.py`, `capture_directory_guard.py` and `reference_judge_providers.py` joined the `IMPLEMENTATION_FILES` of the FLUX, Gemini reference smoke, Images Edit served evidence and Qwen-Image 2.1 manifests; the PM requalifies after merge.

### Fix round 1 (decision 336 count 1; reviews A and B): bug classes and sibling sweeps

- **B-F1, a digest crossed a stage boundary from the wrong source (P2).** The coordinator handed the Gemini count reader the verifier's call-text hash (`provenance.prompt_sha256`) instead of the job's original-prompt hash, so a registered job was refused as `count_route_gemini_budget_refused`. Fix: `stored_route_inputs` returns the digest of `request.original_prompt`. Sweep: every `original_prompt_sha256=` hand-off (api, audit service, count route, enhancement, judge session, reviewed-plan provenance) takes the job hash; only the coordinator was wrong. Tests: `test_vlm_gaps_1a_coordinator.py`.
- **B-F2, a module-level SDK import (P2).** `reference_judge_providers` imported `gemini_visual_transport` (and so `google-genai`) at module level. Now lazy. Sweep with `google.*` refused: only the `gemini_*` modules and `requirement_runtime` (SDK import in `gemini_flash_lite_planner.py` already at base) and its importers need the SDK. Test: `test_vlm_gaps_1a_imports.py`.
- **B-F3, five red tests (P2):** evidence-data classes missing from the config-effect allowlist; an unbounded JSON parser in `count_source_counter` (now `loads_bounded`); an enhancement test that read untracked configs; `artifact_root: runs` (validator right, the case moved: a store rooted at `runs` always owns the capture directories); `source_counter: gemini` is valid since part A.
- **B-F4/A-F7, missing coverage (P3):** `test_vlm_gaps_1a_count_identity.py` (pre-mortem A7, A9, A10, A12, `reader_admits` provider and model equality as a Hypothesis property), judge surrogate and depth-bomb replies, H6 as a Hypothesis property over stage and mode, cancel test.
- **A-F1, raw ledger call ids in lineage:** `gemini_call_ids` holds SHA-256 digests only (the judge receipt already did).
- **A-F2, judge image room:** a Gemini judge needs `send_images` and `max_images_per_call >= 2` (`JUDGE_CALL_MIN_IMAGES`), refused at load.
- **A-F3, unused mode:** `reference_judge` admits `edit` only (generation retrieval freezes local bundles); `GeminiReferenceJudge(mode="generate")` is refused. The provider keeps its set-of-modes machinery, tested through a labelled patched table.
- **A-F4, dead helpers:** `configured_judge_identity` now guards `gemini_reference_judge_from_settings` (the built judge must be the one the profile names); `parse_judge_receipt` was removed (stored evidence validates through the receipt model, whose `schema_version` is a literal).
- **A-F5, per-stage per-job limits (decision 457):** new required `CallLimit` keys `correction.references.judge_max_calls_per_job` and `vlm.enhancement.gemini_max_calls_per_job`, explicit `null` in every committed profile, passed to the ledger as the stage `role_cap`, and checked against the calls one request needs when the provider is `gemini`. Rejected: reusing the existing `calls_per_request` keys (they bound planned calls, not the ledger cap, and the PM asked for an explicit key).
- **A-F6, one-way receipt check:** `GeminiReferenceJudge.finish` now checks entries against ledger rows both ways (an entry with no row, and a row with no entry).
- **Capture guard:** the guard also covers the `runs` root itself (lexical at load, resolved at write, label `runs`).
- **Pins moved:** every resolved profile digest (two new required keys), the implementation digests of `prompt_enhancement.py`, `reference_judge_providers.py`, `count_route_reading.py`, `candidate_coordinator.py`, `count_source_counter.py`, `capture_directory_guard.py` and other changed modules; the PM requalifies after merge. `test_claude_usd_budget` is fixed on another branch and was ignored.

## T-VL-EMBED (decision 558, R-261, R-236, R-262): Qwen3-VL-Embedding-2B family and the reference-image channel

- **Built (code, CPU tests, one 8 GB GPU evaluation run 2026-11-04):** family `qwen3_vl_embedding` (pinned 2B, role-aware, plain transformers backend, `messages` image wire with `image-v1` echo), required `knowledge.image_channel` key (explicit `null` = off; weighted RRF of the text order and the top-k prompt-to-image hits), `RightsClassUse.IMAGE_INDEX`, digest-bound image vectors inside the snapshot records, and the frozen, hashed evaluation driver with a 378-query multilingual and code-mixed set. Details: [docs/note/R3-vl-embedding-image-channel.md](docs/note/R3-vl-embedding-image-channel.md).
- **Decisions pending user review:** (1) SUPERSEDED by the PM ruling (S23, decisions 315/457): `image_channel` is a required key, every committed profile states `null`, a missing key is refused; the digest pins it moved are refreshed (list in `tasks/archive/closed-20261231/R3_VL_EMBED_TASK.md`). (2) The image bounds live in `image_channel` because an external provider cannot declare the image modality. (3) Committed class maps grant `image_index` nowhere; `test_r3_config_499.py` pins the committed permissive class to every use except `image_index`. (4) The evaluation covers the dense component only.
- **Rejected:** a sidecar vector file (breaks atomic activation), a new threshold-set version (the optional field is absent when off), SDK `embeddings.create` for images (needs `input`).
- **Risks:** the shared embedding modules changed, so the live-smoke and FLUX hash scopes moved (PM requal); the unmeasured overlay values are proposals. GPU result (confirm split, 252 queries, agent-authored labels): R@1/R@5 overall A0 0.905/0.940, A1 2048 0.972/0.992, A3 1024 0.964/1.000; Vietnamese A0 0.759/0.833, A1 2048 0.907/0.963; the frozen adopt rule holds for VL-2B (text) at 2048 and 1024 and for the image channel at 1024 only; a verdict, no default changed. Image parity vs the card script is 0.9983-0.99999 (resize rounding, local `qwen_vl_utils` stand-in), not a pass of the 0.999 gate. The three temporary root files were deleted by the user (see the task file).
- **Decision 560 (user "1 A / 2 ok", 2026-11-04/05):** VL-2B at 1024 is the committed text-retrieval default of the external-client profiles (`dev`, `linux-h200`, both `r3-gen-8gb` evaluation profiles, `external-knowledge.example`), image channel off, `image_index` granted nowhere in a committed profile. Loopback port 8099 (8095 is the Surya OCR port; 8090-8098 are all taken). Left on 0.6B as pending decisions for the PM: the seven `managed_local` profiles, the services example set (live and cluster smoke support only `qwen3_embedding`) and the Vast host plan (the derived profile pins the client back via `vast_host.pin_vast_embedding_identity`; the L40S gate retrieves with 0.6B until a follow-up). `qwen-vl-utils==0.0.14` (wheel sha256 `5e28657b...4e96`) is installed in `.venv` only; the official helper reproduces the stand-in image parity (0.99961, 0.99830, 0.99943, 0.999999, 0.99927; text 0.999999 x5), so the gap is real resize rounding: options are a service-side pre-resize like the card, or accepting 0.998. Residency: only `embed-serve` holds the model and unloads at queue drain, after the reply is sent; the 8 GB host set has no embedding or FLUX member, so no lease orders them (live check proposed in the task file). Sweeps never run in earlier rounds (overlay and VL service example against `test_endpoint_settings`, `test_embedding_gemma2_config`, `test_r3_config_499`) were fixed here. Evidence: `tasks/archive/closed-20261231/R3_VL_EMBED_TASK.md`.
- **Attempt 3 (decisions 558, 560; PM go 2026-11-05):** (1) One default everywhere: the seven in-process `managed_local` profiles, the services example set (`knowledge`, `embedding`, both B3 examples) and both Vast host plans now use Qwen3-VL-Embedding-2B at 1024 (text only, bfloat16, image channel `null`). The in-process managed runtime hosts `qwen3_vl_embedding` for text and refuses its image modality; `embedding_live_smoke` qualifies the VL text roles with the VL manifest digest; `vast_host.pin_vast_embedding_identity` is gone and replaced by a refusal when client and service name different models. Kept on 0.6B with a reason: `configs/evaluation/r3-window-acceptance-qwen3.example.yaml` (recorded 0.6B calibration evidence, not a runtime profile). (2) Image parity: the backend vendors the card's `smart_resize` and PIL resize (qwen-vl-utils 0.0.14, Apache-2.0 attribution in the source) and calls the processor with `do_resize=False`; the embed-serve image decode composites RGBA onto white for this family only. The CPU test compares with the pinned package; the GPU re-run of the 5-image parity is the PM's. (3) Assumptions: `embedding_live_smoke` and the Vast host smoke stay text-only; `activation_mib` of the `embedding-qwen3` residency row and the `artifacts-embedding` step minutes (3 -> 6) are estimates, not measurements; `auto_bundle.min_dense_cosine` floors in the moved profiles were calibrated on the 0.6B and are not re-measured (same as `dev.yaml` in attempt 2). (4) The `forbid` / client-owned-prompt shape exists only for `qwen3_embedding`; the two b3 tests that exercise it switch their copied profiles to the 0.6B pair. (5) `scripts/retrieval_eval/vl_embed_eval.py freeze` now reads the store through the profile's SQLite driver (`--profile`, `--root`); the earlier direct `sqlite3` import broke the import chokepoint test. Digest pins moved for six profiles (old -> new in the task file). FLUX / evidence hash scopes move again (the PM's requal repeats).

T-VL-EMBED fix round 1, CPU part (reviews A F-1..F-9, B B-1..B-9; GPU part `not_run`, waits for the PM's go): (1) The frozen evaluation is re-frozen as v2: confirm-side cells of exactly 10 for fr/id/ja/ko/th, all 28 language pairs inside 13 triples, 72 no-match and 24 near-miss N059 queries, the production hybrid scorer (deny-all FTS5 snapshot, real `score_records_async` and `apply_image_channel`), per-slice adopt rule with a Clopper-Pearson blocking test; freeze hashes the five code files. Assumptions: extension text is template-composed and not native-reviewed; N059 positives are all positive queries against production-projected documents; negatives are one query per independent cluster split by the concept-split ratio. (2) F-2: admission is fail-closed static proof, no new key. The committed 8 GB host set refuses the VL embedding beside DINO (7 GiB peak plus the `allocator_zero` 1 GiB idle context), so `embedding-qwen3-vl.example.yaml` keeps `host_service_set: null`; the order against the external VLM and FLUX is documented in `docs/deployment.md` (PM decision pending user review; the 1 GiB idle reserve is an unmeasured proposal). (3) `/v1/service-info` echoes `image_preprocessing`; the build refuses a mismatch and the digest binds it for the VL family only (the run identity is unchanged on purpose). (4) `min_dense_cosine` 0.75 is labelled unmeasured in 13 profiles and the overlay until the N059 run. (5) Rejected: a new `host_service_set` key or a per-service admission order key (no consumer, the static host check already proves the fit).

**Decision 566 apply (user "1. Theo đề nghị của bạn nha" = option A; "ngưỡng config dc, ko dc hardcode"; R-261, R-236):**
- **Done:** `knowledge.auto_bundle.min_dense_cosine` 0.75 -> 0.42 in the 13 profiles that carry the VL-2B text engine at 1024 dimensions (`dev`, `linux-h200`, `external-knowledge`, `external-vllm-omni-flux2-klein[-9b]`, `external-sglang-qwen-image-2-1`, `evaluation/r3-gen-8gb[-correction]`, `r1-gemini-planner-e2e`, `r1-white-mug-e2e`, `r1-c06-three-route-evaluation`, `r1-private-flux-evaluation`, `services/knowledge.example`); the image channel stays off (`overlays/image-channel.example.yaml` has no such key and is unchanged). No source file changed: the field stays a required `StrictFloat` in [-1, 1] with no default, so the number lives only in profiles. New tracked test `tests/unit/test_vl_dense_gate_profiles.py` (value per profile, a different value loads, missing/invalid values refused, no source copy of the value).
- **Measured (CPU recompute on the v2 frozen run, saved vectors, frozen scorer; both rule rows reproduce `report.json`):** the N059 rule gate for A1 1024 is 0.4242 (A0: 0.4228). At 0.42: confirm false accepts 11/64, one-sided upper bound 0.268 against the 0.10 target. **Recorded shortfall: not a pass**, remeasured in the GPU round; the profile comments, N059 section 8.1, N067, N078 and the R3 note say so. Correct positives kept 497/712 = 0.698.
- **`en+fr` slice (R@5 12 -> 11 of 14):** one query (`vlq-0435`), caused by a lexical function-word match (`a`/`à`) in the production FTS5 channel; not a VL-2B defect; no fix.
- **Digest pins:** the value is in the threshold set and identity payload, so 33 current pins moved in four suites (listed old -> new, with the cause proven by a scratch plugin that puts 0.75 back, in `tasks/archive/closed-20261231/R3_VL_EMBED_TASK.md`); the older digest tables rebuild with 0.75 put back by `tests/support/vl_binding_history.py`, so no old table was re-pinned. `test_knowledge_auto_bundle_inputs` expects 0.42 for dev.
- **Assumptions / risks:** 0.42 is the user's choice, not the rule value; a different value needs a profile edit and a 33-pin re-pin (the helper keeps the older tables valid). Labels are agent-authored and not native-reviewed.

## T-FOLD-RELATION (decision 568, R-261, R-236, R-267): the connective of a flagged replacement

- **Finding (live, one Haiku V22 call, edit-vn-02):** the verb "Đổi" came back as a flagged event, "thành" as an unflagged `relation` (`object_replace`, depends on the taken and the added entity). The wire refuses a flag on a relation, so the event fold had nothing to drop and reconcile ended `needs_review` (`observation_unresolved`). The earlier passing replay flagged "thành" in a simulated reply, not model output.
- **Choice (PM, pending user review):** option (b), a structural fold class `edit_connective` (`_edit_connectives`, contract in `contracts/REQUIREMENT_PLANNER.md`), no prompt revision, so no prompt digest moves. Rejected: (a) prompt-only, which depends on model wording; (c) both, which adds a live-unproven revision.
- **Rule:** unflagged `relation`/`event`, `object_replace`, dependencies exactly {X taken by a flagged negative, Y `object_add` not taken}, a flagged `object_replace` command event naming X or Y, span overlapping no other item, nothing depending on it. Real relations (`layout`, other dependency sets) and every other kind stay.
- **Evidence:** `tests/unit/test_ledger_fold_connective.py` (live-reply fixture reaching reconcile `edit`, nine languages, dependency/kind/change-kind catalogue, Hypothesis property). Live effect of any future prompt wording is `not_run`.
- **Open:** after T-FOLD-RISKS merges, this fold must also require the checker's `order` verdict for the flagged event it relies on.

## T-LANG-MODEL-FIRST G5h (decisions 576, 577, 589; R-261, R-236, R-255): gate tables, auto reference, image nouns

- **Change:** the keyword gate, the correction reference safety check and the correction negation proof no longer read a word of any language. Polarity comes from the checked planner item (`polarity_authority`) or the judge (`affirmed`, `negated`, `not_plain`, `unknown`); an image pointer is the item's `image_index`; a plain noun is its `plain_noun_phrase`; a numeral is any character of a Unicode numeric category. `negation_judgement.mode` is `ledger | vlm` (the word-list mode is gone). `retrieval.name_numerals`, the name-key lift and the number, image-noun, deixis and kinship tables left the generation client.
- **Decisions (PM, pending user review):** (1) `negation_judgement` stays optional with default `ledger`, omitted from dumps while default, so no profile digest moves; (2) automatic reference authority needs a planner item that spans the user text with `plain_noun_phrase` true and no `image_index`, no item means no authority; (3) caller extras are dropped whenever the original denies anything (no word overlap); (4) names with numerals or titles are refused (decisions 355 and 380 retired); (5) the overlay file `vast-arm-negation-word-list.yaml` keeps its name because `configs/vast/flow-profiles.json` names it, its content is `mode: ledger`.
- **Consequences to read:** committed profiles keep `language_fields.mode: off`, so no automatic reference authority and every correction keyword is `negation_scope_unproven` until a `required` profile with a listed planner identity is run; the live effect is `not_run`.
- **Stopped, no model field replaces them (not relocated, kept as they were):** `reviewed_ledger._STRUCTURE_NAMES`; `knowledge_name_match.py` and `number_words.py` (owned by the knowledge service, which still validates a `name_key`; dropping `auto-bundle-request-v2` is a wire decision); plan-authored free text, where a words-only image pointer without a digit or index token passes `free_text_is_safe` (named limit L4; a planner field per edit would close it).
- **Found on the way:** `sam_count_route.concept_phrase` refused a concept of English function words only; the refusal left with `ENGLISH_FUNCTION_WORDS` (a SAM count of such a concept finds nothing and is still verified). `generation_retrieval._admit_caller_keywords` kept a stale `extraction=` argument (TypeError on every caller-enhanced keyword), fixed.
- **Retired files (PM `git rm`):** `generation_index_heads.py`, `auto_reference_negation.py`, `configs/languages/keyword_gate.json`, and the tombstoned tests and script named in `tasks/archive/closed-20261231/R3_LANG_MODEL_FIRST_TASK.md` `### G5h`.

## T-LANG-MODEL-FIRST G5i (decisions 576, 577, 589, 591; R-261, R-236, R-255): the G5h stop items

- **Change:** `auto-bundle-request-v2` and `name-key-v1` are retired (PM decision: they existed only on this branch and nothing produced them). The knowledge service has no `name_key` field, ingress check, digest item, concept-label filter or `dropped_name_mismatch` drop; the client checks no echoed key; `knowledge_name_match.py` and `number_words.py` are tombstoned for the PM `git rm`. A v3 request digest no longer holds a `name_key` item, so a v3 digest computed before G5i differs; no stored bundle or pin names it. `reviewed_ledger._STRUCTURE_NAMES` is deleted: no list says which JSON key, XML tag, attribute or tags key is affirmative, so a leaf under any such name is removal-only on the reviewed path. Prose, key-less tags tokens and a bare JSON string keep the proof.
- **Flow that loses authority:** a reviewed (fork) ledger for a JSON, XML or `key: value` tags prompt can certify only the removal operation, whatever the key is called; the same ledger is still built and still binds, never refused for that reason. A malformed structured prompt is still refused `ledger_structure_unparsed`. The declaration-binding checks stay in the code and keep refusing; they no longer decide authority.
- **Fixtures:** doubles that stand in for the served planner now return a checked-item ledger (`stated_ledger`), so the correction reference gate tests exercise the rule instead of a typed ledger that earns nothing; the rule is unchanged.
- **Ratchet:** the ceilings fall from 59 lists / 1518 entries to 57 / 1458 (the number-word and structure-name rows).

## T-LANG-MODEL-FIRST G5k (decisions 576, 577, 589, 591; R-261, R-236, R-255): the planner sees the whole key path

- **Change:** `PromptSegment` carries `path` (every JSON key, XML tag or `tag@attribute` from the root, verbatim) and `path_declared` (every ancestor is a `DECLARED_KIND_KEYS` key). A declared segment under an undeclared ancestor is handed to the planner as untyped (`planner_segments`, the atomic-bound precedent), so the structured builder needs the planner for it. The planner and merged-VLM payloads add `field_path` (the whole path) next to the unchanged `field` (innermost key) when the path has two or more names, so a flat prompt's payload is byte-identical. The system text is unchanged: it never mentions `field`; a sentence telling the model to read `field_path` for polarity would be a prompt-revision change (owned by G7a/G7b) and is not done.
- **Scope split:** `structural_negative_scope` (generation keywords, auto-reference keywords) now denies only the prompt's own declarations (a `negative` key on any ancestor, a `kind` member or attribute, an unreadable declaration); an undeclared key adds nothing, its meaning is the planner's polarity item. `reviewed_negative_scope` keeps the name taint (removal-only). A ledger without the checked record earns no decision, so its entities end `negation_scope_unproven`, not `negated`; `typed_by_structure` is false when any key above any segment is undeclared.
- **Guard:** the key paths repeat per segment, so `segment_prompt` refuses a prompt whose repeated path characters exceed `MAX_PATH_GROWTH` (16) times its own length (`PromptSegmentationError`, never a cut). The envelope parser already bounds nesting (depth 16 parses, 20 does not).
- **Behaviour change to read:** a structured XML or JSON prompt with an undeclared wrapper (`<prompt>`, `<root>`, `{"items": [...]}`) now needs the planner for every segment; with `language_fields.mode: off` it yields no keyword (`negation_scope_unproven`). The effect on live models is `not_run`.

## G7a (SAM names, acceptance text, planner capability, prompt values, restorer family; R-261, R-255; decisions 576, 577, 591)
- **Decision:** `count_verification.sam.verbatim_languages` is a required profile key (no default): claims wholly in it go to SAM as written, others are converted; the copy guard stays and rests on provenance (dropped alternatives: remove it; a model-stated flag). `sam_phrase_variants` has no suffix rule. A dependent generation requirement always names its `depends_on` entities (`GENERATION_REQUIREMENT_SUBJECT_V01`). `PlannerProviderDescriptor` states `structured_repair`, `cloud_first`, `local_runtime`; the planner chain reads them, never a provider name. Edit, best-effort, Images Edit sentences and the planner illustrations are registered prompt values (text unchanged). `RestorerIdentity.family` is a validated profile string checked against the pin at load.
- **Not done (needs PM):** `restorer.eligible_languages` (no language signal exists before the restorer; a list would be an ignored key); rewording `_PLANNER_SYSTEM_TEXT` English parentheticals and a third illustration language (10-byte headroom, new revision of the pinned V22 render). Digests to re-pin: SAM route identity, dependent-row `requirements_sha256`, descriptor fields in evidence, 12 profile digests.
- **Evidence:** task file `### G7a`; 10 scratch mutants (9 killed, 1 equivalent).

## G7b (automatic add in any language: relation fields; R-261, R-255; decisions 576, 577, 591)
- **Decision:** the planner states `relation_type` (7 `PlacementRelation` values plus `other`) and `relation_anchor` (a position that must also be in `depends_on`) on a RELATION item; wire-v12, prompt V26, template `merged_vlm_v06`. `_bind_reading_group` reads the checked ledger record by source span and refuses with its reason (no reading, `other`, anchor naming the target) instead of dropping the anchor. No word of any language is read on that path.
- **Evidence:** measured optional parameters per place v10 20, v11 22, v12 24 = the provider limit (N069), not the 23 estimated at step 1; the paid compile probe is `not_run`. Four scratch mutants killed 4 of 4.
- **Not done (PM decision):** `count_reading: closed_grammar` stays. It is live in the human F4 reviewed placement, the audit placement of the profiles that enable `placement_planning` without an automatic-add `vlm_reading`, and `auto_reference_synthesis`; removing it ends them. Residual English tables: `_RELATION_PHRASES`, `_certified_nominal`, `_named_in`, `_shares_word`, `_FUNCTION_WORDS`, `_word_forms`.

## X01 + pins (decisions 637, 638; R-261)
- **Decision:** the X01 noun supplier is the registrant: `count-verifier-set/3` claims carry a required exact-NFC `noun_quote` (amended in place; no `/3` artifact was registered), `Trial.noun` is required and `Trial.reading` carries it verbatim; never derived from `entity`, the claim or truth. Generation plans author it per case. Detail: [tasks/archive/closed-20261231/R3_X01_PINS_TASK.md](tasks/archive/closed-20261231/R3_X01_PINS_TASK.md).
- **Re-pins (decision 638):** one per family, each with byte-exact witnesses and per-key commit reasons (`tests/fixtures/repin_638.json`, `tests/support/repin_638.py`; template digest inline). Stale: only the V09 accepted C2 (`tests/fixtures/stale_evidence_638.json`); no reader stamp is stale (638 explains none). Reader nodes were test setup (fixture policy, labelled judge-reader variants, paired refusals on the committed profiles).
- **Rejected:** a lexical noun/entity overlap check (keyword matching, per-language). Open for the user: unexplained pins (`linux-h200+arm412` pre-transfer, qualification migration PREVIOUS, v2 bundle hash, AuditPlan schema, ledger source bytes) and the 6 noun/entity `test_merged_count_noun` nodes.

## Ledger window roles (decision 658, B1; R-261)
- **Decision:** a named Claude ledger window (`claude.ledger.reader_window`) hosts every enabled evaluation role, each under its own finite `role_limits` ceiling; a call counts against its role ceiling and `max_successful_calls`, the first spent refuses it. The "dedicated to the reader role" rule (`claude_settings.py`) is replaced by: escalation refused, and every enabled role needs a finite ceiling (error names the role). The accounting already counted per role and in total (`_evaluation_admits`); only the `api_error` rule changed from window-wide to per row role (reader rows only, so a reader-only window is byte-identical). Budget hash input unchanged.
- **Evidence:** `tests/unit/test_claude_ledger_window_roles.py` (22 tests incl. a Hypothesis property against a model of both limits); 7 of 7 scratch mutants killed; tracked-profile sweep 176 entries before and after, 0 changed. Detail: [tasks/archive/closed-20261231/R3_LEDGER_WINDOW_ROLES_TASK.md](tasks/archive/closed-20261231/R3_LEDGER_WINDOW_ROLES_TASK.md).
- **Rejected:** window-wide `api_error` counting (it would count verification errors differently from every unnamed ledger); escalation inside a named window (a second budget regime); a `null` ceiling for an enabled role.

## Ledger window shared by profiles with different roles (decision 658 follow-up; R-261)
- **Decision (PM, pending user review):** the budget hash binds `role_limits`, so profiles that enable different roles could never open one window while an off role had to be 0. In a named window every role ceiling is now finite (a role that is off may be 0 or any finite value; an enabled role is finite and non-zero; `null` stays refused for every role, at load and in the ledger), and all sharers declare identical values: planner 0, audit 0, verification 5, reader 5000 in the four committed named-window overlays (before: 0/0/0/5000 in each). The off role is kept from calling by the client's role gate only (before any reservation, no row); a ratchet test pins the client as the only Claude reserve path. A mismatched `role_limits` is refused at ledger open and by the store-transfer preflight, not at load. The null-total bound is the sum of the finite ceilings (5005).
- **Evidence:** `tests/unit/test_claude_ledger_window_roles.py`; detail and mutants: [tasks/archive/closed-20261231/R3_LEDGER_WINDOW_SHARE_TASK.md](tasks/archive/closed-20261231/R3_LEDGER_WINDOW_SHARE_TASK.md). `runs/claude-provider/store-transfer-649.sqlite3` did not exist when measured by the PM, so no ledger with calls binds the old values.
- **Rejected:** a cross-profile load check (profiles load independently; the window hash is the authority); keeping the off role at 0 (it forbids sharing).

## Escalation roles inside window store-transfer-649 (decisions 664, 669; R-261)
- **Decision:** the planner (`merged_vlm`, ceiling 6) and SAM concept (`sam_concept`, ceiling 4) escalation roles run inside `store-transfer-649` beside the reader (5,000 weighted total, shared with the GPU round; user: "cứ dùng chung nha tại 5k call mà"). One `BEGIN IMMEDIATE` admission checks window total, role ceiling, job/day/key/error caps and USD; retries and repairs weigh by attempts; crash states stay spent. The budget digest changes, so `budget_binding_migration_from_sha256` (legacy `75ba40e1...`) authorizes one explicit cutover: rows and instance kept, predecessor stored outside the target digest, witness pin rechecked per transaction; an unknown digest, missing origin, bad legacy row or foreign pin refuses. Zero-wait locking only on the cutover write.
- **Evidence:** `tests/unit/test_claude_window_escalation.py` (812 focused passes in the fix round, 13 mutants killed across both rounds); Gemini + Sonnet ACCEPT, Gemini delta APPROVED. Detail and runbook: [tasks/archive/closed-20261231/R3_WINDOW_ESC_664_TASK.md](tasks/archive/closed-20261231/R3_WINDOW_ESC_664_TASK.md).
- **Rejected:** a separate demo window and ledger (superseded by 669); an implicit cutover without a declared source digest; zero-wait on fresh creation (availability risk).
- **Risk:** a pre-669 process that opened before the cutover keeps writing with its old binding; only stopping all four services prevents it (runbook).

## Checked role-ceiling raise inside window store-transfer-649 (decision 687; R-261)
- **Decision:** the user granted a larger planner share inside the 5,000-call 649 window ("cứ dùng đi nha miễn trong khoảng 5k là dc"). `claude.ledger.role_ceiling_raise` declares the raise, and the four overlays raise `merged_vlm` 6 → 48 (the 24-job FLUX demo plan). The window hash is computed with the declared `base`, so the identity, the named pin and the SAM manifest digest stay the stored values. The ceilings in force come from an append-only, hash-chained table (`claude_ledger_ceiling_raises`) that every open re-validates, and its head must equal the profile's record. PM Step 0 rulings: each ceiling stays at most the total, with no sum rule (Q1); the record is hash-bound, not signed (Q3); an operator script does the apply (Q4).
- **Sequencing:** once the overlays are committed, the window refuses with `store_transfer_window_raise_pending` until `scripts/raise_window_ceilings.py --apply` runs on the real ledger (a separate PM run with a go and a passing `run_approval_gate.py check`). After that, profiles without the raise are refused, so the PM updates the demo `.local` copies together with the apply.
- **Evidence:** `tests/unit/test_claude_window_ceiling_raise.py`. Each read-side chain check has a planted-row test; the property draws all six ceilings and prior spend; there are tests for the approval-gate override and refusals. Detail: [note](docs/note/R3-window-ceiling-raise-687.md). Sonnet and Gemini reviews: APPROVE.
- **Rejected:** an implicit apply on the first writable open (a profile edit alone would rewrite a live window's ceilings with no operator step or approval); a new window id (it discards the 649 spend history); rewriting `budget_sha256` (it breaks the named pin and the SAM manifest binding).
- **Risk:** a writer with file access could forge a self-consistent chain, because it is not signed. The guards are the profile's declared head and the approval gate.

## Repair keeps unbound text; placement re-derives its typed context (P-F1, P-G4, decision 670; R-261)
- **Decision:** a first-reply text item that never reaches `bound` stays a typed obligation across every repair of the lineage, so a repair that drops it still reads `unverified`; an item that bound and only lacked `depends_on`/`covered_by` is no obligation (Sonnet F-1 fix). A placement is admitted only when `forbidden_indices`, `keep_indices` and `visible_keep_indices` (ordered subset) equal the context re-derived from the ledger. Contract: [contracts/REQUIREMENT_PLANNER.md](contracts/REQUIREMENT_PLANNER.md) (placement paragraph and "Repair").
- **Evidence:** the 6 C09 strict xfails now pass; 223 focused passes in the fix round, 4 of 4 mutants killed (6 of 6 in attempt 1); Sonnet REJECT on F-1 then fixed, Gemini delta APPROVED. Detail: [tasks/archive/closed-20261231/R3_PFIX_F1_G4_TASK.md](tasks/archive/closed-20261231/R3_PFIX_F1_G4_TASK.md), [review](tasks/archive/closed-20261231/R3_PFIX_F1_G4_REVIEW_SONNET.md).
- **Rejected:** a spelling-distance link that would discharge `OPN` with `OPEN` (decision 670 keeps it unverified; a model-produced identity link only if more than one demo job is blocked); keying the obligation to the issue code instead of the item's resolved state (the F-1 over-refusal).
- **Risk:** invalid JSON in the first reply still gives no baseline (residual shared with R-259); `_declares_text` relies on `StrEnum` equality with a raw `str` (Gemini P3, safe today).

## Merged candidate checks (R-261, decisions 672, 673, 676, 679)

- All committed profiles declaring the mode use `structured_then_vlm`. The accepted author owns text-only checks in its existing grant. Edit allows two calls for extraction and bidirectional equivalence. Merged generation uses one extraction and exact span comparison. The existing input and compiled instruction remain the fallbacks when a check fails. [Design](docs/note/R3-merged-vlm-escalation.md#merged-candidate-rewrite-checks-r-261-decisions-672-673-676-679)
- Capacity preview protects outstanding configured follow-ups across shared budgets. Per-call transactional reservation arbitrates races and can refuse the second call after the first has been spent. The finite-window forecasts refuse short configurations at startup. The earlier verifier-only Claude projection would have allowed checks to consume capacity projected for other roles. [Haiku validation](src/image_correction/config.py#L12149) · [Gemini forecast](src/image_correction/config.py#L11664)
- **F-C:** 676 resolves the original missing Claude listing, and 679 confirms the profile-wide scope for separately configured verifiers. The overlay selects the same visual, count and placement providers as before. An unlisted author still yields zero check calls. The Haiku example needs an eligible job to spend calls, and each paid run requires its own approval. [Overlay header and listing](configs/overlays/claude-haiku-primary-arm.example.yaml#L15) · [Policy gate](src/image_correction/merged_vlm_service.py#L868)
- **F-D:** `model` and `provider` now refuse even local model checks with `candidate_check_same_model`, including under the different-model edit overlay. Successful model-check evidence records `same_model: true`. [Policy gate](src/image_correction/merged_vlm_service.py#L871) · [Evidence](src/image_correction/merged_vlm_edit.py#L679)
- **F-E:** `check_calls` counts sends and can undercount durable reservations after a failure between reservation and dispatch. The ledger remains the budget authority. The Gemini merged planner timeout also uses the observed send flag. These observations are reasoned review evidence. [Claude ledger error mapping](src/image_correction/claude_merged_escalation.py#L220) · [Gemini send flag](src/image_correction/gemini_vlm_provider.py#L638) · [Gemini timeout](src/image_correction/gemini_merged_primary.py#L259)
- **F-F:** Dedicated tests for the shared two-call cloud deadline, compound USD refusal, malformed, blocked or oversized Gemini check replies, and Claude check cancellation were `not_run` in the accepted evidence. The shared session and cancellation path was exercised on Gemini. Live quality, negation false-pass rate and p95 check latency remain unmeasured. [Cloud check session](src/image_correction/merged_vlm_service.py#L925) · [Task evidence](tasks/archive/closed-20261231/R3_CANDIDATE_CHECK_672_TASK.md#resume-catalogue-sweep)
- **P3-1:** Sonnet's source review found that an unbounded Claude follow-up is refused at preview even when all call caps are `null` and load accepts the profile. Reachability was `not_run`. [claude_merged_escalation.py:110](src/image_correction/claude_merged_escalation.py#L110) · [config.py:12157](src/image_correction/config.py#L12157)
- **P3-2:** Sonnet found that the reviewed arm-overlay test pinned only the active SHA without reconstructing the historical bytes. The current test hashes the pre-672/676 reconstruction against the original pin. [test_call_limit_null.py:882](tests/unit/test_call_limit_null.py#L882) · [profile_identity_history.py:59](tests/support/profile_identity_history.py#L59)
- **P3-3:** Claude projects a `null` count or SAM concept cap as unbounded demand, which refuses against applicable finite limits. Gemini's manifest forecast uses the whole-job bound for a `null` follow-up. [config.py:13531](src/image_correction/config.py#L13531) · [config.py:11687](src/image_correction/config.py#L11687)
- **P3-4:** The review records reseed, SAM concept, model-memory and requested candidate-count preview coverage as `not_run`. It also notes that Claude concept selection can add demand when its window key names another window. [config.py:13489](src/image_correction/config.py#L13489) · [config.py:13512](src/image_correction/config.py#L13512) · [config.py:13525](src/image_correction/config.py#L13525) · [config.py:13541](src/image_correction/config.py#L13541) · [claude_merged_escalation.py:106](src/image_correction/claude_merged_escalation.py#L106)
- **C19:** The historical Claude ledger pin test stays red pending a full byte witness through 658, 664 and 669. The 672-only inverse did not recover the pinned SHA. The synthetic old-ledger cycle is behavioral evidence. [Test](tests/unit/test_edit_arm_verifier.py#L606) · [Witness record](tasks/archive/closed-20261231/R3_CANDIDATE_CHECK_672_TASK.md#integration-fix)

## Decision index shards and the 55,000 budget (decisions 165, 263, 690; R-261)
- **Decision:** `tasks/DECISIONS_INDEX.md` is read through one shared reader ([decision_rows.py](tools/agent-workflow/decision_rows.py)); 18 closed rows moved verbatim to a hashed closed shard, and 29 long pending rows got a hand-written rule cell with the verbatim row behind `[full]` in a full-pending shard ([decisions_archive.py](tools/agent-workflow/decisions_archive.py): `close`, `condense --map`, `verify`). The user raised the index budget from 35,000 to 55,000 characters (decision 690) so every pending rule stays live. Owner doc: [tools README](tools/agent-workflow/README.md#decision-index-shards-decisions-165-263-690).
- **Evidence:** live size 54,690 after the closed-row move alone, 45,426 after a mechanical 150-character cut, 51,983 after the hand-written condensation, 53,179 at acceptance with rows 689-691 and the docs (`verify` OK, budget 55,000). Review of the mechanical cut: REJECT P1, 48 of 59 live rows lost an operative number, limit, negation, scope or core rule (for example 648, 674 "NO Gemini API call", 623, 618 "3 fix rounds"). Fix round 1: a 59-row table (29 condensed by hand, 30 kept verbatim) in the task file, `verify` now checks the `[full]` target byte for byte, 8 of 8 mutants on the new `verify` and `replace_rule` lines killed, the gate sets passed; the delta re-review APPROVED. Detail: [review](tasks/R3_INDEX_ARCHIVE_REVIEW_SONNET.md).
- **Rejected:** any cutter or character cap in the condense tool (the cut is what lost the rules); trimming rows to reach 35,000 (a user decision, answered by 690); reading the full-pending shards in the strict reader (they are not rows of record).
- **Risk:** `verify` does not check the condensed wording, so a hand-written rule needs a row-by-row read against the full shard; a closed-shard name written in live-index prose in any form other than the exact `archive/` link fails every reader (F5, documented in the README); `docs/agent-workflow.md` is at 5,999 of 6,000 characters; `decisions_applied.py check` still reports row 654 as unresolved (it cites an ignored `.tmp/pm-state/` file, true before this change).

## C11 Haiku laptop generation overlay, authority copy and edit refusal (decisions 706, 711, 712; R-261)
- **Decision:** commit 97bf3787 adds `configs/overlays/c11-haiku-laptop-gen.example.yaml` (Haiku 5.5 as planner and `judge` second reader for the 8 GB laptop GENERATION flow only; window `c11-haiku-laptop`, at most 300 calls: planner 200, reader 100; `merged_vlm` off, Option A, 711), the tracked byte-identical copy `configs/authority/lmf691-haiku-20261124T070033Z.json` (sha256 405d7c92...2b40) read only through `ProjectPaths.resolve_authority_report`, and a load refusal for `references.mode auto` + `negation_judgement.mode ledger` + a non-empty `language_fields.authority` (edit C11 stays blocking, 712). 706: Haiku is used because the local 2B reader is not trusted, not because every model is wrong.
- **Rejected:** listing authority in any committed profile (they keep `[]`); leaving `merged_vlm` on (it must be `local_vlm`); reusing the `lmf691-haiku` measurement window or the `store-transfer-649` window; widening the path allowlist beyond `configs/authority`.
- **Risk:** a labelled, temporary cloud route (no local fallback; `allow_cloud: false` fails the job), never Qwen 2B evidence; the 300-call window is unproven live. Edit with authority needs the edit reader or `negation_judgement.mode vlm`.
- **Docs:** [configs/README.md](configs/README.md) (C11 Haiku laptop generation overlay), [haiku arm note](docs/note/R3-haiku-primary-arm.md).

## Embedding refusal cause carried end to end (decision 738, Q43 A; R-261)
- **Decision:** a managed-embedding refusal keeps its real code from the worker to the job record (batch 84eb6f1b = 98b5c0f8 + 2de0dd41). Root cause (demo706 r5, a 503 became knowledge 500 `internal_error`, references 0): four layers each collapsed the code, plus a fifth on the retry branch: the worker catch-all (`managed_embeddings.py`), the server (`embedding_server.py`), the SDK client `from None` (`openai_embeddings.py`), the knowledge catch-all (`knowledge_api.py`), and `auto_reference_client` writing `knowledge_http_<status>` for a retried 429/502/503/504 without reading the body.
- **Contract (additive):** the embedding error body may carry `error.cause` (the backend refusal code); `error.code` values are unchanged. Cause grammar `^[a-z][a-z0-9_]{0,63}$` (`openai_embeddings.py:66`), an out-of-grammar value is dropped; the worker passes a cause only from an `image_correction.` exception plus the fixed `gpu_lease_timeout`/`gpu_lease_failed` (`managed_embeddings.py:77-90`); no library or message text. The error body read is capped at 16 KiB (`openai_embeddings.py:68`). `managed_embedding_timeout` is 504 (`embedding_server.py:614`); knowledge maps the unavailable set to 503 and a timeout to 504 with the specific code (`knowledge_production.py:233-269`). Closed `concept-retrieval-v3`/pool failure sets are unchanged; their causes go to the log only.
- **Classifier sweep (2de0dd41, review F1):** the clients carry a typed `status` beside the code and `correction_gate._client_failure_class` classifies by it (`correction_gate.py:1715-1733`). Intended label change: a coded non-retryable 4xx was `client_error`, now `http_4xx`/`http_401`/`http_403` (set `AUTO_REFERENCE_FAILURE_CLASSES` unchanged). The knowledge handler logs `upstream_status` (an `image_correction` exception's int `status_code`, 100-599; `knowledge_api.py:925-938`).
- **Evidence:** CPU only. New `tests/unit/test_embedding_refusal_cause.py` (39 cases incl. 3 Hypothesis properties) plus log, status and label tests; the new tests fail on the pre-fix trees. Mutants: 12/12 killed (98b5c0f8) and 9/9 killed (2de0dd41). Records: `.tmp/worktrees/r3-lmf-queue/.tmp/embcode/TASK.md`, `REVIEW.md` (ignored, not durable). Pre-existing failures unrelated: `test_wp8_evaluation` accepted-C2 revision and `test_flux2_private_http` `fixture_plan`.
- **Residual (F3, P3):** an external service `internal_error`, or any grammar-bounded remote code, becomes the knowledge public code unchanged (no text, path or secret can reach it). Rejected for now: prefixing external codes `embedding_upstream_<code>`; open for the PM.
- **Docs:** [gpu-execution.md](docs/gpu-execution.md) (`gpu_sharing`), [deployment.md](docs/deployment.md) (troubleshooting), [lessons](tasks/LESSONS_LEARNED.md).

## Decision 740, chunk 2: request-carried budget and k, typed size refusal, record detail (2026-11-26)

- Request contract: `auto-bundle-request-v4` (plain) and `-v5` (route-A concept keywords) replace v1/v3 and carry required strict `max_bundle_bytes` and `per_keyword_max_references`, both hashed into `request_sha256`; the client refuses a request whose budget differs from its own `max_bundle_bytes` (`request_invalid`), so producer and consumer share one value by construction. v1/v3 are refused by the version Literal (422 `invalid_request`).
- Server: a request k above the profile k is a typed 422 `per_keyword_limit_exceeded` (fresh freezes only, before embedding; replays of stored bundles are unchanged); a smaller k governs selection and the threshold set. The measured size is `len(canonical_bundle_response_bytes(bundle))` (the exact served bytes, headers excluded); above the budget the freeze answers 422 `bundle_exceeds_client_bound` with `error.details {measured_bytes, bound_bytes}` before anything is stored. Nothing is trimmed. `KnowledgeApiError`/`AutoBundleError` carry integer-only `details`.
- Client: `AutoReferenceClientError.measured_bytes/bound_bytes` (strict ints; detail parse rejects bool, string, negative, extra keys, duplicate keys, measured <= bound); `response_too_large` keeps only the client's own `bound_bytes` (the peer's declared length is a claim, not a measurement).
- Record: optional `retrieval_failure_detail` in `generation-reference-bundle-v1` (omitted when None, so old digests are unchanged; validated against the failure code), job.json `retrieval.failure_detail`. The correction path records the code only (its evidence schema has no detail field): open item.
- Gate: `retrieval.failure` outranks every other zero reason: `retrieval_failed:<code>` (closed vocabulary, `knowledge_http_<status>` grammar, else `unknown`), `retrieval_failed_contradicted:<code>` beside no-concept or drop evidence; neither is in `KNOWN_ZERO_REASONS`. `resolution_check` stays eligible for the pure `retrieval_failed:` form and the old `reason_unrecorded` only. `previous_job_gate` and `preflight_check` refuse any reason outside the allow list, so they needed no change.
- Config: the generation same-profile check now links the client blob bound and media types to the service (mirrors the correction check). No new profile key.
- Fix round 1 (decision 740): shared validated batch instances and a proof-stripped serialization (C1), the canonical served bytes checked against `api.max_response_bytes` before publication with the stored bytes checked separately (C2, 500 `auto_bundle_too_large`), a client refusal of an echoed bound that differs from the sent budget (`bundle_bound_mismatch`), and tests for the HTTP handler hop and the route-A retry record; a size refusal stays resolution-eligible only through the decision-728 evidence path. Docs: `docs/knowledge-platform.md`.
- Finish round (decision 740): the correction `AutoReferenceEvidence` now carries the same optional, digest-neutral `retrieval_failure_detail` (`auto_reference_evidence.py`, threaded by `auto_reference_stage._retrieve`, now a 3-tuple so no per-job state sits on the shared stage). A found defect: `_error_result` turned a cancel raised while reading an error body into `knowledge_http_<status>`; it now re-raises `cancelled`. Docs: request/bundle/refusal/record/gate text lives once in `docs/knowledge-platform.md` ("Auto-bundle request v4/v5, bundle v4 and typed size refusals"); the route-A anchors and the notes index say v5. `docs/architecture.md`, `contracts/` and `prompts/` do not describe these versions (grep), so they are unchanged. None of the edited docs has a `doc_budgets.json` entry.

## Test UI outcome vs lifecycle and the stack launcher (R-267, fix round live-1, 2026-11-27)

- Evidence: live smoke 1 (profile `local-8gb`, one generation job, run `ui-20261126t222901-75455f`) ended flow `completed`, stage `exit_code 1`, label `unverified`, `pipeline_passed false`, yet the page showed `completed` and captioned the image DELIVERED. Root cause: `RunRecord.state` is a lifecycle token and the stage entry kept only `passed`/`exit_code`, so the label and reason codes lived only in the raw terminal row.
- Decision: keep `state` (compatibility) and add a server-computed `outcome` and `summary` (`src/image_correction/test_ui/outcome.py`, computed on read, not persisted, so stored records stay valid). The vocabulary is the shared `deliverable_label.DELIVERABLE_LABELS` (protocol-bound; no new word list); absent, out-of-vocabulary or label-vs-flag-contradicting records read `unknown`, never a pass. Rejected: a JS copy of the rule (drift) and form fields for n and seed (R-267 says no free parameter editing; the seed used is shown instead). Generate-then-edit with a non-pass generation shows the generation label and the edit stage as not run.
- Launcher: `scripts/r3_e2e/test_ui_launch.py` with `configs/evaluation/r3-test-ui-launch.example.yaml` (`r3-test-ui-launch/1`, every field required) closes the live-smoke gaps 2, 4 and 5 as tooling: gates (ports incl. 8080/8090, GPU idle, RAM), start in order with PID recorded at spawn, `sample` of VRAM, RAM and listening ports, `down` in reverse with a port-free check. Every port, timeout, interval, gate, path and command is a profile value; retained literals are protocol-bound (schema tag, state file name, `@path:` prefix) or safety-bound (loopback health hosts, `.secrets` refusal, child environment keys). Whether the managed 8080/8090 servers start on demand and who stops them stays `unmeasured` until a live run uses `sample`.
- Evidence of testing: CPU only. Targeted mutants on a scratch copy killed 8 of 8 (dropped label check, swapped pass token, dropped label/flag agreement, first-stage flow outcome, image flag by role only, launcher stop order, disabled port gate, down hiding a busy port). The launcher was never run against real services and the changed page was not re-run live (`not_run`). mypy (strict, win32 and linux) is clean on the four UI test files, including 11 older test-file errors that already existed at HEAD (loose annotations; the prepush mypy set is `src/image_correction` only).

### Test UI launcher and outcome, review fix round 1 (R-267, 2026-11-27)

- Two reviews rejected the launcher: `down` signalled recorded PIDs without proving they were this run's processes (PID reuse, a second `down`, PID 0 or negative reproduced), one raising kill skipped the remaining stops, the POSIX group was not signalled once its leader exited, and a service label outside the token grammar read `passed` through the flag.
- Fix: the host records `(pid, creation time)` inside `spawn` (a failed record or Ctrl-C stops that child there); `kill_tree` compares the creation time first and never signals a different one; the state file is a strict schema (`r3-test-ui-launch-state/1`, `pid > 0`, names and ports must be in the profile), rewritten atomically after each stop, so a second `down` is a no-op; each stop is isolated (`failed` entries, exit 2, retry on the next `down`); the POSIX group is signalled by recorded pgid (= pid, `start_new_session`). Rejected: `psutil` (pinned only in `requirements-ocr-paddle.txt`, not in the core set), `tasklist` (replaced by `GetProcessTimes`). Residual: a PID reused between the identity check and `taskkill` (microseconds) is not closed on Windows.
- New required profile fields `stop_command_timeout_seconds`, `stop_poll_seconds` replace the literals `grace + 30` and `0.1`. Outcome: `stored_label` keeps a non-token label as `unrecognised` (unknown outcome, image not delivered); legacy unlabelled records keep the flag rule, now stated exactly in the `with_outcome` docstring.
- Evidence: CPU only, labelled host double plus one real idle child per test; no real service touched; POSIX leader-exited test skipped on Windows.

### Decision 860 planner-failure resolution (R-261, R-267)

- Preserve the decision-728 receipt format for infrastructure resolutions and add an explicit discriminator for the planner case. The incoming gate check provides the rerun time bound. The actual job rerun remains PM-owned. [Record evidence and verification scope](docs/note/r3-e2e-acquisition-and-generation.md#s25-planner-resolution-decision-860-r-261-r-267)

### R-261 offline regression expectations

- AUD-040 (`1b16bf20`) retired the embedded listener on six pinned profiles. Pin their resolved settings and restore the exact predecessor listener block only for historical digest checks. [Digest tests](tests/unit/test_auto_reference_off_golden.py)
- Decisions 869/870 (`5b740b39`) govern the standalone planner and reader labels. The count pairing test covers their primary-arm pairings and retains fallback and cross-role refusals. [Label tests](tests/unit/test_claude_count_route.py)

- C13/C25 runtime-config slice 1 derives collection caps from the existing closed vocabularies. Keep the bound at tuple parsing so oversize input fails there, before the uniqueness and other profile checks. [Collection bounds and verification](docs/note/R3-CEILING-SWEEP.md#runtime-configuration-collection-bounds-c13-slice-1-r-261)

### AUD-042 hosted reader and AUD-PERF-002 GPU roster (R-261, R-118)

- Decision 262 outranks the decision-649 cloud reader on a rented host: the hosted Vast overlays carry no `claude` block, read with the configured local VLM, and the renderer refuses a hosted document with `allow_cloud` true. Open B1 (PM decision pending user review): the knowledge service profile cannot name a local reader, so hosted store receipts stay uncertified. Rejected: keeping the Claude reader with `allow_cloud` false (the loader refuses it). [Plan note, section 11](docs/note/R3-vast-round-plan.md#11-store-transfer-reader-decision-649)
- The flow roster is admitted with `resource_admission.admit_static` against the L40S host file. The committed DINO flows exceed the card by 989,168,128 B on unmeasured figures and are refused, not lowered to fit. [Plan note, section 9](docs/note/R3-vast-round-plan.md#9-warm-pool-step-0-analysis-items-1-3-built-in-batch-f-the-measurement-is-not)

### Non-text mark inventory and source-mark enforce (AUD-009, decision 840; R-261, R-262)

- Chosen: one source inventory plus one SOURCE+CANDIDATE compare call per gated candidate, kinds free-form from the model (no word list). Rejected: two independent inventories matched by box and kind string (box drift and kind spelling make it block-only at best).
- PM-approved Step 0: local only, cloud refused with `mark_inventory_cloud_budget_pending` (837 Q132); `block_only|attest` with the 537 listing; nested required block, `enabled: false` in every committed profile; an empty complete inventory attests absence only under `attest`. A disabled block is left out of the identity digest, so profile digests are unchanged.
- Accepted limits: a source with no text never passes the text half; multipass, transformed-frame and replay paths stay unverified under enforce; the coordinator replay re-gate refuses a decision carrying `source-marks/1` (fail-closed). Box precision and latency are unmeasured (labelled doubles only). [Behaviour and keys](docs/note/R3-text-check.md#candidate-verdicts-and-text-mark-shadow-r-261-r-262)

### b1fix: planner V34, verifier failure evidence, prompt text record (R-261, R-262)

- C1: the wire schema gains `minLength: 1` on `clarification.question` and the prompt says to omit a clear prompt's clarification. Rejected: normalising an empty question to "absent", because the 4 captured replies carried `none` (blocks the edit, R-260) or `usable`, so that would guess the outcome.
- B: a refused verifier reply records a closed `output_reason` plus a declared-name `output_field`, never the text. The raw-reply capture is opt-in (`verification.output_failure_capture`, off in every committed profile) and mirrors the planner capture. The count routes classify but do not capture.
- A4: `generation_pipeline.prompt_text_record` is opt-in and off. User decision 567 keeps rewritten text out of the record, so turning it on is a **PM decision pending user review**. The edit flow's ledger `enhanced_prompt_sha256` and the request document stay sha-only under the same decision.
- A3: audit negative labels drop the id scaffold; the verifier labels keep theirs. [Note](docs/note/R3-b1fix-planner-verifier-evidence.md)

### cntbuild notes and the ratchet3 pass (decisions 929, 930; R-261)

- cntbuild: `n.when_count_requirement` has no `le=` cap; a model validator refuses a value above the request-parser bound at load (protocol-bound, the bound `n.default` carries), which avoids a new le-cap inventory row. A job record written before decision 929 has no `candidate_count`, so resuming such an in-flight job past planning is refused (fail closed; jobs at upgrade only). The count repair bypasses the decision-410 correction limits only for a verified wrong count, which the limits would not skip anyway. Keys: [configs/README](configs/README.md#count-n-count-repair-audit-na-and-capture-keys-decisions-929-930-b1fix); behaviour: [docs/verification.md](docs/verification.md#count-observation-and-attestation-r-050-r-073-decision-295-task).
- ratchet3 (fixtures, pins and docs only, no src edit): the cntbuild merge kept the root side of the literal-table and ceiling-compare fixtures (37 file hashes and 14 anchors re-derived; no table added or removed). b1fix's two opt-in leaves (`output_failure_capture`, `prompt_text_record`, both off) are reversed by `restore_pre_b1fix_capture_leaves` / `pre_b1fix_base_profile_bytes` in every historical identity pin, and the six embedding-retirement digests follow the new bytes (removing both leaf sets reproduces the earlier pins). The two Vast VLM member profiles were regenerated by their renderer.
- cqual-fix (R-073, R-253, R-261; 2026-12-11): the qualification verdict had no positive-side term, so the cntset-20261210 Qwen 2B run (184 of 184 readings unverifiable, 0 attested) passed with zero false attestations (the model always answers `none`/`unknown`: model-bound, DIAG in the task file). New required threshold `count_verification.qualification.min_attested_positive_rate` (float above 0, no source ceiling; a value above 1 only makes every run fail): run-wide attested positives / positives, so zero attested can never pass; every builder (run, agreement combine, rescore, sam) goes through `summarise`. **User-approved (decision 935):** committed value 0.8, from `report-claude-v2.json` (55 of 68 positives attested = 0.81; total 26/29, relative 29/39); other reports: agreement 29/68, sam 37/68, old Qwen 0/68. Reports written before the key do not load (`Thresholds` forbids a missing field) and must be requalified; the report-only `sam_count_sweep` gate (`meets_gate`) has the same vacuity class and is left as a residual. 
- Root cause of the six `test_store_transfer_*` failures: integration commit 36c1dd20 (AUD-042, decision 924) removed the Claude block and the cloud policy from the three Vast overlays, but the tests read the decision-649 Haiku window from the hosted knowledge-service document. They now compose the window from the surviving local-machine demo overlay over the 8 GB base; two expected messages name the parity and role-limit checks that now fire first (the refusals are unchanged).

## Attested violated rows in the correction (corfix, 2026-12-11; R-261, R-260, decisions 537, 943)

- **Gap:** a generation verifier could attest a prompt negative violated while the correction's 2B audit read it `satisfied`; the correction settled NO_OP and the user kept the unwanted object. `CorrectionHandoff.attested_violations` (required, no default) now carries the attested non-count rows (`generation_acceptance.attested_violation_rows`: trusted report, provider listed, status VIOLATED; COUNT and count-linked rows stay with decision 930). They travel `PriorGenerationMaterial` -> `AuditInvocation`, are bound by `attested_violations_sha256` in the upstream metadata and re-checked against the trusted ledger.
- **Invariant (fail closed):** after reconciliation an attested id that is not a VIOLATED requirement of the plan is `not_corrected/verifier_violation_unplanned` (`correction_gate._unplanned_attested_violations`, before the no-op branch; the runtime settles the automatic NEEDS_REVIEW exit as G01). Unattested and unknown rows are untouched. Row kinds other than negatives (attribute, relation, identity) are carried as violated rows and never given a removal.
- **Fix 2:** `authorize_change` admits an attested ordinary negative as `object_remove` (operation `remove`, `RegionSelection.ALL` on the entity carrier) only under a ceiling that lists `object_remove`; `RequirementTag.attested_violation` and `ChangeKindGate.attested_violation_requirement_ids` (dumped only when non-empty, so the policy digest of every other job is unchanged). Edit-flow (`requested_edit`) negatives keep today's rule. Prompt `OBSERVATION_AUDIT_EDIT_V15` is used only when such a row is marked.
- **Route (decision 943; user: let the diffusion model remove it from the prompt, no SAM):** `generation_pipeline.correction.attested_removal.route` is a required profile value (`sam_mask` or `prompt_only`). `sam_mask` is implemented and committed in every profile (the proven SAM 3 plus masked-edit path). `prompt_only` is implemented by promrm (decision 943, both routes exist so the live A/B on gen-neg-03 can pick the committed value; committed profiles keep `sam_mask`, the PM flips after measuring): one maskless instruction edit of the whole candidate through the existing Images Edit capability interface. Design: the carrier is the wire-omitted `CorrectionPolicy.attested_global_removal` flag, set only by the generation adapter for this route (it needs `allow_global_edit` and an `object_remove` grant); the plan marker is a `global` edit with change kind `object_remove` over NEGATIVE rows only (`global_edits.attested_global_removal_edit`). `change_kinds.authorize_change` is the one place the attestation is checked: operation `global` over a negative passes only with the flag, every bound row an attested unflagged `object_remove` negative, edit kind `object_remove` and scope `whole_image`; the ceiling and request grants are read at the kind's own `(object_remove, target)` pair, so a ceiling that lists `object_remove` is the permission and `SCOPES_BY_KIND` is untouched. `approved_global_regions` (the one function behind the three downstream re-validations: `candidate_coordinator`, `reviewed_authorizations`, `support_assembly`, plus `audit_plan`) skips the per-requirement GL rule only for that shape and only with the flag plus both permissions; every other global edit keeps the old rule. The instruction is built by the application from the ledger entity text (`Remove every visible instance of {entity} from the image. Change nothing else.`), never from the reply, with no word list (revision `OBSERVATION_AUDIT_EDIT_V16`). Under the flag an attested negative can no longer take the masked `remove` plan (never a silent `sam_mask` fallback). Route eligibility gains the per-job fact `global_removal`: a mask-bound route skips it (`editor_placed_route_mask_bound`), the capacity-one FLUX global projection is admitted for it like for an editor-placed ADD (`capacity_one_route_orderable(global_removal=...)`, coordinator `_stored_global_removal`, operator mint, executor plan check). Load refuses `prompt_only` without `permissions.global_edit`, without `object_remove` in the ceiling, outside `mode: after_generation`, and without a mask-free Images Edit route in the correction route chain (a capacity-one one only when its listener declares the global projection `qualified`); the ungated harness never approves it. After the edit the normal verification runs (the attested row must be satisfied; preservation checks run as for any global edit and are reported). Pixel-integrity rules are unchanged (no compositing). No live evidence yet: the A/B is the PM's.
- **Accepted limits:** an `already_ok` plan row for an attested non-negative row is refused explicitly by the gate (no silent satisfied); count rows keep the decision-930 path; reference refill, the bogus 2B count row and `binding_mismatch` are out of scope.

## Count wire: plain integers plus a typed status (cgram, 2026-12-11; R-073, R-253, R-110, R-256, R-261)

- **Evidence (measured, laptop GPU, Qwen3.5-2B GGUF, llama.cpp `json_schema`):** the V04 `requested_number`/`counted` fields were `anyOf [integer, enum "none"/"unknown"]`; 5 of 5 probe replies took the string branch although the evidence text stated the right count (`runs/count-verifier/cntset-20261210/probe-raw-2/*.anyof.raw.txt`), and the full qualification was 184/184 unverifiable (`report-vlm-qwen2b.json`). The same prompt with integer-only fields gave 5/5 exact and correct (`*.integer.raw.txt`). The Claude route already typed 190/190 (`report-claude-v2.json`).
- **Decision (PM brief cgram):** every count field is a bounded integer; the honest "cannot count" is a separate typed enum `count_status` (and `source_count_status`) after the number: `counted one by one` or `cannot count`. Revisions bump `OBSERVATION_VERIFY_V04..V07` to `V08..V11` and `GEN_OBSERVATION_VERIFY_V02` to `V03` (the prompt text and schema both changed; V02/V03 count-free calls are unchanged). Shared by every route (local grammar, Claude `json_schema` and `prompt_only`, Gemini, the diagnostic): one schema, one parser (`observation_verify._wire_count`).
- **Fail-closed invariant:** a count is read only from a real `int` (never bool, float, string or null) whose status is exactly `counted one by one` and which lies in `0..999`; `cannot count` voids the number whatever it is; any other status or number type refuses the reply (`count_malformed`); the form `no number` never reads its placeholder `requested_number`. Nothing is coerced from text. `cannot count` leaves `observed` null, so the row stays `unverifiable` and never attests.
- **Side effect (measured, `test_claude_v16_limits.py`):** the old count items used two or three union-valued parameters each, which capped the Claude `json_schema` wire at 8 generation or 5 edit COUNT rows (16 union parameters); the new items add none, so the cap no longer binds (20 rows measured at 0 unions).
- **Class sweep (anyOf escape on VLM reply schemas):** fixed on the attesting verification path: `observation_verify.py` `_count_item` (`requested_number`, `counted`, `source_counted`; V08 to V11 and GEN V03 share it). Not changed, same shape, PM call: `count_removal.py:734` `visible_count` `anyOf [integer, "unknown"]` (count-removal selection on the audit VLM; an `unknown` refuses the removal, fail closed); `observation_audit.py:634` `remove_count` `anyOf [integer >= 1, "none"]` (edit planner, not an attestation). Null escapes that are not a number-or-string enum: `count_source_counter.py:83`, `count_reader.py:299`, `sam_count_route.py:109`, `qwen_client.py:392`.
- **Not measured:** the live Qwen 2B behaviour of the new V08 shape (the `count_status` field after the number is `unmeasured`; the integer-only probe had no status field). The PM re-runs the probe and the qualification.
- Tests: `tests/unit/test_count_status_wire.py` (schema shape, probe replay from `tests/fixtures/count_probe_qwen2b_20261211.json`, attack classes, Hypothesis on the reader), `tests/support/count_wire.py` (scripted items), `test_vllm_local_schema_guard.py` re-pinned (five verification digests), `test_claude_v16_limits.py` (union cap test replaced).

## Blind count verifier (decision 940, task blindcnt, 2026-12-11; R-261, R-073)

- **Defect:** Haiku count qualification had 8 false attestations in 126 negatives, all with observed equal to claimed (anchoring on the number shown). The number reached the model by four routes: the row text, `original_prompt`, the `requested_number` reply field and the `requested_form`/`answer` fields the model echoed.
- **Decision:** the verifier never sees the claimed number. A count row shows `count: <noun>` (`blind_count_label`, from the planner's checked noun quote, else the bound entities, else a generic label); `original_prompt` is omitted from a call that asks a count row; the reply carries only `evidence`, `counted`, `count_status` (+ `source_counted`, `source_count_status`). `blind_count_basis` and `blind_count_status` (`count_observation.py`) derive the form and number from the checked `CountReading` and decide met / not_met / unverifiable in the program. No word list was added.
- **Fail-closed:** cannot count, an out-of-range count, no reading, an unbound noun, an unknown SOURCE count and removal of all instances are `unverifiable`; a wrong integer is `violated` (it was `unverifiable` before); a relative ADD row stays unverifiable (F-A4-1).
- **Revisions (protocol-bound):** `OBSERVATION_VERIFY_V12..V15` and `GEN_OBSERVATION_VERIFY_V04` replace V08-V11 and GEN V03 (kept parseable in the `verification_contracts` Literals as retired evidence). Staleness of old qualification reports comes from the route-identity prompt fingerprint, which now differs (`test_blind_count.py`).
- **Class sweep:** one shared prompt and assembly path serves generation (`build_generation_call`, which now uses `GEN_BLIND_VERIFY_SYSTEM_TEXT + COUNT_SYSTEM_TEXT`), edit, the qualification runner (`trial_request`), claude, gemini and the local VLM. `count_check_status` is kept for `sam_count_route.py`. Reference verify (`claude_reference_verifier.py`) rides the same call builders and carries only the prompt's hash, so it shows no number either.
- **Pins moved (each proved by its own test):** the five verification digests in `test_vllm_local_schema_guard.py` (structure pins unchanged), `language_table_registry.json` and `tasks/archive/closed-20261231/R3_T93_RATCHET_SLICES.json` (`_COUNT_KEYS`, `_SOURCE_COUNT_KEYS` 4 to 3 entries; changed digests of four count tables; `RELATIVE_FORM` row removed), `literal_table_inventory.json` (new source hash of `verification_contracts.py`), `ceiling_compare_review.json` (line anchors only).
- **Not measured:** live Haiku behaviour of the blind shape; the PM re-runs the qualification (no paid or network call was made here).

### Review fixes (task blindfix; bcrev P1-1, P1-2, P2, P3c)

- **P1-1:** a counted removal writes its number in the region purpose ("N of the visible X selected for removal"), which reached the call as `requested_change_scope`. A call that asks a count row now shows each region's `support_kind`, `requirement_ids` and `edit_ids` only (`blind_change_scope`, an allowlist, `observation_verify.py`); the stored scope and its hashes are unchanged.
- **P1-2:** the mint (`language_fields._noun_problem`) refuses a noun quote whose content span (layout whitespace stripped) overlaps the count quote in the item excerpt (`count_noun_overlaps_count_quote`), by position only. A noun inside a longer count quote ("two cups" / "cups") is refused too: the planner contract asks the count quote to be the number alone. Cost: a legacy v3 payload whose repeated numerals force a longer count quote loses its noun binding (the count stays unverifiable, never a pass); the contextual v6 payload locates the quote in the item's own excerpt and is not affected.
- **P2 (accepted limit, PM decision):** a sibling non-count row in the same call may still quote the prompt's number; qualification trials have no sibling rows (`docs/verification.md`).
- **P3c:** `_wire_count` takes a status always (the `requested_number` path is gone); `EDIT_FORMS` and `GENERATION_FORMS` (no source user since the blind protocol) and their docs lines are removed, with the registry rows and two ratchet rows (now `dead`, `__all__` digest moved) re-proved by `test_language_table_ratchet.py`.

## Reference refill and correction references (decision 942, task refon, 2026-12-11; R-261, R-260)

Full note: [docs/note/R3-refon-correction-references.md](docs/note/R3-refon-correction-references.md).

- **Root cause** of lr779 `gen-vn-01` (pool 4, reserve 0, `refill_none_available`): the knowledge service returned no reserve entry. (A) the reserve view needs a `knowledge_blob_rasters` row and legacy blobs have none (`dropped_blob_metadata_unavailable`); (B) a dropped extra kept its slot and the resolver never tried the later pool assets. The refill code itself was correct.
- **Fix:** `knowledge_production._auto_reserve_verifier` (a missing row falls back to the primary verifier once; fail closed to a drop) and `knowledge_auto_bundles.resolve_keyword` (a dropped reserve-slot candidate is replaced by the next gate-accepted pool candidate; primary slots keep D7; a replacement of another identity clamps). No cap was raised (`reserve_per_keyword`, `max_refills_per_concept`, `max_calls_per_job`, `max_references_per_call`).
- **Config:** two new laptop fragments (`demo-8gb-correction-references.yaml`, `c11-haiku-laptop-gen-references.example.yaml`); the L40S flows already compose `vast-edit.yaml`. The `.local` laptop profile is patched by the PM.
- **Accepted limit, PM decision pending user review:** the frozen service bundle is withheld whole when any member was dropped, so a refilled replacement does not reach the correction; passing the kept subset needs the corfix `CorrectionHandoff` region. `second_reader` adds one reader call per correction job to the window's `reader` role limit.

## Reference second look (decision 945, task refsec, 2026-12-12; R-261, R-234, R-260)

Details: [docs/note/R3-reference-second-look.md](docs/note/R3-reference-second-look.md), [prompt contract](prompts/vlm/generation-reference-second-look.md).

- **Root cause** (lr779 vn-01, vn-04): the first verifier judged every row in one call and called a row `met` for an object that only shares the reference's name (a stone basin for a clay jar, boulders for stone hands). Identity judgement is per reference, not per row.
- **Fix:** `generation_reference_second_look.py` asks each satisfied, reference-bound row once more with the candidate and that row's references; `acceptance.judge_candidate(second_look=...)` lowers the row on `not_met` and makes it unverifiable on any other outcome, and a covered row nobody asked about is unavailable. It never raises a status.
- **Decision:** the pre-generation `reference_verify` check does not fit (no candidate), so only its adapters, admission, role limit and window are reused; no new ledger role. `calls_per_job` (check plus second look) replaces `max_calls_per_job` in every ceiling check.
- **Review round 1 (refrv F1, F2):** the stage wall is `verification_seconds + second_look.timeout_seconds` while on (`verification_stage_seconds`, used by the accept stage, the count_reseed verify stage and the round-fit check); the call cap and the timer are held per job id in `SecondLookStage.budgets` (dropped in `release`), not per accept pass. The two text-check deadlines keep `verification_seconds`. `gemini_generation_verifiers` imports `CANDIDATE_LABEL`.
- **Config:** required `second_look` block, `mode: "off"` in all six committed profiles; the live keys go into the ignored local profiles by the PM.
- **Open:** the second look adds about one call per bound row per candidate; its latency and its real catch rate are unmeasured.

## Identity judge route (decision 950, task idjudge, 2026-12-12; R-261, R-234, R-260)

Details: [docs/note/R3-identity-judge-route.md](docs/note/R3-identity-judge-route.md).

- **Root cause** (lr779 vn-01): the local 2B model judged the wrong image (r32, r34) a match for 2 of 2 references and the right one (r35) 0 of 2: a hard `reference_identity_mismatch` false negative. The user's decision: move the judge off the local model, and keep it model-neutral ("support other models").
- **Fix:** required `acceptance.identity_judge` (provider, model, per-job cap, timeout); `generation_identity_judge.IdentityJudgeRoute` turns one `ReferenceVerifyCallable` (local stage client, `ClaudeReferenceVerifier` or the Gemini verifier) into the unchanged `JudgeCallable`, fail-closed to `unknown`; labels `REF<n>`; `IdentityEvidence.judge` and `verdict_summary["identity_judge"]` name what judged.
- **Decision (role):** reuse `reference_verify_primary` / Gemini `reference_verify` (already granted in the laptop window and its manifest); a new role would need new grant tables, ledger limits and manifest hashes. The role's per-job cap and window ceilings hold `reference_verification.calls_per_job + identity_judge.max_calls_per_job` (`reference_role_calls`).
- **Accepted limit, PM decision pending user review:** identity is still judged for a candidate that already has a violated row (the cap bounds the spend); the committed profiles keep the local judge until the PM sets the local override.
- **Open:** the live effect on vn-01 and the added latency are unmeasured.

## Audit fix batch 2: fold contract, model literals, literal classes (decision 953, task auditfix2, 2026-12-12; R-261)

- **Fold contract (audit 16):** `lenient_key` keeps its code (NFKC, then `fold_composed_letters`: canonical decomposition, then the Unicode name `<BASE> WITH <modifier>`); the contract text was wrong ("NFKD", "a different letter still fails") and now states the rule. Side effect: `ø`, `ł`, `ħ` read as `o`, `l`, `h` in lenient mode exactly as `đ` does (Q4, decisions 346/347); `ð`, `þ`, `æ` and cross-script homoglyphs still fail. No per-letter table; Hypothesis properties pin the script invariant. [R3-text-check](docs/note/R3-text-check.md).
- **Model literals (audit 18):** no source module but `gemini_models.py` holds a reviewed Gemini model id or hosted revision. The probes send the profile's model (refused unless reviewed, of the right kind and in `gemini.approved_models`); smoke and reference evidence carry `model_id`, `model_revision` and resolution as plain fields checked by `require_reviewed_evidence_identity`. AST guard: `test_gemini_model_identities.py`.
- **Literal classes (audit 12, 17):** each retained literal named by the audit carries one class in its comment (`claude_settings` thinking minimum: protocol-bound API minimum; `count_qualification` limits: protocol-bound parser limits; `FLUX_REFERENCE_MAX_PIXELS`: artifact-bound; `LEGACY_*` caps: artifact-bound digest compatibility, the temperature one also a runtime capability). `max_schema_repairs` (0/1: `request_validated` makes one repair request), `candidates_per_round` (4-digit candidate route index) and SAM `max_count` (SAM query bound 128) stay protocol-bound with their code reason; their refusal tests exist.
- **Count report pass (audit 2):** a stale artifact, not a code path: `report-vlm-qwen2b.json` predates `min_attested_positive_rate`, so the loader refuses it ("thresholds.min_attested_positive_rate: Field required"); `summarise` needs `attested_positives / positives >= rate > 0`. New test: a stored `passed: true` over zero attested positives is refused on load (report, summary or both).

## Add jobs whose host was named on every row (task addrel, 2026-12-13; R-261, R-260)

Details: [docs/note/R3-addrel-host-binding.md](docs/note/R3-addrel-host-binding.md).

- **Root cause** (lr779 obj-01 r4, r9): the local 2B observer proposed `add_missing_object` with the host's name ("windowsill") on every row and judged the seen host `violated`; one group held the anchor and `_bind_group` refused `automatic_add_relation_unestablished` before any placement call.
- **Fix:** `relation_hosts` (checked anchor of an add-proposed relation row with a `visible` verdict) leaves the add set and stays keep context; a label equal to the host's takes the ledger text of the plain-noun subject (`ledger_plain_noun_entities`) or is refused `placement_target_ambiguous`; an accepted placement lets the host row be `satisfied`; `automatic_reason_for_codes` reports a root cause before `placement_not_attempted`. No word list; unseen hosts keep the old refusal.
- **Not fixed (findings):** obj-02 `request_ambiguous` is the planner's own `none` clarification honoured by the gate (R-260; product decision); attr-02 `observation_recommendation_conflict` is a 2B verdict on the entity row (needs a prompt or reader experiment); cnt-01 stays a correct `relation_unsupported` refusal (relation read as `other`); vn-03 is a correct `kind_unsupported` refusal whose reason was mis-ordered (fixed).
- **PM decision pending user review:** the audit provider is the local `qwen35-2b` in the laptop overlay; moving it to `claude` is a paid-call decision not taken here.
- **Open:** live effect unmeasured. `observation_audit.py`, `language_fields.py` and `automatic_placement.py` are in the hash-scope lists of `flux2_private_http.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py` and `gemini_reference_smoke.py`; no list was edited, but the recorded source digests of those files change.

## Integrated batch acceptance notes (`b2670c83`..`8dd34b8c`, 2026-12-13; R-261, R-260)

- **`rmverify` (`b2670c83`, RC-1 + RC-7):** Single-pass named-edit verification now forwards `deadline_monotonic` through `VisualVerifier.verify_live` and `verify_generation_live` (`_dispatch` in `src/image_correction/visual_verifier.py`) and requires an explicit `deadline` in `NamedEditStageClient.complete` (`src/image_correction/claude_runtime.py`). Structural polarity helpers (`RequirementBinding.removal`, `requirement_is_absence`, `requirement_is_positive_repair` in `src/image_correction/editor_contracts.py`, populated by `_edit_is_removal` and `_is_removal_requirement` in `src/image_correction/editor_projection.py`) now drive all 6 `ROUTE_PROMPT_IDS` renderers (`EDIT_INSTRUCTION_V06`, `FLUX_CORRECTION_COMPACT_V1`, `FLUX_REFERENCE_COMPACT_V2`, `QWEN_IMAGE_INDEXED_V1`, `GEMINI_INDEXED_V1`, `SDXL_CLIP_V1`) plus `sdxl_native_prompt` (`src/image_correction/local_editor.py`).
- **`cired5` (`cbd193be`):** Updated 15 red CI fixtures and ratchets to match the `singlesel` selection enum and the `_ATTR_02_R4_LEDGER` / `EDIT_REPLY` / `FIRST_EDIT` language-table ratchet.
- **`negplan` (`59004f17`) + `02066466` (decision 963):** Planner revisions `REQUIREMENT_LEDGER_V47`, `REQUIREMENT_LEDGER_V48`, and `REQUIREMENT_LEDGER_RETAG_REPAIR_V47` (`prompts/vlm/requirement-planner.md`, `contracts/REQUIREMENT_PLANNER.md`) route participantless preservation clauses to `non_visual` and unflagged entity-anchored preservation to `negative` (`negative_target="predicate"`). `correction.review.automatic_plural_approval` is configurable (`refuse` in committed profiles, `allow_all_within_limits` in local G29, checked at `src/image_correction/correction_review_operator.py`).
- **`T13` (`e6d97e0c`):** Synced 15 stale prompt, wire, and template IDs across `prompts/vlm/merged-vlm.md` (`merged_vlm_v20`, `merged_vlm_v21`, wire `merged-vlm-v5`, `requirement-planner-wire-v15`, `V35`) and `prompts/vlm/requirement-planner.md` (`REQUIREMENT_LEDGER_V47`, `REQUIREMENT_LEDGER_V48`, `REQUIREMENT_LEDGER_RETAG_REPAIR_V47`).
- **`addplace` (`aaff8725`, decision 969; R-261, R-260):** In `src/image_correction/observation_audit.py`, `_verified_host_boxes` matches hosts by durable identity (`requirement.id == anchor_id`, `requirement.text == anchor.name`, IoU `>= host_match_min_iou`) and `_validate_placement` exempts only ID-verified `host_boxes` from `protected` while admitting `existing_boxes`, `anchor.box`, `host_boxes`, and `scene_boxes` as `occludables`. `_relation_readings` (`status == "ok"`, `not reasons`, `polarity == "affirmative"`), `_negated_requirement_ids`, `_subject_candidates`, and `_bind_group` fail closed (`RELATION_UNESTABLISHED`, `TARGET_AMBIGUOUS`) on negated relations, non-affirmative readings, `has_unbound_dependent`, or multi-subject ambiguity.
- **`T19` (`af15db67`) + `t19seltest` (`b72bc1dc`, decision 315):** `src/image_correction/count_reader.py` (RC-4) resolves enclosing `COUNT`/`OBJECT_ADD` span ownership in `_placement_owner` and `count_targets`, unquantified rejection codes (`COUNT_READER_REJECTION_CODES`), and `StagedCountReview` capture provenance (`capture_label`, `capture_sha256`). `src/image_correction/count_removal.py` (RC-5) supports v6 `kind=COUNT` `basis=removed` in `_requested_k`/`_bindings` and configurable `CountRemovalLimits.tie_break_policy` (`"refuse_ambiguous"` -> `COUNT_REMOVAL_SELECT_V01`, `"select_eligible"` -> `COUNT_REMOVAL_SELECT_V02`) wired from `correction.review.automatic_count_removal.tie_break_policy` via `_count_removal_limits` (`src/image_correction/requirement_runtime.py`) and `src/image_correction/correction_review_operator.py`.
- **`T10 addschema` (`0f7c9e5c`):** In `src/image_correction/observation_audit.py`, `_pinned_add_target` and `edit_schema` pin `target` `const` to `by_id[target_id].text` for `plain_noun_phrase` `object_add` entities with `"add_missing_object"` when `attribute is None` and no `"existing_object:*"` action exists; bumped `OBSERVATION_AUDIT_EDIT_V22`, `OBSERVATION_AUDIT_EDIT_V23` (`ATTRIBUTE_EDIT_REVISION`), `OBSERVATION_AUDIT_EDIT_V24` (`COUNT_REPAIR_EDIT_REVISION`), `OBSERVATION_AUDIT_COUNT_V03` (`COUNT_REMOVAL_EDIT_REVISION`), and `OBSERVATION_AUDIT_QUOTE_V03` (`COUNT_REMOVAL_QUOTE_REVISION`).
- **`refsauto` (`8dd34b8c`, T11, decision 804):** Preserves wire-alias model identity (`response.model_identity or response.model`, including `NegationJudgeReply.model_identity` in `src/image_correction/auto_reference_negation_judge.py`), composes Path A `placement_limits` in `auto_reference_stage_from_settings` (`src/image_correction/requirement_runtime.py`), and binds route-0 reply digests in `_verify_auto_reference_placement_binding` (`src/image_correction/automatic_placement.py`). `src/image_correction/auto_reference_safety.py:34` (`subject_is_safe`) remains untouched as an open PM decision for `edit-vn-03` (`subject_unsupported`).
- **Scope / measurement note:** CPU tests and documentation updates only; live GPU/L40S effects across `rmverify`..`refsauto` remain unmeasured until the next live round.
- **`n7fix` (R-261, R-259; replaces n7rca's planner change):** The planner repair-class change of n7rca (`field_extra` and other final labels reaching the one repair) is taken back: `docs/note/R3-planner-v16-binding.md` records `field_extra` final as a user decision and the user has not decided; the credential check on `refused_content` was only needed by that widening and went with it. Kept: `observation_audit._text` distinct sentences and the edit schema `description` of the `instruction`/`target` bounds (lr779-edit-vn-02-r13: 82 characters against 80), which changes every edit call, so all seven edit revisions moved (`V22`..`V24`, `COUNT_V03`, `QUOTE_V03`, `V15`, `V16` to `V25`..`V29`, `COUNT_V04`, `QUOTE_V04`). New: a counted removal no longer keeps the entity it takes from (`counted_removal_source_ids`, used by `assemble_audit_plan` and `editor_projection.editor_requirements`), because lr779-edit-cnt-02-r9 sent "Remove: one of the birds" and "Preserve: birds" in one prompt. Live effect unmeasured (FLUX kept all five birds; cause measured only as the prompt contradiction, no GPU A/B).
- **`n7fx4` (R-261, R-259):** A replaced source bound in its own replacement edit no longer aborts the FLUX prompt compile (every replace job with a still-visible source ended `planning_requires_review` / `flux_prompt_compile_failed`: `editor_requirements` raised "an editor repair binds an inapplicable requirement" because `plan_replaced_entity_ids` excludes each edit's `replacement_source_id` while that id is in the same edit's `requirement_ids` by design). `editor_projection.editor_requirements` now checks the conflict per edit and exempts only that edit's own `replacement_source_id`; any other excluded id bound by a repair still raises. The source stays excluded from the bindings, so the three callers also project edit and region `requirement_ids` through the new `editor_projection.bound_requirement_ids(…, excluded)` (flux_prompt_preflight, support_assembly, `_request_binding_problem`), otherwise the `EditRequest` validator ("edits may bind only repair requirements") and the compact renderer (`KeyError`) fail next. The instruction merge (`observation_audit.py` joined five proposals) is unchanged. vn-02 r19 replay (recorded ledger, observations, proposals; synthetic image and SAM double): compile 1281 chars / 318 of 512 tokens, support `ready`, `_request_binding_problem` None, route compile equal to the preflight text; editor, verification and every GPU stage are `not_run`. Configuration impact: None.
- **`n7gen1` (R-259, R-261; decisions 994, 993):** The per-model prompt-budget schema became one generic block. `flux_prompt_contract`/`qwen_prompt_contract` -> `prompt_contract{model_family,max_prompt_tokens,tokenizer{repository,revision,manifest_sha256,files},template_revision,condition_resolution?,condition_size_policy?}`; `flux_prompt_projections` -> `prompt_projections` (ids stay artifact-bound, owned by a registry row); `qwen_image.max_prompt_tokens` removed (the contract owns it); the FLUX 512-token limit stays an editable profile value (993). Refusal codes: `prompt_budget_unsupported`, `prompt_characters_exceeded`, `prompt_tokens_exceeded`, `prompt_compile_failed`, family in the evidence `model_family`; stored old spellings are read through `stored_prompt_budget_code`, stored old capability keys through `upgrade_legacy_prompt_contract_keys`. A new tokenizer family needs a registry row (`register_prompt_family`) and at most one counter adapter (`register_counter_adapter`), no new key, class or code. Retired keys in a profile are refused naming the new key; ignored local profiles are rewritten by `.tmp/n7gen1/migrate_local_profiles.py` (backup, idempotent). Every profile `runtime_config_sha256` and the source-hash lists changed, so recorded edit evidence is stale until the PM's GPU requalification. Live effect unmeasured (CPU tests only).
- **`n7fix6` (R-261, R-259; decision 999; RCA `n7rca6`):** The planner prompt now agrees with its validators; no validator was loosened. (1) A generation job's offer drops what an edit alone may use: `offered_change_kinds(edit_instruction=False)` omits `object_remove`/`object_replace`, `source_selectors` stays a required key (payload v5/v6) but with `maxItems: 0`, and `_PLANNER_GENERATION_TEXT` says the request is not an edit and that "no X / without X / not X but Y" is one negative for X plus Y as its own entity (no word list, no per-language rule: decisions 576/589). v15 gains `_PLANNER_V15_STRUCTURE_TEXT` (the v16 structural rules that hold for both wires), and every count illustration now includes its noun inside the counted excerpt (`REQUIREMENT_PLANNER_ILLUSTRATIONS_V02`; the old bare "three"/"一只" excerpts taught `count_noun_not_in_item`). Revisions: v15 `REQUIREMENT_LEDGER_V52` (retag `V54`), v16 generation `V51` (retag `V53`), v16 edit stays `V50` (its text and schema hashes are byte-equal to before); merged `merged_vlm_v22`/`v23` with new digests, `v20`/`v21` kept in the selector digests. The wire/schema revision labels did not change although the generation schema bytes did (accepted: the schema sha binds the bytes). (3) The edit retag repair covers a second form, `removal_negative`: the removal negative's `change_kind` `object_remove` on an `object_replace` entity (`operation_attachment_conflict`, all four vn-02 jobs) may be retagged to the entity's, with entities, spans, depends_on, `requested_edit` and polarity unchanged and no authority gained; `OperationRetagEvidence.form` (default `entity_attribute`, not serialized, so stored ledgers keep their bytes), `_retag_granted` grants `(object_replace, target)` only for this form, and `repair_supplied_negative_targets` matches that one negative under its first-reply tag. Limits: the captured vn-02 reply also carries a spurious identity row on the `object_add` destination (kept refused, R-259), so the bounded retag alone does not rescue it; the merged hosted repair is not extended (`render_merged_repair` still refuses the form, outcome unchanged); RCA fix 2 (repair gate) is out of scope. (5) `requirement_reconciliation`: the `observation_recommendation_conflict` catch-all now records the stage reason the plan carries (`EDIT_COUNT_VERDICT_REQUIRED`, `audit_plan_open_questions`, `audit_plan_retrieval_requested`) or the specific disagreement (`observation_violation_recommends_no_edit`, `observation_edit_without_violation`); the catch-all stays when nothing is more specific, the outcome (needs review) is unchanged and no model-written text enters a reason code. Tests: `tests/unit/test_n7fix6_planner_agreement.py`. Live effect unmeasured (CPU tests only; no live replay). Configuration impact: None (prompt text and repair scope are not deployment choices).
- **`n7fix7` (R-261, R-259; decision 999; RCA `n7rca7`):** (a) Haiku lmf691 row B05 ended as a bare `KeyError` after a succeeded planner call. Located by static reading plus a generative local replay (no live call): the first reply was refused by the payload model, `raw_negative_scope_baseline` re-binds it without the strict model, and the binder builds `explicit_dependencies` from 3-tuple keys while a typed negative is bound under a 4-tuple key (scope appended), so a `depends_on` naming a typed negative raised `ids[key]` in `_bound_carrier_row` (`requirement_ledger._scope_issues`, formerly line 5175). Confidence medium-high: the class and the call evidence (one `:normal` call, `payload_validation`, no repair call) match; B05's own reply is not on disk, so its exact shape is unconfirmed. Fix: `_scope_issues` returns typed `binding_unbound` issues when a dependency, carrier or tuple `negative_target` is absent from the bound ids, and `negative_scope_baseline` returns no baseline in that case; no validator was loosened. The lmf691 harness now records, for the planner and reader `except` sites, the type, a bounded one-line message and the innermost project `file:line` (`failure_record`; a `KeyError` is described by key shape and a validation error by its count and type codes, never reply text); the `error`/`reader_error` type-name keys are unchanged. (b) After n7fix6's own-excerpt sentence Haiku nested coordinated negatives (S04/S05/S09) and Sonnet did on S04, so R04/R01/R02 failed `negative_target_binding`; `_PLANNER_V15_STRUCTURE_TEXT` gains two structural clauses (a relation negative names both participants; negatives sharing one negation clause all use that whole clause as the excerpt), no word list and no per-language rule (decisions 576/589); the first, longer wording exceeded the 8 GB byte bound by 21 bytes, so the shipped wording is the shorter one. Rejected: loosening `negative_scope_fold` (RCA fix 2, held for the user, decision 999). Revisions: v15 `REQUIREMENT_LEDGER_V53` (retag `V55`); v16 prompts do not carry the structure text and are unchanged; merged `merged_vlm_v24`/`v25` (the pre-change `v22`/`v23` digests join the selector digests). Tests: `test_n7fix7_unbound_scope.py`, `test_n7fix7_prompt_sentence.py`, four capture tests in `test_lmf691_negation.py`; goldens and pins re-derived (`test_planner_required_fit`, `test_operation_retag`, `test_planner_v16_binding`); ceiling anchors moved. Live effect unmeasured (CPU tests only; the B05 and S04/S05/S09 replays are `not_run`, left to the PM). Configuration impact: None (prompt text, a binder guard and harness diagnostics are not deployment choices).
- **`n7fix8` (R-261, R-259; decision 1001):** The relation-negative clause n7fix7 added to `_PLANNER_V15_STRUCTURE_TEXT` ("a negative about where or how something is names both participants") made Haiku's relation rows fail `payload_validation` / `negative_target_binding` at `root` (R01, R02, R03, R05, R07, M12; category `relation` 9/24 in `runs/lmf691-haiku-r1000/20261217T134251Z`, 21/24 in r999 without the clause). Cause (synthetic replies, no live call; `.tmp/n7fix8/probe1.py`): a `predicate` negative whose `depends_on` names the excluded entity is refused by `requirement_ledger._negative_target_error` (`planner_negative_target_participants`, "predicate requires affirmative entity participants") when that entity carries polarity `negative`, which the language-fields rule tells the model to write for an excluded thing; with the entity affirmative the same reply is admitted, so the clause and the polarity rule contradicted each other. Admitted shapes for a relation negative: an integer `negative_target` on the excluded entity, inside the negative's own excerpt, with that entity in `depends_on` (alone or with retained participants); or `predicate` with affirmative entities only in `depends_on` (payload-valid, but the binder blocks it with `binding_negative_scope` when the excluded entity is a row inside the excerpt, so that case belongs to the integer shape). The clause now reads "a negative_target index names an entity inside the negative's own excerpt, a relation negative's excluded entity included; otherwise use predicate and name in depends_on only affirmative entities, never an excluded one"; the coordinated-negatives clause stays (it fixed `scoped negation` 11/23 -> 22/23). No word list, no per-language rule (decisions 576/589); no validator loosened. Rejected: reverting the whole n7fix7 sentence (loses the scoped-negation gain); dropping the clause (the n7fix6 wording alone failed Haiku R04 and Sonnet R01/R02 per the n7fix7 brief). Revisions: v15 `REQUIREMENT_LEDGER_V54` (retag `V56`); merged `merged_vlm_v26`/`v27` (the `v24`/`v25` digests join the selector digests); v16 prompts unchanged. Prompt +17 bytes over V53 (2837 / 4417 bytes), minimum 8 GB slot margin 13 bytes. Tests: `test_n7fix8_relation_negative.py` (old-clause reply refused at the participants check, admitted shapes, refused class sweep, illustrations replay, clause renders only on wire v15), `test_n7fix7_prompt_sentence.py` trimmed to the shared clause; pins and goldens re-derived. Live effect unmeasured (CPU tests only; the lmf691 Haiku and Sonnet re-measure is `not_run`, left to the PM). Configuration impact: None (prompt text is not a deployment choice).
- **`edgefix` (R-261; decisions 973, 1002, 1004; RCA `edgerca`):** FLUX edits kept the old object colour at the edge because the composite ramp (`inner_feather_px: 12`) re-inserts about 92% source at the mask boundary and `mask_dilation_scope: remove_only` gave every non-remove edit 0 px of growth (measured by `edgerca`: attr-02 r15 4059 blue px and vn-02 r23 6022 red px, all within 12 px of the edge; raw candidates had none). One general change: `mask_dilation_scope` also accepts a non-empty, duplicate-free list of planner operation kinds (`MaskDilationOperation` = `EditOperationKind` values, pinned by a test); `all` and `remove_only` are unchanged (`remove_only` = `[remove]`), so committed profiles and their identity digests do not move. `effective_mask_dilation_px` dilates a plan only when every edit's kind is listed and keeps the region/COUNT/envelope/object_fit exclusions; count removal stays at 0 px (`count_removal_dilation_forbidden`, safety-bound, so the brief's "count removal (as now)" means undilated), ADD/placement stay 0 unless `add` is listed. New validation (config and `PreservationStrategy`): a selective scope with `mask_dilation_px > 0` needs `mask_dilation_px >= inner_feather_px` (the ramp must lie inside the grown band); `all` and 0 px are exempt, no committed profile is affected (all use `all`, 0 px). Laptop profile `r3-test-ui-haiku-edit-l3-ea798.local.yaml` (local, backup in `.tmp/edgefix/`) now sets `[remove, replace, attribute]` with 16 px / feather 12; `zz-sonnet998-probe.local.yaml` still sets `remove_only` (not asked). Rejected: feather 0 for all routes (loses seam blending), per-object or per-word rules. Verify-window finding (read-only): attr-02 r15 `visual_verify` ended `window_exhausted` because the Gemini 976 window caps calls per original job (`max_calls_per_job 2`, counted by `(mode, original_sha256)` across reruns, `gemini_vlm_ledger.py:482-497`) and attr-02 already spent r9 and r10; the ledger held 9 of 20 window calls and no r15 row. `BudgetExhausted` is relabelled `window_exhausted` (`gemini_visual_transport.py:55-61`). Raising the cap is a new paid-window decision for the user, not changed. Tests: `test_deterministic_composite.py` (scope validation, kind selection, Hypothesis property, dilated seam leaves no source edge inside the old object and the outside is bit-exact), `test_config.py` (list override, refusals, band rule), `test_composite_transforms.py` (end-to-end REPLACE dilated by 16 px with feather 12, `outside_mismatch_pixels 0`; unlisted kinds stay 0). Live effect unmeasured (CPU tests only; the rerun is `not_run`, left to the PM). Configuration impact: `mask_dilation_scope` (profile value, list form added); audit rows in the task report.
- **`k23fix` (R-261, R-259; decision 1003):** lmf691 Haiku r1001 (`runs/lmf691-haiku-r1001/20261217T150735Z`, prompt V54) ended 72/74 complete; K02 ("A girl in a red kimono, not wearing a straw hat.") failed `payload_validation` / `binding_target_kind` and K03 (same sentence in Chinese) `negative_target_binding`, both at `root`, both `planner_repair_skipped_undeclared_negative`, no repair call. The reply texts are not on disk (the lmf691 harness does not enable `schema_failure_capture`; only the sha and codes are stored), so the shape is unconfirmed. **Classification: accepted model limit, no prompt or repair change.** Evidence: (1) the skip is the designed fail-closed gate: `negative_scope_baseline` returns `None` when a binding failure sits on a negative or one of its participants (`requirement_ledger.py` `raw_negative_scope_baseline`, `_is_tolerated_negative_baseline_failure` tolerates only a missing `negative_target` and a participantless predicate), so a repair would have to invent the negative's scope; the one remedy is the configured `max_fresh_attempts_after_unusable_reply` (0 in every committed profile, a user value). (2) A synthetic sweep of every K02-shaped negative (8 targets x 16 `depends_on` subsets x 2 polarities of the excluded entity = 256 replies, `.tmp/k23fix/probe_shapes.py`): 34 payload-valid (12 recoverable scope, 22 refused by the ledger's scope fold), 222 payload-refused of which 14 repairable (target left out with a participant) and 208 skipped by design; the two shapes V54 teaches (integer target on the excluded entity inside the excerpt, listed in `depends_on`; `predicate` over affirmative entities) are the admitted ones, so the prompt does not teach a refused shape. (3) Variance, not a new class: the same codes hit other rows in other runs (Haiku r1000 M12, Sonnet r1000 K02 `negative_target_binding`, Haiku r1001 A01 `binding_target_kind` repaired), different rows each time; non-complete rows per Haiku run 5 (r999), 6 (r1000), 2 (r1001). No validator loosened, no word list. F1 (n7rev7, P3): `_scope_issues` no longer returns early on unbound rows; it keeps the `binding_unbound` issues and still folds every row that resolves, so `binding_negative_scope` is reported beside them and the baseline stays unsafe (no futile repair call); guarded against dangling carrier targets. F2 (n7rev7, P3): `failure_record` keeps a message only for the project's own exception classes (module `image_correction.`, fixed redacted messages), the existing KeyError shape and ValidationError codes, and withholds every other exception's message (`FAILURE_MESSAGE_WITHHELD`), since a builtin or SDK message can quote the reply. Tests: `test_k23fix.py` (sweep classification, taught shapes admitted, F1 mutant-checked, F2), `test_lmf691_negation.py` two tests adjusted. Configuration impact: None (diagnostic wording and an internal issue list; no profile, deployment value or prompt text changed).
- **`edf1008` (R-261; decision 1008; RCA `rca1008e`):** general pipeline fixes, no word list, no per-case rule, no paid budget moved. (1a) The Claude request already sends `output_config.format` json_schema for every role (SDK `anthropic` 1.12.1, `OutputConfigParam`); the gap was `simplify_claude_v16_planner_schema` dropping every `enum`/`const`, so `contract_version` and `stage` were free strings. Only the two root pipeline-owned `const`s are kept; row enums stay dropped (a "schema too complex" 400 cannot be measured offline). (1b) The merged repair prompt now carries the validator issue codes the planner path already carried. The `{0,1}` repair cap stays `protocol-bound` (call-id suffix, even/odd named-edit slot layout, attempt validators), not lifted. (1c) A planner failure trigger now ends `planner_untrusted`; `editor_mask_required` stays for real mask absence and audit triggers. (3a) Both correction routes ask the verifier for a slot before any editor work (`verification_slot_refusal`, read-only, so a concurrent job can still take the last slot; the call's own reservation stays the authority). A refused slot raises a `CandidateRouteRefusalError` subclass (`VerifierSlotRefusalError`, code `verifier_slot_unavailable` in `ROUTE_ELIGIBILITY_REFUSALS`), so the coordinator settles the job under that name (G34 / needs-review: nothing was sent), never as `candidate_outcome_ambiguous`; the slot's own cause stays in the error message (edf1008b). (3b) New required `verification.transport_error_retries` (committed 1): one bounded retry on an unclassified transport error, same call id so the ledger refuses a double spend. Residual: the sub-causes of `named_edit_call_refused` are not separated. Configuration impact: one new validated profile key (override and refusal tests in `test_edf1008_pipeline_defects.py`).
- **`fix1007b` (R-261; decisions 589, 576, 315, 457; audit `aud1006b`):** Must-fix hardcode findings, each fixed as a class. F1: the 16 structural kind keys of `prompt_segments.DECLARED_KIND_KEYS` are now the required profile value `correction.declared_kind_keys` (case-folded key -> requirement kind; missing, empty, uncased or unknown-kind refused). `load_runtime_settings` binds it process-wide (`bind_declared_kind_keys`, same pattern as the other profile-bound registries); `segment_prompt` and `classify_legacy_prompt_format` refuse when nothing is bound, so there is no built-in table. The planner already strips `declared_kind` on every planner path (`requirement_ledger.planner_segments`, `replace(item, declared_kind=None)`), so the key map only affects tag spans, `declared_kind` display and legacy format classification; behaviour of the 12 committed full profiles is unchanged. The table is left out of `runtime_settings_identity_payload` so no identity digest or pin moves (residual: a changed map does not change that digest; the profile file hash still does). Tests bind the committed table through an autouse fixture in `tests/conftest.py`; `scripts/wp13_planner_score.py` gained a required `--profile`. F3: `_load_route_capabilities` reads `selected.protocol` (required profile field) instead of `getattr(..., 'project_editor_v1')`. F4: kept `guidance_scale` bound 1.0 as artifact-bound (FLUX.2 Klein is step-wise distilled; diffusers 0.41 ignores guidance > 1 and the backend refuses it); evidence is at the site. F6: `host_contact_base_fraction` is a required keyword in `assemble_correction_pipeline_input`, `_assemble_support`, `_resolve_regions` and `ReviewedCorrectionComposer`; `wire_revision` lost its `"v15"` default on seven private planner helpers whose src callers all pass it (public planner entry points that the merged-VLM path calls without it are an accepted follow-up). F8: the licence marks that word a refusal are the required profile value `refused_license_marks` of the curator import profile (they never gate; the allowlist and R-230 family check do). F2 (`PLANNER_CHAIN_COMBINATIONS`) not started: a per-member capability encoding of the same 8 orderings is the same table re-expressed (executor-bound), so it needs a PM decision first. Configuration impact: two new required profile keys (`correction.declared_kind_keys`, `knowledge_curator_import.refused_license_marks`), two required arguments; committed profiles carry today's values.
- **`diagresp1218` (R-261; decisions 990, 1008):** a Haiku planner reply (`prompt_only`, no grammar) that left out a required wire key was refused with a final label and got no repair (lr779 job `edit-obj-02-r10`: `stage` absent, labelled `binding_version`). Cause: the model defaults (`stage`, `contract_version`, `non_visual`, `coverage_complete`, `source_selectors`, row `atomic`, `change_kind`, `left_context`, `right_context`) hid the absence, so it surfaced as a version mismatch. Fix: `RequirementPlannerPayload._absent_wire_fields` raises one field-level `missing` error per absent key at its own location, and `decode_planner_reply` does the same for an absent `contract_version` (both active wire revisions need payload v5 or later; the requested version stands in while the rest is validated, so any final fault keeps its label); `claude_schema.validate_claude_planner_branches` reports a branch-shape fault as a `ValidationError` with field labels. A wrong `contract_version` VALUE stays a final `binding_version`; an absent row `role` keeps its repairable `binding_kind` role-conflict path. A missing key beside a row fault stays hidden until the row fault is repaired (the root validator is skipped while a row fails). Tests: `test_diagresp1218_planner_reply_repair.py` (recorded reply replayed through the real `ClaudeStageClient`; Hypothesis over absent root and row keys incl. `contract_version`). Live effect unmeasured (needs paid calls). Configuration impact: None (labelling only; no value, default or limit added).

## Decision 1011 T4 historical checkpoint (task b1011t47, 2026-12-19; R-261, R-267)

Superseded by the current decision 1011 implementation at the top of this file.

PARTIAL. Removed: `claude.escalation.triggers` and the roles `prompt_enhancement`, `verification`, `concept_card`, `merged_vlm`, `audit` (a profile carrying one is refused with `vlm_backend_fallback_refused` by the `claude_settings` model layer; `generation_pipeline.enhancement.claude_ledger_recheck` is refused the same way); the per-request and failure-rate-window routing (`ClaudeEscalationWindow`, `route_escalation_job`, `record_local_outcome`); `ClaudeEnhancementClient`, `ClaudeVisualEscalation`, the generation verification fallback (`_escalate`, `GenerationEscalation`; `generation_verification_escalation.py` is a tombstone) and the enhancer recheck. Deviation from the plan, on purpose: `claude.escalation.roles.count` and `merged_vlm_primary` stay as grants of primary routes (no profile field replaces them), and the ledger vocabularies `CLAUDE_ESCALATION_CALL_ROLES`, `CLAUDE_ESCALATION_TRIGGERS` and `ClaudeCallRole` keep the retired names because an existing ledger file must still read; no role admits a fallback label. `verification_merge.py` is now unimported (kept with its tests until the PM removes both). Open (T4 tests, T5, T6): see `.tmp/b1011t47/RESULT.md`. Configuration impact: removed keys only; every committed profile carries one value of each remaining key.
