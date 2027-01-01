# N026 Language-neutral planner, observation-first audit/verification and SDXL prompt projection

Status: implemented and live-probed on 2026-09-24 (Windows, RTX 5070 Laptop 8 GB, Qwen3.5-2B UD-Q2_K_XL through llama.cpp b10883, SAM 3 through Transformers 5.17.0, SDXL-inpaint 0.1 through Diffusers 0.40.0). Supersedes the planner coverage and wire-shape decisions in [N022](N022-wire05-atomic-tag-coverage.md) and [N025](N025-qwen-planner-wire-schema-projection.md). Owner: Claude (agent review under user delegation; this is not human review).

2026-09-28 addendum: The V01 verification description below is historical. Local calls use `OBSERVATION_VERIFY_V02`, with requirement kinds bound to the reviewed plan; global calls add exhaustive structural comparison under `OBSERVATION_VERIFY_V03` ([contract](R3-semantic-default.md#structural-auto-pass-g-03-r-058r-027-decision-153b)). Decision-76/78 Attempt 2 sets the required uncovered-run profile value to 1; any uncovered content unit now routes automatic action to review. Punctuation and structured wrapper syntax remain excluded by segmentation. The persisted requirement ledger is v2, with explicit safe upgrade of v1 to `needs_review`; see [the Attempt 2 task](../../tasks/archive/closed-20261231/R2_D76_AUDIT_FIXES_TASK.md). No new live model result is claimed by this addendum.

## Question and purpose

Wire v15 carries source-only selectors alongside final obligations. Standalone
v16 adds contextual binding and typed roles before the shared graph checks.
Use the [planner contract](../../contracts/REQUIREMENT_PLANNER.md) to trace
selector admission and source-mask binding. The live results below used earlier
contracts. See the [v16 acceptance note](R3-planner-v16-binding.md) for offline
verification and the remaining live measurements.

The R1 C06 correction case (`lakeside_house, mountains, lake, twilight_lighting`) never produced an edit plan, and the previous agent kept changing planner schemas without a confirmed root cause. The user asked for a verified root cause, a fix that works for any prompt language and format (tags, JSON, XML, prose), a live end-to-end run through the durable service, and honest reporting of what still fails.

## Sources and evidence

All evidence below is from source inspection and live runs in this repository. Diagnostic scripts and raw captures live only in ignored `.tmp/claude-diag/` and `.tmp/claude-e2e/`; job evidence lives in ignored `runs/corrections/` and `runs/claude-e2e/`.

- Code inspected: `requirement_ledger.py`, `requirement_planner.py`, `planner_wire_schema.py`, `audit_service.py`, `correction_gate.py`, `correction_pipeline.py`, `support_assembly.py`, `sam3_adapter.py`, `visual_verifier.py`, `visual_composition.py`, `local_editor.py`, `edit_compiler.py`, `editor_smoke.py`, `editor_concurrency_smoke.py`.
- Grammar behavior: the pinned research copy of llama.cpp b10883 `json_schema_to_grammar.py` (SHA-256 `574c9571…b545`) emits object properties in schema insertion order, splices a string `pattern` into the JSON string body, and expands `{m,n}` repetitions. Verified by compiling the new schemas with it (unit test `test_pinned_python_converter_compiles_segment_enum_and_character_class_when_available`).
- CLIP limit: the SDXL editor worker log reported `Token indices sequence length is longer than the specified maximum sequence length for this model (771 > 77)` and printed the truncated tail, which contained the only edit instruction.

## Findings

### Planner (root causes confirmed live)

1. `semantic_decomposition_is_complete` was an English keyword/suffix heuristic. It rejected every non-ASCII prompt, misparsed "a woman in a red dress", and rejected even the fully typed tag `global:twilight_lighting` because of the `-ing` suffix. That is why C06 never passed coverage.
2. The model was asked for character offsets (`source_start`/`source_end`), which a 2B model cannot count; this is the recorded V07 `source_offset_pair` failure.
3. With the grammar emitting `kind` before `excerpt`, greedy decoding committed to a label before writing the phrase and then repeated it: every tag and JSON leaf became `global` (for example `lakeside_house`, `white ceramic mug`). Reordering to `segment → excerpt → kind` fixed this on every tag/JSON probe (C06 became entity/entity/entity/global).
4. Sending SOURCE to the planner biased extraction toward the image ("rainy street scene") instead of the prompt.

### Audit

5. The V06 audit asked the 2B model to regenerate a 19 KB `AuditPlan` including IDs, source spans and region geometry; it mis-paired status and observation (for C06 it marked twilight satisfied while its own evidence said daylight).
6. Offering every answer to every kind let the model pick `no - not happening` for a visible table and `yes - implied by the scene` for a blue daylight sky required to be a "snowy winter day". Restricting inferred-relation answers to relation/event kinds fixed both.
7. An ASCII-only evidence pattern made the model invent objects for Vietnamese requirements ("cassette"). A Unicode pattern that excludes only `"`, `\` and control characters kept English evidence without that failure. Any pattern admitting `"` let the model close the JSON string inside `evidence` and swallow the remaining keys (observed as truncated replies).

### Service path (first live post-review run)

8. Audit raw-response artifact IDs were content-addressed (`vlm-{digest}`) in a registry shared by all jobs; greedy decoding reproduced identical replies for a second job and registration failed with `raw-response-persistence-failed`, which surfaced only as an intermittent `audit_execution_failed`.
9. Support assembly compared `candidate.box` with the mask's tight bounds, but SAM 3 reports the post-processed detector box (`976,292,1208,716` versus mask bounds `975,292,1200,718`), so every real SAM candidate was `sam_candidate_invalid`. The client validator already treats the box as a detector box; the mask bytes are bound by digest and area.
10. The V06 visual verifier asked the 2B model for a complete `VerificationPayload`; it copied requirement names as evidence, skipped all preservation goals and recommended `accept` for an unchanged daylight sky. Strict validation failed closed, but the verifier could never pass or reject a real candidate.
11. The SDXL adapter sent the full compiled V06 instruction (771 CLIP tokens) as the prompt; CLIP truncated it to the generic header, so SDXL never saw the requested change in any earlier run.
12. Swallowed editor, verifier and audit exceptions left no failure identity, which hid findings 8 and 10.
13. The first SAM request of a session exceeded the configured 120 s deadline while reading about 3.4 GB of weights from a cold disk cache; a warm call took 29 s. This is an environment/timeout observation, not a code defect.

## Decision impact and tradeoffs

- Application-owned, language-neutral segmentation (`prompt_segments.py`): tags, JSON string leaves, XML text/attributes and prose sentences (including CJK punctuation) with exact raw offsets. The model never counts characters.
- Planner wire `requirement-planner-wire-v3`, prompt `REQUIREMENT_LEDGER_V09`: items are `{segment, excerpt, kind}`; `segment` is a per-request enum; `excerpt` is limited to a character class built from the segment's own characters (both cases plus space, minus `"` and `\`), so the model cannot translate or invent text. Offsets are recovered by exact, case-insensitive or separator-tolerant matching.
- Coverage policy: a segment is blocking only when it has no atomic requirement (at most `max_atomic_excerpt_units` script-neutral units; wide CJK characters count two per unit). Unmatched excerpts and uncovered words are counted as advisory evidence. Dependencies are derived structurally from spans. One repair attempt receives the previous reply plus precise problems.
- Observation-first audit `OBSERVATION_AUDIT_V01` (default `audit_protocol: observation_first_v1`): call 1 (revision `OBSERVATION_AUDIT_OBSERVE_V02` since R3-QUALITY-FIXES; its system text tells the model to answer "not applicable to an image" for a requirement that names nothing a picture can show, so a planner fragment such as a bare "image of" row goes to review instead of an edit; live behaviour of the 2B is a pending GPU check) answers per requirement (`requirement` const echo, `evidence`, enumerated plain answer mapped to a legal status/observation pair); call 2 runs only for violated items and proposes scope/target/operation/instruction. The application assembles a normal `AuditPlan`, so existing validators, reconciliation and review gates are unchanged.
- Observation-first verification `OBSERVATION_VERIFY_V01` (committed profiles set `verification.protocol: observation_first_v1`; formerly `vision.verification_protocol`): one call answers per applicable requirement about CANDIDATE, per preservation goal ("keep as in SOURCE"), and one `other` damage item. The application assembles the unchanged `VerificationPayload` and derives the recommendation (any mandatory violation or failed mandatory preservation → reject; all satisfied/passed and no damage → accept; otherwise review). Reviewed Luna replays stay bound to V06 by contract.
- SDXL native prompt projection: repaired requirement texts followed by reviewed change instructions; preserved content is omitted because naming it ("white ceramic mug") pulls the masked region back to the old appearance. Both SDXL tokenizers are checked and an over-length prompt fails with `prompt_too_long` instead of silent truncation. The compiled V06 instruction remains the bound provenance/replay record. Because the adapter changed, the SDXL capability and service-concurrency evidence were regenerated live (5 GPU cases; two-request overlap observed; services stopped).
- Artifact IDs now hash the owning request ID with the content digest; SAM detector boxes are no longer compared to mask bounds; editor/verifier/audit failures append redacted `*_error:<code-or-class>` reason codes (never messages).
- `correction_review_operator.py` still records `prompt_revision="V06"`: that field is the editor prompt revision (`EDITOR_PROMPT_REVISION`), not the audit protocol. The audit protocol is recorded in the plan's `coverage_notes`.

Rejected alternatives:

- A "leftover per-word labeling" repair that asked the model to label every uncovered word. The 2B model labeled function words ("A", "in", "a") as attributes (probe `p3-*`), so it was removed.
- Reframing the edit call's observation as `wrong_now`. It flipped xml-umbrella to "red to black" and did not fix json-lake (probe `g9-*`), so the `observed` field was kept.
- ASCII-only evidence (see finding 7).
- Changing the SAM producer to emit mask bounds: that would silently change recorded SAM parity evidence; fixing the consumer matches the existing client contract.
- Implementing `deterministic_composite` here: it is a separately queued, user-selected pixel-exact task ([PIXEL_EXACT_TASK](../../tasks/archive/closed-20261231/PIXEL_EXACT_TASK.md)); it was not started.

### Live results (greedy local profile `r1_claude_greedy_eval`; seven prompts are agent-constructed diagnostics except C06)

Planner (`p6-*`): complete on C06, vi-mug (after one repair), en-umbrella, xml-umbrella, json-lake and tags-mug; zh-mug (`一个蓝色的陶瓷杯子放在木桌上。`) stays blocked as one catch-all excerpt after repair, a 2B-model limit that fails closed.

Planner plus audit (`g8-*`, final configuration):

| Case | Plan | Agent plan review |
|---|---|---|
| C06 tags | global: "Change the lighting to warm twilight with a dusky sky", preserve house/mountains/lake | correct |
| en-umbrella prose | recolor umbrella black → red | correct |
| xml-umbrella | recolor umbrella black → red | correct |
| tags-mug | recolor handle white → red | correct |
| json-lake | violation detected, but instruction describes the current sky | would reject |
| vi-mug | mug recolor correct, plus spurious table edits | would reject |

Durable HTTP service E2E (correction-serve + sam3-serve + editor-serve; plan review registered with `correction-review-register --confirm-reviewed-plan`; reviewer `claude-opus-5-5-agent-review-under-user-delegation`):

- C06 `claude-c06-20260924135402`: plan correct; SDXL now produces twilight but, with a whole-image mask at strength 0.99, regenerates a different scene (no lake or mountains). Observation verifier rejected it (requirements and all preservation goals failed); agent candidate review rejected it; job ended `needs_review/candidate_routes_exhausted`.
- tags-mug `claude-tags-mug-20260924134813`: plan correct; SAM 3 detected the handle (34,186 px); SDXL kept the handle white and its VAE round trip changed 99.4% of pixels outside the mask; technical verification rejected it (`outside_support_changes`).
- Offline SDXL probes with the same SAM mask: prompts "red handle…", "a glossy bright red ceramic mug handle", a dilated mask, a handle box and even a full-mug box with "a red ceramic mug" all kept the object white (the last added only a red rim). Prompt delivery is fixed; the remaining failure is SDXL-inpaint 0.1 capability.

Gemini was not called (`allow_cloud=false`; no planner fallback occurred).

## Validation still required

- A capable editor route for global relighting and faithful local recoloring (Gemini with explicit cloud permission, or a future Qwen-Image-Edit/FLUX adapter), and the queued `deterministic_composite`/`native_only` pixel-exact work for outside-mask preservation.
- Linux CI for this tree; H200/multi-GPU live runs remain `not_run`.
- Broader multilingual planner/audit evaluation beyond these seven constructed prompts; Chinese extraction and Vietnamese audit quality with Qwen3.5-2B remain weak.
- A longer SAM deadline or warm-up policy for cold-cache first requests on the 8 GB profile (user decision; not changed here).

## Index update

Row N026 added to [README.md](README.md); N022 and N025 rows point here as superseded for planner coverage/wire design.
