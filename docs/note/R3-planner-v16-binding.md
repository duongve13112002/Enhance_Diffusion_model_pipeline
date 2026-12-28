# Standalone planner v6/v16 acceptance (R-261, R-267)

The laptop round had 0 of 10 FLUX edit deliverables (`runs/lr779/edit-arms/`).
The R4 `gen-cnt-01` planner reply also failed binding (`runs/lr779/arms-r4/`).
Its focal `on` matched twice. Other replies assigned edit coverage to the
wrong graph role. The [wire contract](../../contracts/REQUIREMENT_PLANNER.md#payload-v6-wire-v16)
defines how context selects a raw span and typed roles lower to the existing
checks. Use the [profile keys and overlay](../../configs/README.md#requirement-planner-wire-and-count-verdict)
to select the standalone revision and reader route.

## Offline evidence

Commit `e7311f16` parameterized the payload version in the shared planner template. The merged v18/v19 requests still project planner wire v15, whose payload version is 5. Interpolating that version before hashing reproduces both original pins. [Merged prompt contract](../../prompts/vlm/merged-vlm.md) · [Fingerprint tests](../../tests/unit/test_audit_a1_round3.py)

The generation planner forwards the selected wire revision into its local
split-request metadata and candidate extraction. WP8 grounding accepts the
v16 count-verdict refusal code; the archived V09 qualification keeps its
original revision.

- Evidence-derived fixtures for `gen-cnt-01`, `obj-02-r3`, `cnt-02`, `vn-02`,
  `neg-01` and `neg-03` produced 6 trusted graphs. All 6 unsafe twins refused.
  The observed false-refusal count was 0 of 6 on the scripted positives.
  [Replay tests](../../tests/unit/test_planner_v16_binding.py)
- The generation replay binds `on` at raw offsets `[43,45)` and checks the
  total of four. A matching count reading admits placement. Abstention and
  disagreement hold. The fixture makes one retrieval reader invocation with
  or without the count cohort. Separate edit fixtures cover coalescing and the
  count-only fallback. [Generation replay](../../tests/unit/test_v16_generation_count_replay.py) ·
  [Edit reader tests](../../tests/unit/test_v16_count_reader.py)
- SQLite restart restores an intact receipt. A separately sealed receipt with a
  foreign job ID fails inside plan restoration. The resume and correction gates
  each check the job binding. [Resume checks](../../tests/unit/test_v16_generation_count_replay.py)

## Limits

- The laptop overlays use Claude Haiku 5.5 for both roles (`same_model`).
  The count verdict comes from a separate reading that omits the planner
  value. Independent-model agreement, live same-model agreement, false
  refusals, and reader-quota headroom remain unmeasured. Measure on paired,
  pre-registered generation and edit cases with adjudicated counts and
  per-job call receipts. [Laptop generation](../../configs/overlays/c11-haiku-laptop-gen.example.yaml) ·
  [Laptop edit](../../configs/overlays/c11-haiku-laptop-edit.example.yaml)
- The selector boundary guard can refuse an interior match in unspaced text
  (DC7). Locators check exact NFC and valid raw seams, including combining
  sequences. Whole extended grapheme segmentation remains out of scope.
  The impact outside the offline Unicode fixtures is unmeasured.
  [Locator and boundary cases](../../tests/unit/test_planner_v16_binding.py)
- v15 retains the pre-existing F1b behavior. Some model-declared quantitative
  edits can gain authority without a prompt-count reader verdict. The v6
  count requirement applies only to v6 ledgers.
- Merged v16 and non-Claude count-reader transport are unsupported. The
  owned-store receipt seal detects inconsistency across the job record and
  plan artifact. An actor able to rewrite both is outside that integrity
  boundary. Raw reader replies are not persisted.

## Claude structured output

The R5 Haiku planner returned HTTP 400. Offline reconstruction matched its
request digest. The v15 and v16 projections both had 24 optional parameters
and two union-valued positions. The v16 additions were required context and
role fields. Compiled grammar complexity is the leading diagnosis. The
historical transport discarded the error body, so the exact cause is unknown.
[Anthropic limits](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)

The R7 HTTP 400 persisted after the first compaction. Offline reconstruction
matched the complete request, prompt, and schema digests. Its schema had 18
optional properties, one union-valued position, and no strict tools. The
public limits and SDK 1.12.1 source did not identify a field that would cause
that request to fail. The provider's compiler result remains unknown.

Claude sends one closed requirement-row schema for v16 normal and repair in
`claude.response_format_mode: json_schema`. The optional image ordinal uses an
integer in the grammar to avoid its 64-way enum. The prompt and local payload
retain the ordinal bound. Both decomposition callers pass the selected payload
version to the stage client. The local decoder enforces v6 and the client
enforces kind-specific required and allowed fields. Count-only and coalesced
reader schemas fit the published
counters. The shared structured-output preflight refuses wire schemas above
the published optional or union-parameter ceilings before reserving a call.
Count verification can exceed the union limit when a request carries several
count rows.

The R8 receipt again contained the 400 type and request ID only. The transport
used fixed diagnostic templates. For `invalid_request_error`
on HTTP 400, the common stage transport now retains up to 600 characters of
provider diagnostic text in the call receipt. It removes credential patterns,
the loaded key, exact full prompt echoes, and control characters before
persistence. The SDK receives a static error body. The r8 provider cause
and live compiler acceptance remain unverified.
[Offline limits checks](../../tests/unit/test_claude_v16_limits.py) ·
[HTTP evidence checks](../../tests/unit/test_claude_client.py)

Live compiler acceptance after this change is unmeasured.

### Haiku edit compiler refusal

X01 reached the planner on Dec 27 and received HTTP 400 “Schema is too complex”
on Dec 28. The generation-only inventories are gated out of edit rendering.
The placement change `21ac7de9` added `relation_anchor_role` and switched
Claude v15 edits to a single combined row. The pre-placement reconstruction
had 10 and 12 optional properties per branch. The combined row had 17,
although the total fell from 24 to 19 and canonical bytes from 4,220 to 2,854.
[Anthropic's Haiku 5.5 limits](https://platform.claude.com/docs/en/build-with-claude/structured-outputs/earlier-models#complexity-limits)
give request-wide maxima of 24 optional and 16 union parameters. The internal
compiled-size limit is unpublished. The optional width increase is the
offline diagnosis.

Claude structured planner requests now project independent and dependent
rows separately where compaction is used. Anchor-role requests give the
dependent row a required nullable `covered_by`. The strict local parser
already treats null as absent and still checks real command coverage and
anchor roles. Both projected rows fit the 12-optional profile budget.
Use [the profile key](../../configs/README.md) for migration.
[Offline wire checks](../../tests/unit/test_claude_schema_width.py).
Paid compiler acceptance is `not_run`.

## r10 prompt-only reply refusal

The r10 receipt records `succeeded`, `end_turn` and 4,113 output tokens. The
PM's diagnostic with the rendered prompt failed before its validator ran.
The rejected text was unavailable, so its exact syntax is unresolved. The
rendered prompt asked for payload version 5 while the supplied schema
required `"6"`. Prompt-only also lacked an explicit bare-object instruction and
the same kind-specific check used for structured output.

The v16 prompt now derives the version instruction from the wire revision.
Claude prompt-only requests explicitly require a bare object. Parser failures
keep a fixed evidence label and can use the opt-in `FailedReply` capture.
The verification uses offline transport doubles. Live prompt-only acceptance
remains unmeasured. [Prompt contract](../../contracts/REQUIREMENT_PLANNER.md#payload-v6-wire-v16)

## rolefix: per-cell role enum (wire v16.1)

Captures 2a548f47, dc705d36, 2304453a and c9a86ed8 (negation prompts) give an excluded entity
the role `negative`, which the validator refuses (an `object_remove` entity is `final`); cnt-02
captures c70b651a and 6aa9001f slip the same way (`counted_removal` on a depicted count,
`retained` on an `object_add` entity). The planner runs `prompt_only` (profile
`response_format_mode`), so the schema is text, not grammar: `claude_client.py` embeds the
unprojected `request.schema` as `REPLY_SCHEMA:` and the user payload repeats it as
`output_schema`. v16.1 puts the roles each row can carry into that text: 11 cells (3 independent,
8 dependent), derived by `contextual_role_branches` from `role_rule`, the validator's own rule.
The v16 schema grows from 5.6 KB to 22.7 KB (language fields on), sent twice in `prompt_only`.
Model effect: `unmeasured` (planner-only reruns on gen-neg-01, gen-neg-03, cnt-02; needs a PM go).

## r11 Claude reply contract across roles

The r11 count job's planner completed. The FLUX.2 rewrite fell back with
`claude_response_failure` and named Claude verification returned zero usable
replies from one call. Both receipts show `end_turn`, verified model identity
and response digests. They cannot identify the rejected text or its exact
failure. [r11 job](../../runs/lr779/arms-r4/lr779-gen-cnt-01-r11/gen-cnt-01/job.json)

Claude stage requests in `prompt_only` mode instruct the model to return one
bare JSON object. A separate `REPLY_SCHEMA` data block carries the full local
schema. Both enter the prompt hash, request hash and UTF-8 preflight budget.
Strict object parsing precedes the stage's validator. Call receipts record the
fixed `json_structure` category for malformed replies. The existing opt-in
capture stores eligible bodies within the response byte limit and checks for
raw and JSON-escaped credentials. [Configuration](../../configs/README.md)

CPU doubles cover every stage role. The generation test exercises the real
count validator and the FLUX.2 test exercises the named rewrite and same-intent
check. Live reply acceptance and image quality remain unmeasured.
[Wire tests](../../tests/unit/test_claude_prompt_only_roles.py)

## r13 entity target refusal and repair

The captured r13 planner reply indexed the count row from the `empty` attribute and the parking-lot relation. The prompt requires entity targets. Redirecting those two dependencies and the relation anchor to the parking-lot entity reproduces the recorded repair hash. Both selector arrays are empty.

The partial v6 lineage comparison protects source-bound edges that pass the dependency, relation anchor and command coverage checks. Valid participants compare by source identity when a reply has malformed peers. The replay reaches a trusted generation ledger offline. Live retrieval, correction, and image quality remain unmeasured. [Regression tests](../../tests/unit/test_planner_v16_repair_targets.py)

## Structured-output admission checks

The Claude adapter regression checks the full v6 schema in the user message,
the version 6 instruction in the system prompt, and the compact schema sent to
structured output. A v5 reply still yields `binding_version` and a review
decision in the CPU double. [Admission tests](../../tests/unit/test_planner_v16_admission.py)

## planfail: four Haiku edit replies refused (laptop FLUX edit round)

Offline replay of the four captures through the live decoder (fixture
[planfail_haiku_edit_replies.json](../../tests/fixtures/planfail_haiku_edit_replies.json), tests
[test_planfail_haiku_edit_replies.py](../../tests/unit/test_planfail_haiku_edit_replies.py)). The planner
runs `prompt_only` on the laptop profile (json_schema returned HTTP 400 "Schema is too complex"), so
no grammar stops a reply from breaking the contract.

| Job | Rejecting check | Class |
|---|---|---|
| neg-03-r4, neg-01-r2 | `planner_negative_target_participants`: a `predicate` negative with `depends_on: []` ("keep the rest unchanged", "đừng thêm", "hay đổi gì khác") | The prompt says preservation is an unflagged negative, but no legal typing exists without a named entity. |
| vn-03-r2 | `extra_forbidden` x4 (`non_visual[].left_context_note`, `right_context_note`) and absent `stage` | Free-form wire breach, only reachable without a grammar. |
| cnt-02-r2 | `binding_selector_scope` (selector "birds" equals the target span, plus a relation row "from the wire") | The selector must be the qualifier, with the wire as retained anchor. |

Fix: edit prompt `REQUIREMENT_LEDGER_V43` restates the three rules (no validator change, no word
list). The conforming encoding of each reply validates and binds in the tests. Repair skip is decided
behaviour: decision 795 repairs only an omitted `negative_target` and the contract refuses a
conflicting selector baseline; moving either is a user decision. `field_extra` was final until
decision 988 (2026-12-16, "Ok nha cho dừa 1 lần nha ..."): a first reply refused for an extra or
malformed key (recorded: Haiku wrote the selector key `", right_context"` in lr779-edit-neg-03-r15,
capture `381d8c23`) now gets the one configured repair on the Claude and local routes. The refused
reply binds nothing, so the repair has no baseline (PM decision pending user review: no selector or
flag is read back, the repaired reply is validated as a fresh reply); the repair prompt names the
object by position, not the key. Every other final label is unchanged. Live effect unmeasured.
Decision 990 (2026-12-16, "Ok theo đề xuất ... tránh xa đà vào edge case dẫn đến fix kiểu hardcode
và rule base nha"): the same whole-refusal path now serves every first reply refused with only
repairable labels (`planner_refusal_repairable`), not `field_extra` alone; no code list was added.
Trigger: lr779-edit-cnt-02-r10 (capture `25350c29`, Haiku) refused `requested_edit_not_negative`
(flag on a count row; `stage` also absent, hidden because the root validator is skipped while an
item fails) and skipped its repair at the selector baseline gate. A final label (e.g. a wrong
`contract_version` value, `binding_version`) still stops. Since diagresp1218 an absent required wire
key (`stage`, `contract_version`, `non_visual`, `coverage_complete`, `source_selectors`, row
`atomic`/`change_kind`/`left_context`/`right_context`) is a repairable `field_missing`, not a final
`binding_version`; beside a row fault it stays hidden until that fault is repaired. Tests: `test_planner_whole_refusal_repair.py`
(replay, per-family sweep on both routes, Hypothesis invariant); `test_planner_v16_binding.py` and
`test_planner_v16_selector_repair_regressions.py` expectations of "no repair" for payload-refused
selector/carrier replies now expect the one repair. Live effect unmeasured (needs paid calls).
Hash scope: `requirement_planner.py` is in the four qualification lists
(`flux2_private_http.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`,
`gemini_reference_smoke.py`); no list was edited, but the recorded source hash of those
qualifications changes.

## n7fx3: a non_visual row inside a bound selector is dropped, not refused

Cause (RCA `n7rca3`): a reply that declared a `non_visual` row fully inside its own source-selector
span (cnt-02-r12 repair `db9a94e6` "from" in "from the wire"; vn-02 `2565fc10`, `3de27c27` "trên"
in "trên bàn") was refused whole with `binding_selector_scope` "Source selector overlaps
non_visual.". The repair-time drop never ran because the first reply bound nothing. Fix
(`requirement_ledger.py` `_drop_selector_covered_non_visual`, `_span_within`): in
`_resolve_planner_reply`, after the selectors bind, a `non_visual` span with
`selector.start <= span.start < span.end <= selector.end` is dropped; `_bind_source_selectors` now
refuses only a straddling row. The rule is span geometry: no word list, no per-language or
per-case rule. The offsets go to `PlannerReplyTrace.dropped_non_visual_spans` and the redacted
`PlannerAttemptDetail.dropped_non_visual` (offsets only, sorted, unique, omitted when empty, so old
evidence bytes are unchanged). A partly overlapping row keeps its refusal, and nothing is dropped
while a selector is refused (another refusal may still record the dropped spans as evidence). Replay of the four recorded replies: `db9a94e6`, `2565fc10`,
`3de27c27` now bind (0 blocking issues); `4e3dc0ab` stays refused (`final_dependent`, a different
cause). Tests: `test_selector_nonvisual_admission.py` (six containment forms, several rows, two
selectors, partial overlap, Hypothesis containment/overlap property, the four replays from
`tests/fixtures/n7fx3_selector_nonvisual_replies.json`); the two `selector_repair_regressions`
repair tests now use a straddling row. Live effect unmeasured (needs paid calls). Hash scope:
`requirement_ledger.py`, `correction_gate.py`, `correction_production.py` and
`requirement_runtime.py` are listed in `flux2_private_http.py`'s source-hash list (checked); no
list was edited, but the recorded source hash of the qualifications that use it changes. The
FLUX preflight codes of the same task are in N068 row P12.
