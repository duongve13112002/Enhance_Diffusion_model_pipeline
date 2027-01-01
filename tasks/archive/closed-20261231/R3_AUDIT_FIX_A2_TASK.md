> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 audit fix A2: remove rule-based intent reading (counts, numerals, negation, observation audit, language fields)

Decisions 628-631. Branch `r3-afix-a2` from `r3-audit-fix` 1636b5f1. Owner: one Codex worker. Sibling cluster A1 (retrieval, variants, keywords, prompt compiler, text obligations) runs in parallel on `r3-afix-a1`; never edit an A1-owned file.

## Brief header (decision 336)

- **Goal:** R-261; remove deterministic intent reading from the A2 consumers under decisions 628-631. The configured model supplies meaning; code validates structure and exact NFC quotes.
- **Done check:** exact Sol F4/F5/A2-F7 regressions fail on the baseline and pass on the fix; absent/failed model evidence never authorizes or passes; exact-NFC quote properties hold; owned-consumer sweep and configuration audit complete; required focused checks pass or have explicit, justified `not_run` records.
- **Scope:** original A2 modules/tests plus approved placement guard configuration/callers/profiles and planner contract/projection/docs. No A1 modules, PM state documents or Git writes. Further scope blockers follow.
- **Run limit:** PM approved Step 0 and implementation. Foreground CPU checks through the test limiter, at most two pytest workers. No installs, paid/provider calls, network, GPU, detached processes or secret access.
- **Trivial:** no.

## Step 0 (decision 336; before any runtime edit)

Historical plan below was read and approved by the PM. Current implementation and blockers follow under Task brief; original questions are not renewed requests.

Final scope boundary: `generation_acceptance.py` and `visual_verifier.py` need a model-noun
transport migration; `count_qualification.py` needs evidence-bearing readings rather than
gold-derived noun-less readings. They are outside the approved extension and were not edited.
Exact lines, callers and failing tracked tests are recorded in the completion report for PM routing.

### Unknowns and failure modes

- **Ownership blocker, source-verified:** `config.py:9850-9935` requires `placement_semantic_guard.veto_hypernyms/veto_synonyms`; `automatic_placement.py:302-304`, `requirement_runtime.py:1054-1056` and `reviewed_placement.py:338-340` construct the A2 veto table, and `reviewed_placement.py:2140-2141` displays it. Removing its effect only inside A2 leaves ignored operational settings. These files are outside the assignment. Stop at this plan, as directed by the brief; do not delete, silently ignore or relabel those choices.
- **Coverage is consequential, source-verified:** width-derived `excerpt_units` (`prompt_segments.py:532-544`) determines atomic admission and `CoverageVerdict.TRUSTED` (`requirement_ledger.py:2941-2998`), and repair obligations (`requirement_planner.py:1854`). Removing the width heuristic needs a coherent coverage/atomicity contract and configuration migration; merely making the gate permissive risks silent acceptance.
- Model reading already exists, but some consumers still require digit-derived proof, noun/target spelling shape, lexical overlap or folded quote identity. Removing only the most visible helpers could leave sibling overrides or a legacy `off` path that silently authorizes missing fields.
- Exact NFC binding must preserve raw offsets without case/space/accent/compatibility folding, script assumptions or word-edge/proximity meaning. Canonical composition, combining sequences, Hangul, repeated/overlapping quotes and JSON/XML decoded spans need explicit probes. Ambiguous identity must review rather than guess.
- Closed schema answers and relation enums may look like word lists but are wire values selected by the model. Natural-language prompt instructions and labelled fixtures are not runtime intent parsers. Classify each use by its consumer, not its spelling.
- Changing shared prompts or payloads may invalidate grammar projections, repair logic, old durable evidence and digest pins. Existing bindings must never be rewritten to claim current qualification. No live quality or latency claim can follow from CPU doubles.

### Questions for PM, ranked, with proposed answers

1. **Resolve the proven outside-scope veto dependency.** Proposed: authorize one coordinated migration of `src/image_correction/config.py`, `automatic_placement.py`, `requirement_runtime.py`, `reviewed_placement.py`, affected committed profiles and their configuration/docs tests, or assign that migration to a named owner before A2 integration. A2 must not leave accepted-but-ignored veto settings.
2. **Resolve model-only coverage and atomicity.** Proposed: replace width/word-derived semantic admission with model-declared atomic obligations and coverage evidence bound by exact NFC spans, with missing/incomplete declarations reviewing. Reuse existing `requirements`, `non_visual` and `depends_on`; if their shape cannot express the needed completeness/atomicity statement, extend the shared contract in the existing call. Obtain shared-file ownership before that change; do not use an arbitrary character count as a substitute for meaning.
3. **Shared contract/prompt ownership if fields change.** Proposed: PM coordinates `planner_wire_schema.py`, `merged_vlm_contract.py`, relevant version/digest consumers, `contracts/REQUIREMENT_PLANNER.md` and `prompts/vlm/requirement-planner.md`. A2 owns `PlannerRequirementItem`/payload in `requirement_ledger.py` and embedded planner guidance in `requirement_planner.py`, but cannot safely change their projected protocol alone. Keep one merged call wherever already present; no new semantic call as a safety net.
4. **Premortem coverage.** Proposed: PM supplies/accepts the existing fresh Sol catalogue as the other-family input, augmented by the attack map below, before implementation. This worker creates no subagent and makes no unverified reviewer/model claim.

Decisions 628-631 are settled by the assignment; none of these questions reopens model-only intent or exact-NFC binding.

### Fail-closed allowlist invariant and attack map

An item may execute or attest only from present, schema-valid, source-bound structured model fields and the configured attestation policy. Code may validate IDs, references, hashes, bounds, control characters and exact NFC quote occurrence; it may execute integer arithmetic over model values. It must not derive, filter, merge or override intent from prose, numeral characters, scripts, shape, token overlap, lexical proximity or configured synonyms. Missing/failed/ambiguous necessary model evidence produces review/unverified, with a reason; never a rule fallback or silent pass.

| Attack class | Required tracked coverage after approval |
|---|---|
| Unicode/spelling and binding | NFC versus NFD equivalence; case, spacing, accents and compatibility characters remain distinct; composed Hangul/raw-offset round trips; fabricated, repeated and overlapping quotes; no word-edge or proximity veto |
| Negation/quantity | Sol `three mugs`; `at least 0 cats`; affirmative/negative/mixed/unknown model polarity; total/add/remove/lower/upper/range/ordinal fields; no digit parsing or zero-text fallback |
| Identity/binding | Sol target `car` with separate `No carpet` and anchor `carpet`; synonyms cannot invent conflict; bound requirement/entity/anchor IDs control identity; model `forbidden_conflict` controls the semantic veto |
| Numeric names | Sol `iPhone 15`, `F-16 aircraft`; quantity and noun identity remain separate model fields; symbols/numeric letters never erase nouns |
| Mixed scripts | Sol `東京タワー tower`, mixed-script tokens, multilingual equivalent prompts and number words; identical structured readings receive identical treatment |
| Missing model field/failure | absent polarity/count/noun/anchor/index/coverage evidence, malformed replies, reader failure and legacy untagged records all review/unverify where evidence is required |

### Plan and checkable finish line

1. **Finish primary-source tracing before code.** Record each owned public consumer through its callers to retrieval exclusion, placement admission, verifier verdict, trusted ledger or final job outcome. Classify every reported list and sibling text operation with file:line. Resolve the four PM questions and scope dependencies first.
2. **Freeze the red-proof matrix.** Add tracked regressions using the exact Sol inputs above; show baseline failures on a scratch baseline through `test_slot.py`. Add multilingual/numeric-name and missing-field tests, and Hypothesis exact-NFC binding properties. Label doubles; tests/scripts must obey the same model-only semantics.
3. **Replace the class, not instances.** Reuse model count/polarity/noun/relation/index fields and existing placement `forbidden_conflict`. Retain arithmetic over structured integers and actual integrity checks. Remove prose/numeral/script/substring/synonym gates, lossy quote matching and width-based semantic admission after coordinated migration. Preserve model failure as review/unverified and keep existing call budgets/call count.
4. **Sweep and verify once per bytes.** Search the entire owned area and callers for sibling numeral, word-list, script/shape, regex, substring, overlap, folding and width uses; classify retained literals. Run required importer/caller and pin checks through the limiter. Mutate about 3-10 changed risky paths on scratch copies, focused commands only, at most two workers. Self-review all acceptance/audit dimensions.
5. **Accepted-attempt handoff.** Update affected documentation once through the agreed owners, record exact commands/results and configuration audit rows, clean owned scratch, leave no processes, report scoped Git diff. PM commits; this worker does not.

Finish means all done checks pass and ownership/configuration/contract dependencies are resolved; Step 0 itself is not an implementation or acceptance claim.

### Preliminary owned-consumer sweep (source inspection or explicit Sol source finding)

This is the initial plan inventory, not the completed class sweep. Complete caller paths and sibling classifications are required before code.

| Owned file:line | Observed/reported issue and planned disposition |
|---|---|
| `add_counts.py:65-190,193-293` | Unicode numeral token/value parsing and prompt numeral coverage override model counts; remove semantic parsing/coverage, bind model quote by exact NFC and validate structured form/value; retain count arithmetic at `:308` |
| `count_observation.py:283-377` | Numeric noun veto, digit contradiction, folded/whole-word quote binding; replace with model noun/count fields and exact NFC occurrence; inspect every observation/attestation consumer |
| `count_reading_carrier.py:54-179` | Carrier approval, language-tag regex and digest plumbing; retain actual ID/tag/hash/schema checks, trace whether any inherited digit proof gates authority |
| `language_fields.py:165-306,350-460` | NFKC/casefold offset binding, mixed-script rejection, lexical touching/whole-word checks and noun/numeral/index rereading; exact NFC binding and structured model values replace them; audit the remaining authority/record readers |
| `auto_reference_keywords.py:253-359` | Sol zero-text fallback and script/shape count/subject rules; consume count basis/value and model entity/polarity fields, never parse a prompt numeral or derive a lexical subject |
| `polarity_authority.py:123-126` | Numeric-character helper powers downstream semantic refusal; remove that dependency; preserve explicit structured polarity/authority validation |
| `generation_keywords.py:206-218` | Numeric noun refusal overrides model reading; use model fields; sweep negative-scope and original-denied-text consumers for text-derived authority |
| `observation_audit.py:1048-1059,1451-1500,1740-1819` | Folded target merging, synonym/hypernym closure, substring negation and anchor identity; replace semantic decisions with structured entity/dependency/model conflict evidence. Config migration outside A2 is required |
| `observation_verify.py:90-124,478-509,528-555` | Sol classifies answer maps/restated labels as integrity candidates; verify closed model answer enums versus free-prose parsing. Use exact NFC identity for quote/label binding; sweep count observation call |
| `requirement_ledger.py:1171-1290,1406,1679,1748,1868,2582,2827,2872,2941-2998` | Structured model fields exist; width atomicity/coverage and edit-fragment folding can affect obligations/trust. Remove semantic heuristics through coordinated model coverage/atomicity design; keep explicit enum/dependency validation |
| `requirement_planner.py:1854,2097-2132,2432` | Width affects repair obligations; embedded prompt already requests model polarity/count/noun/relation/index. Update guidance/binding with the agreed contract, preserving merged-call reuse |
| `prompt_segments.py:389-544` | Folded/whole-word quote lookup and width units exceed exact NFC occurrence; trace every raw/decoded offset consumer and remove semantic width admission. Retain actual JSON/XML/tag structure parsing only where it decodes explicit structure |
| `fold_order_check.py:59-103,225-260,335` | Prompt text/closed reply parsing appear model-based; classify by full consumer trace, retain schema-selected enums/IDs, remove any lexical inference uncovered |
| `fold_order_types.py:23-32` | Structured verdict containers appear protocol-only; verify enum values are not matched against user prose and preserve failure verdicts |

## Task brief

- **Task name / R-ID:** R3-AUDIT-FIX-A2 / R-261, decisions 628–631.
- **Responsible role:** assigned Codex implementer; PM owns integration. No delegated agents.
- **Task difficulty and assigned model:** cross-cutting/high risk; exact model/effort unspecified in brief, session unchanged.
- **Reasoning effort and reason:** trace consumers to execution and attestation.
- **Preloaded skills:** none applied.
- **Current status:** authorized implementation complete; integration remains unaccepted pending outside model-evidence/API migrations and interrupted coverage. No renewed Step 0 approval request.
- **What was already done:** approved veto migration, model-only count/polarity/source/coverage work, tracked regressions and bounded CPU checks.
- **Expected output:** coherent migration, contract/digest consumers, tests and audit. Previously approved dependencies are implemented; remaining outside ownership and validation limits are named in the completion report.
- **Constraints:** checkout only; canonical venv; no secrets/auth, Git writes, network/provider/GPU, installs or detached processes.
- **What must not be repeated:** heuristic fallback, ignored settings, historical evidence promotion or A1 edits.

### Resolved scope extension (historical dependency record)

Resolved by the PM scope extension: reviewed_ledger.py, its tests, the planner measurement fields/validators and profile keys are now owned. Implementation continues; the historical blocker description below records why scope expanded.

The PM granted the reviewed_ledger migration, its tests, the three planner
measurement settings/validators and matching profile keys. Both former blockers
are implemented. Do not re-ask either scope question or restore excerpt_units.

### For A1

- Post-timeout sibling fix: local/durable model participant IDs now bind across source segments. `requirement_planner._PLANNER_FIELD_REPAIR_TEXT` no longer asks for same-segment targets. `requirement_ledger.planner_order_candidates` supplies the whole prompt in its legacy `segment_text` context and every declared entity in source order; preserve this context in merged projection and update repair/context goldens. `language_fields.segment_windows` supplies the complete source for count/image/negation quote validation. No new reply field or additional call is introduced.
- Frozen local V27 fingerprints (offline rendering, no tokenizer/provider qualification): off mode system SHA256 `a0276a1682ad7b3778856cfad54d7bbf52a4f478123312f80921fee99aeb9e90` (2913 bytes), bare schema `f14c6f8cd337f937ec628a7535b360f1a70fab0a9b050bca1331f1c7f18b21dd`, versioned wire `59669a58d9248332d31e1a5ddd66687519b107e9dcdf636345aa2f22a16683ae`; required mode system `9fb7ee4ee6b2e5f7cc06890ad059e9a27136761d0b7ad6fcb3e76646fda7e518` (4447 bytes), bare schema `3c073169af538bf3b2047a16411f0a14fc1adc5ffa939b3d9ae2898b187767dd`, versioned wire `191c12abb0d19e25ded80defd4a387f6050e146f8753f9981b11a92437cc6b3d`. Merge and re-render your own combined goldens; historical V24 token counts do not qualify V27.
- Current planner wire is **requirement-planner-wire-v13** (planner_wire_schema.py:38,68); current planner prompt is **REQUIREMENT_LEDGER_V27** (requirement_planner.py:111,125). Every projected reply requires root coverage_complete and each requirement's atomic boolean; dependent items require explicit depends_on. Shared guidance/schema already propagate through merged_vlm_contract.py:537–547,644–658. Bump the merged template/revision and its golden/digest consumers; preserve old evidence as historical.
- Remove obsolete measurement plumbing in merged_vlm_contract.py:384,454,468–469,489,500,650 and merged_vlm_service.py:441–443,462–478,489–491,832–843,1316,1418,1448–1450,1462–1486,1538. Remove the three fields from planning limits and arguments/call payloads; config no longer has them. No substitute constant and no new call.
- Associated consumers requiring the same API migration: merged_vlm_edit.py:390,538,557–559; merged_vlm_repair.py:155–223; prompt_enhancement.py:274–276,608–711,1006–1008,2077–2131. These are not edited by A2. PM should route any additional outside-owned construction sites found by the final sweep.
- Additional outside-owned callers found by collection/sweep: scripts/wp13_planner_score.py:12 still imports the deleted width helper and uses it in scoring; scripts/wp13_qwen_live.py still forwards measurement settings; src/image_correction/vlm_diagnostic.py:1572–1583 forwards the old planner arguments. PM must route these harness/diagnostic migrations. No width helper is restored to make imports or scores pass.
- Exact NFC only: no case/separator/compatibility folding or lexical count/scope fallback. Missing model coverage/atomicity/polarity must review. A2 will record resulting cross-cluster test failures separately from owned failures until A1's migration is integrated.
- Additional V13/V27 model coverage evidence: flagged command EVENT items declare `covered_by`, reply-local indexes of retained visual obligations carrying the command. Missing/empty/unbound evidence reviews; code does not infer carriers, taken objects or coverage from source words, spans, incoming-object tags or adjacency. A2 owns schema/local binding/prompt/durable evidence; A1's shared plan projection must carry this field in the same merged call and bump merged goldens. No extra call.
- V27's planner request now includes `original_prompt` verbatim, alongside segments, format and source hash (requirement_planner.py payload construction). The model must see the complete source, including keys/comments/symbols absent from segment values. A1 must retain that complete original context in the merged projection; segment coverage is never a character/shape substitute. Schema/prompt fingerprints will be recorded after the owned contract freezes.
- For PM routing: `knowledge_auto_bundles.py:569-597` still folds case/spacing and rejects private-use/unassigned codepoints at the knowledge ingress boundary. A2 removed that call from its query admission: bound model queries now preserve exact NFC spelling and Unicode shape. This unowned server boundary is not certified fixed by A2; route its semantic normalization/validation migration to the knowledge owner. No unauthorized edit or replacement protocol is introduced here.

- Step 5 started (PM scope extension): obsolete planner settings are refused explicitly; exactly their three keys are removed from 21 committed profiles, using small deletion hunks.
- Result: no other profile values touched in this continuation. Reviewed admission, obsolete API plumbing and test migration now proceed without another Step 0 stop.
- Step 6: reviewed admission now consumes model atomicity/coverage and exact NFC; deleted width API and its three settings are migrated across owned code, 21 profiles and direct test constructors. Placement regressions now pass.
- Result: latest count/planner/schema focus is 222 passed, 2 skipped and one job-bundle failure under investigation; unrelated merged API callers still require A1. Current contract/prompt documentation explicitly supersedes historical width/word-edge/token evidence.
- Step 7: fold tests exposed that command-to-obligation coverage also needs an explicit model edge. Extend the unreleased v13/V27 contract with covered_by and durable carrier IDs; reject the narrow alternative of inferring a carrier from containment, nearby negatives or participant change tags.
- Result: implementation/fixture migration continues; CPU doubles prove protocol behavior only. Current remaining cross-cluster errors include stale merged/harness measurement APIs and StoreTransferSetupError from the independently migrated store-reader policy.
- Diagnostic union4 selected 636 files (536 direct importers, 386 configs/ files, 39 pin/golden suites; overlapping sets). Stopped only its recorded child PID 21900 after ongoing contract/fixture changes made it unsuitable as frozen acceptance evidence; partial failures retained, remaining not_run. The limiter exited and released its slot. A final stable-byte union is still required.
- Step 8 red proof: placement label sibling regressions on existing isprintable/quote/backslash gates produced 4 failed, 1 passed (55 deselected) in 1.89s; report .tmp/a2/shape-red.txt. These were additional F7 siblings, not a new reviewer or live-model result.
- Result: target/anchor validation now permits NBSP, private-use, JSON-escaped quotes/backslashes and retains UTF-8/control/length checks only; focused green verification follows. Closed-key/tag parsing and URL-hostname casefolding remain protocol/transport operations, not prompt meaning.
- Step 9: the sibling sweep found legacy multilayer prose decoding and shape/character-coverage vetoes in reviewed_placement, whitespace rewriting of target quotes, dependency-propagated attribute negation, and a generation missing-noun-field pass. Remove those readers; retain raw encoding/control checks, exact NFC and model-declared coverage. Delete unused uncovered-alphanumeric helpers and their obsolete oracle.
- Result: generation missing-field red proof is 2 failed/1 passed/67 deselected (noun-field-red.txt); missing noun/item now refuses. V27 planner input includes the complete raw original_prompt so model coverage does not depend on which pieces the structural segmenter can expose. Current A2 regression before these sibling additions: 67 passed in 2.21s.

- Placement contract change: observation_audit.py now emits **PLACEMENT_REFINE_V10**. Its prompt reads word/digit quantities by the same meaning and does not treat numeric names as extra quantities. Existing V09 WP8 evidence remains historical; wp8_contracts.py:294 and wp8_grounding.py:61,297 are outside A2 and must not be repainted as V10 qualification.
- Additional PM routing: count_qualification.py:435-449 constructs a FieldCountReading from registered expected totals without a model noun quote. Count consumers now correctly refuse it. Migrate the qualification reading contract/producer through its owner; do not synthesize a noun from gold labels to make integration tests pass.
- Final owned sibling removal: unused _carrier_places/_repeated_places and quoted-span preference logic deleted. The active resolver already reviews ambiguous exact-NFC occurrences; no reply-order or quote-punctuation placement fallback remains.

### Research evidence

| Question | Source (HEAD 1636b5f1 unless stated) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Existing semantic fields and outcome | language_fields, model_text_reader, count_reading_carrier, observation_verify; owned callers | Raw selected source | Integer basis/unit/noun/polarity/relation/index already exist; comparison feeds placement and verification. No new call needed | source-verified |
| Placement conflict | observation_audit, automatic_placement, requirement_runtime, reviewed_placement | Raw source/callers | Existing forbidden_conflict and anchor IDs can decide meaning; limits feed parsing, permission and review outcomes | source-verified |
| Retrieval scope | auto_reference_keywords, generation_keywords, polarity_authority | Raw source/callers | Exclusions feed requests/coverage reasons; overlap/dependency closure could negate model-affirmative entities | source-verified |
| Trust/repair | requirement_ledger, requirement_planner, prompt_segments, reviewed_ledger | Raw source/callers | Width/inferred dependencies affected trust/repair; current code uses model completeness/atomicity and explicit coverage edges. Reviewed/config dependencies are now authorized and migrated | source-verified |
| Shared merged call | merged_vlm_contract.py:537–547,644–658; service read only | Raw source | Shared planner schema/rendered guidance automatically project into existing merged call. A1 owns merged version/digests | source-verified |
| Research reuse | docs/note/N025-qwen-planner-wire-schema-projection.md | Raw selected note | Historical coverage_complete prototype; not current provider evidence | documented |
| Unicode behavior | Canonical Python 3.12 unicodedata; Hypothesis regressions | Actual CPU checks | NFC/NFD, Hangul Jamo, raw-offset round trips and case/space/compatibility distinctions tested | experiment |
| Sol exact cases | .tmp/sol-check/unicode-review.md; wl-rows.md; new tracked test | Raw reports plus execution | Initial runtime: 12 failed/2 passed; three mugs, numeric names/mixed scripts, at least 0 cats and car/No carpet covered | experiment; original reports source-reasoned |

No live model quality/latency claim follows from doubles. No external API capability added.

### Configuration impact

- Removed placement synonym/hypernym settings/parser/table and three mappings. Six profiles migrated: dev, external-qwen, linux-h200, services/correction, evaluation/r3-gen-8gb and r3-gen-8gb-correction.
- Obsolete veto keys explicitly refused; supported_languages remains required, validated and overridable.
- No provider/model/device/resource/concurrency/inference/retry/path/lifecycle choice or additional call.
- New semantic protocol: root coverage_complete, per-requirement atomic strict booleans; dependent items explicitly bind entity indices; flagged command events declare covered_by retained obligations. Durable model_coverage_complete/model_atomic/model_carriers missing/incomplete => review, including old evidence.
- Wire revision requirement-planner-wire-v13; prompt REQUIREMENT_LEDGER_V27 for current projections. Generic quote schema plus local bounded/control/exact-NFC validation.
- **Digest status:** owned V13/V27 schema/prompt goldens and profile byte bounds migrated and tested. A1 merged template/digests remain a separate integration dependency. Historical evidence is unchanged.
- Removed max_atomic_excerpt_units, min_blocking_uncovered_run_units and max_uncovered_unit_fraction, their validators/call plumbing and exactly their keys in 21 committed profiles. Any obsolete key, including null, produces a clear migration error; 12 refusal cases pass.

## Steps

- Step 1: removed numeral/word, numeric-name/script, substring/synonym and anchor spelling intent readers; migrated the veto profile section.
- Result: counts/polarity/relations/conflicts come from model fields; transport/schema/arithmetic checks remain.
- Step 2: migrated ledger/reviewed admission and removed planner measurement settings from code and 21 profiles, with obsolete-key refusal.
- Result: coverage_complete/atomic/depends_on/covered_by evidence controls trust and command folding; old durable evidence reviews.
- Step 3: migrated quote/offset binding and per-item authority to exact NFC, removed overlap/dependency polarity propagation and missing-noun generation admission.
- Result: multilingual, numeric-name, missing-field, NFC/NFD/Hangul and command-coverage tracked regressions pass in the 531-pass delta run.
- Step 4: replaced width/fan-out/identity/whole-word test oracles with explicit model declarations; model fixtures use wire annotations or complete labelled replies.
- Result: 287 count/config tests passed; 531 passed/2 fixture failures in the later delta, both fixtures corrected for the pending final delta.
- Step 5: fixed lossy repair preservation, raw reviewed-placement decoding/shape gates and placement prompt numeral bias; removed dead ambiguous-quote heuristics.
- Result: repair red proof 2 failed before the fix; current shape and repair-subset mutants killed. Placement contract now V10; no V09 evidence rewritten.
- Step 6: run the required importer/config/digest union and final delta, static checks, audit, then cleanup.
- Result: the 635-file union stopped at the previous turn limit near 67%; incomplete/not_run. Resume validation used targeted deltas, recorded below; integration remains unaccepted.

### Class sweep

Baseline file:line finding index is above. Fixes/classification:

| Consumer | Result |
|---|---|
| add_counts count reading | Model integer + NFC quote; arithmetic retained, numeral parsers and overlapping-phrase heuristic removed |
| count_observation | Model noun/count; no digit contradiction, entity-text fallback or lossy/word-edge binding |
| language_fields | Exact NFC raw offsets; no number/mixed-script/proximity gate; count/index/polarity bind exact spans |
| polarity_authority / generation_keywords | Exact per-requirement checked model polarity; no negative overlap/dependency propagation or typed-key fallback; missing/mixed/unbound unproven |
| auto_reference_keywords | Zero only from model TOTAL=0; no text-zero/script gate, lexical facets or ingress case/spacing/shape normalization; exact NFC query spelling preserved |
| observation_audit | Model forbidden_conflict/anchor IDs; exact NFC model target labels for execution grouping; lexical veto tables/substring identity removed |
| observation_verify / count_reading_carrier | Closed model answer enums, carriers, IDs/hashes/schema retained as protocol; caller test migration incomplete |
| requirement_ledger / planner | Model completeness/atomicity/dependencies/carrier IDs; exact repair declarations; no width, inferred participant, containment-preservation or ambiguous-quote fallback |
| prompt_segments | NFC-only source lookup, no word/case/separator/compatibility equivalence; preserve all nonblank segments. JSON/XML/closed wire keys parse structure only |
| reviewed_ledger / excerpt_units | Reviewed admission uses checked model declarations and exact NFC. Deleted width helper after removing owned callers; unowned wp13 score/live and vlm_diagnostic callers are listed For A1/PM rather than restoring the API |
| fold_order_check/types | Model instructions and closed verdict/ID/hash containers; no prose meaning reader found |
| config guard / placement callers | No natural-language veto settings; retain language-tag syntax and execution policy |

Scoped Select-String sweep covers the 14 original modules, reviewed_ledger, placement callers, planner projection and the approved config sections: Unicode numeric/decimal/digit, east_asian_width, casefold, spans_overlap, _states_zero, veto symbols and excerpt_units. URL-hostname folding and closed wire-key/tag parsing are transport/protocol operations. Historical diagnostic fields remain decodable without granting trust. Shape sweep also removed segment_prompt's isalnum filter and placement isprintable/escaped-label gates. Final sweep/check evidence follows before handoff.

Word-list row classification: WL-016 `EDIT_FORMS` is the closed model count-form grammar; WL-020 `PlacementRelation` is a structured relation enum executed by geometry; WL-021–023 and WL-024–028 are closed model answer/preservation/damage wire maps. They never scan prompt prose and are retained as protocol-bound. New ledger dependent-kind/change-kind sets, language field names/statuses, order-check roles/versioned model instructions and the count carrier's BCP-47 tag validator likewise decode structured output. Natural-language examples in runtime prompts instruct the model rather than classify user text in code. No lexical synonym/numeral/script table remains in an owned intent consumer.

Post-timeout sweep also removed live/durable same-segment participant vetoes and neighbour-radius field binding. The unused `evaluate_fields(index_heads=...)` API is removed rather than silently accepting a head list; a tracked refusal test rejects that obsolete argument. Scoped source search found no production caller passing it.

### Configuration audit (per changed key)

| Value/key | Validation and runtime effect | Profiles | Override/refusal evidence | Literal class |
|---|---|---|---|---|
| placement_semantic_guard.veto_synonyms | Removed; presence, including null, clearly refused. No ignored synonym table | Six guard profiles migrated | test_obsolete_synonym_config_is_refused; new model car/No carpet and missing-conflict tests | configurable (removed) |
| placement_semantic_guard.veto_hypernyms | Removed; explicit obsolete-key refusal, no taxonomy reader | Same six | Same refusal regression plus existing placement/config migration tests | configurable (removed) |
| requirement_planner.max_atomic_excerpt_units | Removed; explicit obsolete-key error even for null. Atomicity comes from the model | 21 planner profiles | test_obsolete_planner_measurements_are_explicitly_refused (four values/key) | configurable (removed) |
| requirement_planner.min_blocking_uncovered_run_units | Removed; no prose-width coverage threshold remains | Same 21 | Same four-value/key refusal matrix; model incomplete/missing coverage reviews | configurable (removed) |
| requirement_planner.max_uncovered_unit_fraction | Removed; no character/word fraction substitute | Same 21 | Same four-value/key refusal matrix; false/missing model declarations review | configurable (removed) |
| placement_semantic_guard.supported_languages | Retained required, unique validated BCP-47 tags; model-declared qualification metadata, no prose script gate | Six existing explicit profiles | test_guard_language_override_and_missing_refusal: vi and en+ja overrides, missing refusal | configurable |
| Model/provider/task/format/path/endpoint | No new backend, identity choice, endpoint, call or fallback | Other keys untouched | Required config selection executed; no new operational default | configurable |
| Device/dtype/RAM/VRAM; workers/concurrency/batch | No resource implementation change | Unchanged | CPU doubles only; live/resource checks not_run, prohibited | configurable |
| Geometry/steps/guidance/strength/seed | No inference choice added | Unchanged | Placement arithmetic/geometry checks retained | configurable |
| Retries/deadlines; cache/temp/output paths; lifecycle | Existing configuration retained; no warm process or detached call added | Unchanged | Foreground test limiter and in-workspace scratch; cleanup reported below | configurable |
| coverage_complete/atomic/depends_on/covered_by; durable model flags/carrier IDs | Strict model wire declarations and validated IDs; missing/incomplete/unbound => review | Wire v13 / prompt V27 | Tracked model-intent/repair/property tests; no semantic rule fallback | protocol-bound |
| NFC quotes, hashes, source offsets, schema enum/integer/array bounds | Exact canonical text, actual protocol/control/length checks and structural arithmetic | Existing bounded protocols | Hypothesis exact-NFC/NFD/Jamo properties; case/space/compatibility distinctions | protocol-bound |
| Planner v13/V27 and placement V10 identifiers | Wire identity; historical pins/qualified evidence never relabelled | Current owned contracts | Owned schema/prompt goldens and revision tests; merged A1 migration pending | protocol-bound |
| Frozen historical digests | Immutable historical identity, not qualification of current code | Historical fixtures unchanged | Old evidence is allowed to refuse under new guards | artifact-bound |
| Synthetic model replies/multilingual inputs | Complete author-labelled fixtures; no prose parser supplies missing evidence | Tests only | Red/fixed regressions and current scratch mutants | test-only |

## Resume checkpoint (PM timeout continuation)

- The previous turn ended at the 240-minute limit. `required-union-final` stopped near 67%; its required broad selection is `not_run` (incomplete, stopped at turn limit), not a passing run. Recorded child PIDs are no longer running. Existing source/task files are present; subsequent focused deltas validate their contents.
- Current delta evidence: `final-delta` reported 32 failed, 1179 passed, 3 skipped; deduplicated fixture/API migrations and a request replay binding gap are being resolved. Latest entity-preservation delta: 3 passed. Padding and NFC-offset pre-fix snapshots demonstrated 3 and 7 regression failures respectively.
- For A1 remains actionable below: merged planner wire v13 / prompt V27, full original prompt and model coverage/atomicity/dependency/carrier declarations; update merged template/version/digest together, without rewriting old evidence. Outside consumers of removed APIs and remaining mixed-script gates remain explicitly routed, not restored by A2.
- Next: fix request replay by binding structured request evidence, migrate explicit model doubles and deleted-API tests, then run targeted deltas. No new broad run, provider call, or Git write is authorized by this checkpoint.
- Step 10: `derive_selection` now requires the complete original/enhanced prompt hashes to match the stored model ledger before any placement reading is executed. The old numeral-based replay test becomes ten source-integrity cases; numeric, multilingual and combining-mark suffixes all require fresh evidence.
- Result: migrated explicit image-reader model doubles, local provider identity, root coverage declarations and the deleted reviewed JSON walker inventory; planner repair now expects review when an earlier declaration disappears. Focused `resume-fixtures` and the previously interrupted entity red proof are queued through the shared limiter. No test slot owner is altered.
- Step 11: late sibling sweep found a remaining neighbour-radius field quote gate in `language_fields.segment_windows`. Full-source NFC lookup now replaces it for count/image/negation fields; missing or repeated evidence still refuses. Three tracked synthetic field cases retain a saved pre-fix source tree for red proof.
- Result: checking sibling same-segment dependency validation before freezing this delta; explicit model IDs, not source proximity, must bind participants. No new model call or field is needed.
- Step 12: removed both live and durable same-segment dependency vetoes; order-check context includes the complete source and all model-declared entities. Repair guidance now permits IDs across source segments. Migrated the old binding tests away from inference/containment/hash-compatibility assertions and the deleted WP13 width API; external scorer/live migration remains routed.
- Result: v13/V27 gains no additional field or call in this step. Normal prompt/schema fingerprints above remain applicable; repair guidance and order-check input change, so A1 must refresh their merged repair/context goldens as well. New participant/context cases join the saved-source red proof; current validation is queued behind other workers' shared slots.
- Process audit limitation: Windows denied `Get-CimInstance Win32_Process` command-line metadata inspection (`Access denied`, HRESULT 0x80041003). No retry or alternate metadata query, process stop, or shared-slot change followed. Previously recorded child PIDs are gone; residual old queued-wrapper ownership cannot yet be certified. Current foreground tool sessions remain explicitly tracked.
- Resume fixture delta: 371 passed, 7 failed, 1 collection error in 51.05s. Corrected the planner-segments import, independent ENTITY fixture dependency omission, obsolete request-reuse oracle and the last deleted reviewed-placement JSON walker inventory row. A repair reply's own schema analysis remains `succeeded`, while its final ledger is explicitly review with a dropped-obligation diagnostic; the test now checks both levels. One mixed-script failure remains in A1's unchanged keyword gate. Only failed/previously uncollected cases are re-run in `resume-fixture-delta`.
- Additional tool limits: `clocksleep` and Node REPL were rejected by the exact role allowlist; no retry. A combined command containing read-only `git symbolic-ref` was rejected by the worker Git allowlist before execution; no alternate branch query followed. Independent authorized Ruff checks then ran separately and passed (`140 files already formatted`). No denied action was reworded or escalated.
- Step 13: final identity sweep found `observation_audit._bind_group` collapsed different model anchor IDs with identical display labels. Relation agreement now retains the anchor ID; distinct declarations review even when their names match. No new field, call, configuration value or prompt revision is needed.
- Result: six labelled ID/label cases cover numeric names, mixed scripts and repeated IDs. Saved-source red proof plus nine current anchor cases are scheduled separately; the ongoing 67-file delta predates this three-line source change and is not claimed as its verification.

- Step 14: closed the public planner-schema alphabet injection path: only the generic nonempty Unicode quote pattern is accepted; arbitrary prose alphabets are refused. Source-snapshot red proof: one expected failure (schema SHA256 `7a8874c4d6788aa100497671993e85e1bbbf0906d025d9feb67f71c9717e0d80`), current tracked regression passes in the 481-pass delta. Normal prompt now explicitly permits participants across source segments; the current V27 fingerprints above supersede intermediate renderings.
- Result: planner v13 fixtures/properties/goldens now require model atomicity, coverage and participant declarations. Current profile pins migrated for the five removed settings; `tests/fixtures/a2_profile_history.json` freezes only the retired baseline keys from `1636b5f1` to reconstruct historical hash witnesses. No old evidence or historical digest was rewritten. Latest 10-file delta: 481 passed / 21 failed / 3 skipped; subsequent noun/golden delta: 147 passed / 8 failed / 1 skipped, with remaining failures traced below.

### Newly traced outside-owned dependencies (PM route required)

- `generation_acceptance.py:880-886` drops the model noun when constructing `visual_verifier.VerificationCountReading`; `visual_verifier.py:173-187` has no noun field and reconstructs a noun-less `FieldCountReading`. Flow: trusted planner ledger -> generation verification request -> `_validate_generation_output` -> owned `observe_count` correctly refuses missing noun. `test_count_entities_plumbing::test_the_checked_model_noun_does_not_require_an_entity_label_match` reproduces this; do not infer a replacement from `count_entities`.
- `count_qualification.py:435-449` constructs `Trial.reading` from registered numeric gold with no model noun evidence; `row_flags` and `ScriptedVerifier._total` now correctly fail closed. Explicit model-noun readings supplied to the generated alternative-count tests still fail at the separate noun-less `Trial.reading`. This is a qualification-contract migration, not permission to derive model evidence from gold labels. The accepted-alternative, agreement and count-verified coordinator failures share this path.
- T2 investigation resolved inside owned tests: the stored model `target_quotes` declaration was absent from the synthetic region. The fixture now declares it explicitly; both M-k positives and missing/wrong-quote negatives pass. Execution-label spelling does not override the model source noun. Final T2 delta: 13 passed; this is labelled-double evidence, not live inference.

## Completion report

### Changes and status

The authorized A2 implementation and approved extensions are implemented. Integration is
**not accepted**: outside-owned callers still use deleted APIs or lose model evidence.
Current wire/prompt are v13/V27, placement V10. The `For A1` section above is the exact
merged migration request; A1 source was not edited. Missing readings still review.

The final manifest freezes 170 code/test/profile/contract files in
`.tmp/a2/final-manifest.json`; `.tmp/a2/final-symbols.txt` gives current consumer lines.
`verify_manifest.py` ran through the absolute limiter and verified all 170 frozen hashes;
the task report is intentionally excluded from its own manifest.
Config changes stay in the two approved sections; the 21 profile diffs remove only the
five obsolete keys and obsolete veto comments. No committed profile retains those keys.
The row-by-row Configuration audit above remains the acceptance inventory.

- Step 15: migrated current profile and gate fingerprints without altering historical pins;
  complete labelled count doubles now state noun quotes, participants and T2 target quotes.
- Result: the schema/repair/golden fixtures execute the model declarations. Entity labels
  cannot supply a missing noun or override it; noun evidence lost outside A2 remains a
  visible failing integration test. No provider call or semantic compatibility shim was added.

### Actual checks and commands

Canonical interpreter and limiter (absolute paths on every test/probe/mutant command):

```text
D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B
D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/test_slot.py --
D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B -I
.tmp/a2/continue_checks.py REPORT TEST_PATHS -n 2
```

Each runner asserts `image_correction` import origin. `PYTHONNOUSERSITE=1`,
`PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and pytest `-o pythonpath` are the worktree's
forward-slash `src`; TEMP/TMP/basetemp/Hypothesis stay under absolute `.tmp/a2`.
`ANTHROPIC_BASE_URL` is unset, pytest cacheprovider disabled. Shared slots never bypassed.
Runners, named selection manifests and result reports remain under `.tmp/a2`.

Results below overlap; **do not sum them as distinct tests**.

| Report / selection | Actual result / limitation |
|---|---|
| Initial required config/evidence/JSON-depth plus seven filename pins | 731 passed / 2 skipped / 2 obsolete fixture failures; subsequent fixture deltas corrected them |
| `final-delta.txt`, prior continuation | 1179 passed / 32 failed / 3 skipped. Diagnostic precursor, superseded only for nodes exercised in later deltas |
| `required-union-final.txt` | **not_run: incomplete**, stopped at the 240-minute turn limit near 67%. The planned union had 635 unique files: 535 importers, 386 literal-config sweep files, 39 pins/goldens plus mandatory suites (overlapping sets) |
| `resume-fixtures.txt` | 371 passed / 7 failed / 1 collection error. Request replay, fixture declarations, deleted walker inventory and repair oracles corrected; A1 mixed-script gate remains |
| `resume-fixture-delta.txt` | 61 passed / 1 failed; remaining unproven-original-scope oracle corrected and passed in the later 481-pass delta |
| `resume-contracts.txt`, `resume_contracts.txt` (67 files) | 2713 passed / 494 failed / 5 skipped. Includes `test_config_key_effect`, `test_evidence_hash_scopes`, planner/merged goldens and all 39 selected pin suites. Failures deduplicated; this is not a current all-green run |
| `latest-contract-delta.txt` (10 files/nodes) | 481 passed / 21 failed / 3 skipped. v13 branch/property/repair fixtures, current alpha-guard and ID regressions pass. A1 merged API, current noun fixtures and golden updates identified |
| `noun-golden-delta.txt` | 147 passed / 8 failed / 1 skipped. All nine current profile pins and V27 prompt pins pass; remaining count transport/qualification and T2 fixtures traced |
| `attestation-final-delta.txt` | 115 passed / 2 failed. Current gate fingerprints and model-noun carrier row pass. T2 negative oracle changed to explicit wrong model quote and then passed below; qualification override still fails outside A2 |
| `t2-target-delta.txt` | **13 passed**: both M-k positives, two execution-label cases, missing/wrong-source/typed-count failures |
| `anchor-delta.txt` | **9 passed**: six ID/label cases plus three escaped/private-use label cases |
| `entity-delta.txt` | **3 passed**: entity declarations cannot disappear during repair |
| `quote-repair-final.txt` | **41 passed**, including exact-NFC Hypothesis properties, canonical composition/raw offsets, planner repair and prompt segmentation |
| Full configured Ruff check, 145 changed/new Python files | exit 0, JSON report `[]` |
| `ruff format --check --no-cache`, same 145 files | Exact output: `145 files already formatted` |
| `mypy-resume-all.txt`, `--no-incremental ... src` | **30 errors in six outside-owned modules**, 482 source files checked; no owned error reported. Modules: merged_vlm_contract/service/edit/repair, prompt_enhancement, vlm_diagnostic |
| `mypy-last-delta.txt`, `--follow-imports=silent` planner_wire_schema.py + observation_audit.py | `Success: no issues found in 2 source files` after final alphabet/anchor changes; previous 4-file and 2-file owned deltas also passed |
| Scoped `git diff --check -- src/image_correction tests configs contracts/REQUIREMENT_PLANNER.md prompts/vlm/requirement-planner.md tasks/R3_AUDIT_FIX_A2_TASK.md` | exit 0; no Git writes |

The final quote/property command selected `test_a2_quote_offsets.py`,
`test_a2_repair_bindings.py`, `test_prompt_segments.py`. T2 selected its typed-positive,
short-of-typed and execution-label nodes. The 10-file delta selected planner wire/schema,
binding, contract-v3, required-fit, count entities/attestation, profile goldens, the
unproven-original-scope retrieval node, and `test_a2_model_intent.py`.
Offline `prompt_probe.py`, `gate_probe.py`, `prepare_profile_history.py` also ran through
the limiter. Gate fingerprints are labelled coordinator doubles; no live evidence.

### Red-proof index and targeted mutants

| Changed class | Captured-source result | Fixed evidence |
|---|---|---|
| Sol exact inputs: quantities/numeric names, substring/synonym conflicts, script/shape, missing field | Initial baseline 12 failed / 2 passed | Tracked `test_a2_model_intent.py`; later focused deltas |
| Placement readable-shape/escaping gate | 4 failed / 1 passed / 55 deselected | Shape/private-use/escaped identity regressions; 9-pass anchor delta |
| Missing model noun/item authority | 2 failed / 1 passed / 67 deselected | Missing-field regressions stay review; outside transport failures remain visible |
| Contained-fragment repair preservation | 2 assertion failures before fix | Repair deltas and final 41-pass quote/repair selection |
| Entity repair exemption | 3 failed / 41 deselected; source SHA `36a502aa36a5afcb8570916be811094f17dadf7d3385858c94a4221def56a9ad` | 3 passed / 43 deselected |
| Quote padding | 3 failures; language_fields SHA `2826a0d2a2c76aa9c0a5ebfcf24c61651c81ba5d1c7eed3d1531f47228614bfe` | Exact-source quote regressions in focused deltas |
| NFC provenance / partial combining clusters | 7 failed / 5 passed; prompt_segments SHA `decd099622ead25c463c9478da5fff98993c1c9da83def5c30d83bdd0eb29b64` | Final 41-pass selection, including Hypothesis |
| Neighbour-radius quotes / cross-segment IDs / partial order context | 10 failed / 85 deselected; language_fields SHA `9b8279b2fdaa59293ee71361ada248eb2d072b443ca60ca0416f9af3968975f5`, ledger SHA `810e10fc0a3c0cf97b1793851c4e17ca3184240ee348559f1564d0e2c421eba3` | Current model-intent and binding/context tests in the 481-pass delta |
| Anchor labels collapsed distinct IDs | 3 failed / 3 passed; observation_audit SHA `57bff5ead48dcb2871e243047acef360f5a6b80e09a7faf619cc2eef5ce5e8ec` | 9-pass anchor delta; numeric and mixed-script names |
| Public schema accepted prose alphabet restrictions | 1 expected failure; planner schema SHA `7a8874c4d6788aa100497671993e85e1bbbf0906d025d9feb67f71c9717e0d80` | Generic-quote refusal test passes in 481-pass delta |

Current isolated mutants: restored `isprintable` killed (2 assertion failures),
contained-fragment preservation killed (1), query NFKC folding killed (1 failure / 4 passes).
Earlier numeric-name, compatibility-fold, substring-conflict, missing/durable coverage,
polarity-overlap and symbol-filter mutants were killed on their then-current targets.
Unchanged historical mutants are `not_run` for replay: no new target change justified it.
All mutation/red runs used scratch source trees through the limiter, never tracked source.

### Self-review and remaining integration

Inspected source/callers, schema failures, replay hashes, exact quote/provenance binding,
legacy trust downgrade, identity IDs, configuration refusal/profile hunks, protocol enums,
missing model fields and lifecycle. The owned sweep is recorded above with current
file:line symbols in the manifest. URL-host folding, BCP-47 syntax, JSON/XML scalar/token
parsing and explicit wire enums are protocol operations. `_query`'s bounded display label
is returned only with `supported=False`; it cannot become a retrieval fallback.

Outstanding owner work (do not hide it by restoring deleted APIs):

1. A1 merged contract/service/template/version/digest and its enhancer/edit/repair consumers;
   current callers fail at `merged_vlm_contract.py:488` with the removed
   `max_atomic_excerpt_units` argument. Keep one merged call; exact routed changes above.
2. Verification model noun transport in `generation_acceptance.py:880-886` and
   `visual_verifier.py:173-187`; the checked model noun is dropped. The tracked positive
   plumbing test intentionally continues to fail until its owner preserves the field.
3. Qualification `Trial.reading` in `count_qualification.py:435-449` has no model noun;
   accepted-alternative/agreement and count-qualified coordinator cases fail closed.
   Do not manufacture a reading from registered gold. The generated tests explicitly
   supply a model noun and expose the separate gold-derived reading at scoring time.
4. A1 mixed-script retrieval gate, the outside knowledge ingress normalizer, old WP13
   scorer/live and diagnostic deleted-API callers, Reader 2 / G9c contract composition,
   and `test_audit_plan_count`'s `_same_dependency` case need their assigned owners.
   A full failure index is reproducible from `report_index.py resume-contracts.txt`.

`not_run`: completion of the interrupted importer/config union (PM asked for targeted
deltas after timeout); an integrated green merged-golden run (outside migration pending);
live model/provider/network/paid/GPU/tokenizer/converter/quality/latency and platform CI
(prohibited or unavailable); full worktree suite (forbidden). V24 tokenizer measurements
and WP8 V09 qualifications remain historical, never evidence for V27/V10.
Affected general architecture/research-note integration is left to PM acceptance; current
owned prompt/contract docs distinguish historical behavior from the new contract.

### Cleanup and tool deviations

All foreground sessions started in this continuation have returned; no server, detached
child, provider/GPU job, or Git write was started. `cleanup_finished.py` verified absolute
containment and preflighted every entry against links/junctions, then removed 22 finished
snapshot/mutation/cache/new pytest directories. Small reports, runners and frozen
manifests remain. Legacy interrupted pytest directories and shared Hypothesis state remain
because the old-process metadata audit was denied; their ownership/liveness could not be
certified safely. Do not delete them or stop unknown processes from this handoff alone.

Read/Grep/Glob/Edit/Write and rg were unavailable; bounded scoped PowerShell reads/searches
and apply_patch were used. An earlier unscoped Git inspection emitted a denied
`.secrets/README.md` path warning; no secret content was read and later Git commands used
explicit pathspecs. Node REPL, a malformed computed-loop command, process metadata audit,
clock sleep, and Git branch-symbolic-ref query were rejected/denied and not retried via
another route. Branch metadata is user-supplied, not independently reconfirmed.

Narrow Ruff unused-noqa cleanup had removed valid suppressions in a previous phase; they
were restored and full configured lint passes. Prevention: do not combine RUF100 fixing
with a narrowed rule selection. Malformed patches were corrected, not permission denials
reworded. The old recorded PID 21900 was stopped once in a prior phase; no process was
stopped in this continuation. General process cleanup is not falsely certified complete.

## Handoff

- **Current status:** authorized A2 migration implemented; integration not accepted, with
  outside API/model-evidence dependencies and interrupted-union coverage explicitly open.
- **What was already done:** model-only consumers, NFC binding/properties, model
  completeness/atomicity/coverage, approved config/profile migration, v13/V27/V10 contracts,
  historical/current golden separation, red proofs, mutants and targeted validation above.
- **What the next agent must do:** PM routes the listed outside consumers, A1 refreshes the
  merged contract/goldens, then integration checks only those deltas and uncompleted coverage;
  review the per-key audit and 170-file manifest before acceptance.
- **What must not be repeated:** Step 0 stop, rule/width/word fallback, fake model fields,
  ignored obsolete keys, historical-evidence relabelling, A1 edits by A2, paid/GPU/network
  calls, full worktree suite, unchanged broad reruns, denied commands or unknown-process kills.

## Worker completion

- [x] Changes: authorized A2 implementation and profile/contract/test migrations are present;
  current manifest and exact For A1 instructions recorded, integration remains unaccepted.
- [x] Checks: actual passing and failing counts, exact Ruff output, type-check limitations,
  per-key Configuration audit, red proofs, mutants and not_run reasons recorded above.
- [x] Cleanup: 22 finished scratch directories removed after containment/link checks;
  current sessions ended, legacy scratch retained because old-process audit was denied.
- [x] Remaining: PM/A1 must resolve outside model-evidence/API consumers, finish incomplete
  coverage and acceptance; no claim of an integrated green pipeline, commit or push.

## Integration continuation (r3-int-a2, R-261)

PM authorizes integration fixes without another Step 0 stop. Routing groups are historical
leads, not current defects. Start from the integrated head; the 56-file A2 owner list runs
before edits. INT-C34-04/05/07 are included. Shared helper/test ownership follows routing.md;
cross-owner source is reported with an exact failing path rather than edited.

### Configuration impact

No operational/profile change is planned: retain existing provider, model, endpoint, device,
resource, concurrency, geometry, retry/deadline, storage and lifecycle configuration. Repair
only explicit evidence transport/validation or stale constructors after reproduction. Missing
model fields never receive a source/quote default. Any newly required evidence field is a
protocol contract change, recorded before its edit with refusal/transport tests; pins and
qualification stamps are reported to PM, never regenerated. No profile sweep is needed unless
an actual profile change becomes necessary.

### Research evidence

| Question | Primary evidence / status |
|---|---|
| What owns each current fix? | PM integration brief and read-only c34-integration/routing.md: A2 list has 56 disjoint test files; failing source-module owner controls source edits |
| What are the current failures? | Foreground baseline queued/running from the exact A2-tests.txt through absolute test_slot.py, two pytest workers; results pending |
| What do historical INT leads mean? | tasks/R3_AUDIT_FIX_C34_TASK.md:401-405 identifies noun transport, excerpt-as-negation fixture, required sam_max_candidates and partial settings doubles; each needs confirmation |
| Are prior settings/pins permission to restore fallback? | No. Approved model-only/exact-NFC invariant and PM integration brief explicitly prohibit compatibility arguments/defaults, prose-keyed tables and regenerated pins/stamps |

- Integration Step 1: read routing and skills, recalled settled records, inspected the four
  priority source locations, and started the exact owner baseline on current integrated bytes.
- Result: working source/test diff was empty before this integration task; runtime edits wait
  for reproduced failure classification. Prior A2 evidence remains historical and unsummed.

- Integration Step 2: baseline completed: 741 failed / 2650 passed in 329.09s across the exact
  56 owner files. Largest current roots are missing explicit model readings, sam_max_candidates,
  retired helper arguments and stale reader stamps. Priority ledger failure is a real seam:
  locally accepted legacy empty entity/global bindings mint dependent-only binding evidence.
- Result: fix that evidence discriminator without changing wire acceptance or semantic inference.
  INT-C34-04 transport change: VerificationCountReading gains a required nullable noun_quote
  field (explicit None means unknown, omission is refused), forwarded from the existing model
  reading and back into FieldCountReading. No quote/default, model call or config choice added.
  All production constructors are swept; outside visual_composition.py:925 is reported to PM.

### Integration findings (current, owner-bound)

| ID / class | Input / observed | Expected / next owner |
|---|---|---|
| INT-A2-X01 / C56 shared count double | Baseline 134 failures at count_qualification_doubles.py:239 plus four empty-entity cases: the request's checked reading has noun=None | Preserve explicit model noun evidence, never infer it from registered truth. count_qualification.py Trial.reading still manufactures numeric readings from gold and needs an evidence-bearing intent input design; adding a noun from case.entity is forbidden. Source/contract seam remains open while independent fixes proceed |
| INT-A2-X02 / outside count transport caller | visual_composition.py:925 constructs VerificationCountReading without the new required noun_quote | Its owner must forward reading.noun explicitly, including None for unknown; A2 does not edit this outside source module |
| INT-A2-X03 / reader stamp | test_reviewed_authorization_bindings baseline 32 failures end at reviewed_authorizations.py:2346, caused by model_text_contract.StoreTransferSetupError at :383, store_transfer_reader_policy_stale | PM must authorize/update the stale evidence; no stamp or pin regenerated, no guard weakened |
| INT-A2-X04 / API seam | test_relation_envelope::test_jobs_api_forwards_the_relation_attestation returns 500 correction_internal_error instead of 422; logged at correction_jobs_api.py:1614 | Reproduced, underlying source cause not yet confirmed. Do not weaken the assertion; investigate after constructor/stamp deltas |

- Integration Step 3: three SupportAssemblyRequest fixture builders now declare the same
  explicit test-owned sam_max_candidates=32 used by the canonical assembly fixture. Current
  construction delta: 295 passed / 8 failed. Removed retired measurement call arguments only
  from known A2 call shapes; schema-refusal fixtures and configuration pins are untouched.
- Result: INT-C34-05's old 99 tests passed but did not catch excerpt-as-negation fallback.
  Ten new ID-keyed model-declaration tests failed before the fixture fix; the replacement
  supplies explicit quote/negative-item positions. Count fixtures now migrate to structured
  participant IDs and a scoped, source-hash-bound test model registry; missing readings remain absent.

- Integration Step 4: count-first completed 275 passed / 31 failed / 6 collection errors;
  all 109 INT-C34-05 cases passed, including the ten red regressions. The collection errors
  were my mistaken target_quotes argument (actual EditProposal field is target_quote), corrected.
- Result: count-second completed 184 passed / 43 failed with no collection errors. Those counts
  are separate selections, not cumulative. Remaining roots include undeclared fixture readings,
  fixture totals/bindings, extra repair capability and an obsolete prompt-wording assertion.
  Updated merged fixtures now carry model coverage_complete; numeric fixture totals come from
  explicit structured test parameters. A new cross-segment command regression is queued.

Qualification design question remains pending: INT-C34-04 cannot be fixed by adding case.entity
to Trial.reading, because that property manufactures quantities from gold. A new explicit
intent-evidence claim contract or a PM-owned migration is needed; no provenance was invented.
The exact-owner baseline already satisfies the run-first requirement; do not repeat that broad run.
An unrestricted Git summary encountered a denied .secrets/README.md path; it was not retried.
Subsequent Git reads are scoped to explicit allowed source/tests/task paths.

- Integration Step 5: three additional source regressions reproduced before their fixes:
  cross-segment model command coverage (1 failed), and missing-noun fallback plus a folded
  spelling deleting an unbound preservation obligation (2 failed). See crosssegment-red and
  count-authority-red reports. Fixed the whole sibling class in count_removal: both concept
  consumers use model noun evidence, and preservation exclusions use declared entity IDs only.
- Result: deleted the now-unused NFKC/casefold helper; updated its misleading grammar docs.
  The order-check consumer now validates entity spans across the whole declared prompt, matching
  its existing model contract. Green replay is queued through the shared limiter. The historical
  requirement_runtime priority reduced to two partial-settings fixtures, now explicitly declaring
  requirement_planner=None; the source retains strict access to configured settings.

- Integration Step 6: count-third completed 206 passed / 7 failed; the full new source
  regression file passed after adding its explicit completed-check receipt. Corrected the
  remaining fixture ambiguities (extend the entity quote), participant declarations, uppercase
  noun quote, and the preservation assertion for a genuinely unbound plates obligation.
- Result: mandatory suites passed 270 tests (one warning); the only actual mypy invocation
  succeeded on all six changed source modules. An earlier scratch launcher named types.py
  shadowed the standard library before mypy started; it was renamed, not counted as a type run.
  Current focused count replay, five scratch mutants and a provider-schema regression are queued.
  Importer validation runs as bounded eight-file batches per changed module, never a full suite.

### Integration Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Provider/model/endpoint/device/dtype/resource/lifecycle choices | Unchanged existing RuntimeSettings sections; no service or backend added | Existing validators retained | No profile edited | test_config_key_effect: mandatory run passed; no changed operational key to override | configurable (unchanged) |
| Worker/batch/geometry/inference/retry/deadline/storage choices | Unchanged existing profile paths | No cap/default/config fallback introduced | No profile edited | Mandatory config/hash/depth suites: 270 passed | configurable (unchanged) |
| VerificationCountReading.noun_quote evidence | Required nullable model-evidence field, not a deployment choice | Missing field refused; null remains unknown; quote transported losslessly | Not a profile key | Four noun roundtrips plus missing-field refusal in test_a2_integration_seams; current green count-third | protocol-bound; 4096 matches the existing requirement-text wire bound |
| Legacy empty ENTITY/GLOBAL dependencies | Existing kind enum and binding-evidence discriminator | Independent kinds never mint dependent-only evidence | No profile key | Two legacy-empty-participant regressions, red before / green after | protocol-bound |
| Command coverage across source segments | Existing covered_by IDs and checked order spans/receipt | Declared entity spans accepted regardless of segment; completion receipt still required | No profile key | Cross-segment regression, red before / green after in count-third | protocol-bound |
| Count concept/preservation authority | Existing checked noun quotes and participant IDs | No noun fallback; no folded spelling can erase an unbound preservation obligation | No profile key | Missing-noun and unbound-CUPS regressions, red before / green after | protocol-bound |
| Synthetic model declarations, caps and harness budgets | Tests/scratch only; no runtime defaults added | Explicit readings by ID/source hash; missing records stay absent | Labelled CPU doubles, not live evidence | Count deltas; context refusal tests queued; 32 is the pre-existing canonical SAM fixture cap | test-only |
| Qualification intent provenance | Existing Trial.reading still gold-derived; no invented replacement | Missing noun currently cannot attest; a genuine intent-evidence contract remains necessary | Historical qualification labels untouched | INT-A2-X01 remains open; no stamp or digest regenerated | defect, explicitly unresolved |

### Integration source findings for other owners

- INT-A2-X05 (reasoned, regression queued): gemini_flash_lite_planner.py:372 replaces the
  provider schema's required list without coverage_complete. A v13 reply with that model
  declaration removed is therefore grammar-admissible in Gemini while the Qwen projection
  refuses it. Expected: every current provider requires coverage_complete; legacy local parsing
  may remain review-only. A1 owns this source; A2 adds the strict two-provider regression and
  does not edit the provider implementation or its pins.
- INT-C34-05 is a stale fixture defect, confirmed and fixed with explicit ID-keyed declarations;
  no production negation source defect was proven by that historical lead.

- Integration Step 7: all five scratch mutants were killed. The new disabled-field regression
  failed at planner_schema_diagnostics.py:221 before the fix: profile-disabled fields are locally
  valid in other modes, so attempting to classify them as a payload-model error raised ValueError.
- Result: requirement_planner now records their existing payload_validation refusal directly;
  both sibling refusal consumers were inspected (reviewed_ledger and prompt_enhancement already
  refuse without that classifier). Final-contract delta: 189 passed / 1 stale merged fixture failed.
  That fixture now declares coverage/atomicity/change_kind before its deliberately invalid flag.
  All seven changed source modules passed mypy once each (six-module run, then the newly changed
  planner alone). Count-observation fixtures now carry explicit nouns; numeric names and differing
  prose digits cannot veto complete model fields. Missing model readings still cannot attest.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Profile-disabled model fields reach review instead of crashing | Existing requirement_planner.language_fields.mode | Validator unchanged; profile mismatch records schema failure | No profile edited | New unrequested-fields regression: red before, green in final-contract-delta; required/off modes in the same runtime suite | protocol-bound: existing payload_validation category; False is internal rejection state, never a deployment default |

### Confirmed outside integration seams

- INT-A2-X04 is now reproduced to its root on a scratch copy: missing relation_attestation
  reaches candidate_coordinator.py:1614 and raises CandidateCoordinatorError
  (relation_candidate_attestation_required). correction_jobs_api.py:1611 catches ValueError but
  not that typed domain error; :1614 returns HTTP 500. Expected HTTP 422 for this invalid review.
  Minimal owner fix: translate that specific domain exception at the candidate-review boundary;
  do not catch arbitrary internal failures or weaken the assertion. Evidence: api-probe.txt and
  api-exception.txt. No outside source edited. The probe's report path initially used the wrong
  parent index; the owned report was immediately moved under .tmp/int-a2 and the scratch writer
  corrected. Prevention: pass a named scratch root, not a parent-depth guess.
- INT-A2-X05 is reproduced: provider-coverage has 1 passed (Qwen) / 1 failed (Gemini); missing
  coverage_complete is accepted by the Gemini projection. A1 must fix :372's required list.
- Importer sweep confirms vlm_diagnostic.py:1578 still passes the deleted measurement kwargs;
  52 cases fail there. A1 owns this source; remove the obsolete caller fields, never restore the
  API arguments or profile keys. Additional source/fixture roots and exact cases are indexed in
  .tmp/int-a2/importer-roots.json; no digest pin, qualification stamp or outside helper was changed.

Current Ruff evidence (before the late planner/fixture delta): exact format output
`30 files already formatted`; check output `All checks passed!`. Final delta formatting follows.
The role allowlist denied clock__curr_time; it was not retried or replaced with another clock tool.

- Integration Step 8 (PM resume after rc -9): the PM committed the tracked WIP; scoped
  source/tests/task diff is empty. Existing reports are intact, including final-fixture-delta
  (70 passed), explicit-relative-delta (258 passed / 17 failed) and generation-planner-fields-delta
  (46 passed / 4 failed). No process remains, per PM; no interrupted test is reported green.
- Result: legacy qualification total/relative regressions passed in explicit-relative-delta;
  SAM also refuses their missing model noun. Trial.reading still derives numbers from registered
  truth. The requested bound model noun has no supplier in the /3 claim schema; filling it from
  case.entity would manufacture intent evidence. An explicit intent-evidence contract decision
  remains pending. request_user_input_async was denied by the exact role allowlist; no retry.
  C56's revised count_qualification_doubles on r3-int-c56 is not in this checkout and is not redone.

### Resume Configuration impact

No new operational/profile values. Continue explicit evidence/caller migration inside the existing
model/provider/resource/lifecycle configuration. Do not promote gold quantities or entity labels
to a model reading, restore removed APIs, regenerate pins/stamps, or add quote defaults. The
qualification intent-evidence contract is unresolved; independent fixtures can be repaired.

- Integration Step 9: completed the owner-list static caller sweep (caller-sweep.json): no direct
  SupportAssemblyRequest without sam_max_candidates, fielded_ledger without tags, or
  VerificationCountReading without noun_quote remains in the 56 assigned test files. Imported
  C56/A1 helpers are tracked separately and are not edited here. INT-C34-07's three named shared
  assembly constructors are migrated; partial settings in the owned multipass wrapper explicitly
  declare requirement_planner=None (disabled), not a runtime fallback.
- Result: planner-carriers-delta 59 passed; planner-attribution-delta initially 109 passed / 3
  stale fixtures failed, then planner-protocol-delta 159 passed / 3 different schema consumers
  failed, with the attribution cases green. schema-clarification-delta then passed all 78 tests.
  planner-detail-delta 41 passed / 1 obsolete duplicate-conflict fixture failed; its exact delta
  passed. Generation identity/evidence delta passed 3 tests. These are CPU unit/mock-contract
  results, never live model evidence; no pins or stamps were rewritten.

- Integration Step 10: replaced lexical reader callbacks with explicit N1/N2 verdicts, supplied
  model participant IDs for the repeated-cat fixture, and removed the retired synonym-veto test
  assertion. Ordinal wire tests now provide explicit integers above the protocol bound instead
  of expecting code to parse prompt digits. Added numeric-name/mixed-script ordinal regressions.
- Result: placement-caller-delta 145 passed / 6 failed; placement-evidence-delta 153 passed / 4
  failed, including the unchanged schema pin. The final placement-wire-delta passed all 7 selected
  cases, including two model-integer refusals, two prose-digit non-veto cases, the reader case,
  and both legacy-ledger refusal paths. The v1 fixture strips v3 fields before testing the v1
  refusal, and verifies its intended upgrade path before registry admission.

Resume lesson: two patch drafts included an empty Update hunk and were refused as malformed
input. Both were corrected before execution. Compose patches only from real edits; inspect
external function signatures and fixture shape before building a multi-file patch.

- Integration Step 11: importer reproduction confirms a real count-scope defect, not a stale
  assertion: test_claude_count_attestation::test_a_row_shape_never_measured_makes_no_call[two_entities]
  completes instead of staying unverified. count_removal._bindings replaces two model-declared
  ENTITY participants with the single noun quote, bypassing downstream one-entity qualification.
- Planned fix: preserve participant cardinality/labels for multi-participant bindings; a single
  participant may carry the checked model noun for translation. This reads IDs/structured fields,
  not prose. No operational/config/contract key changes. Add a direct regression and replay the
  existing false-pass test; the previous property expectation that accepted narrowing is corrected.

- Integration Step 12: implemented the participant-cardinality fix in count_removal._bindings.
  Single-participant bindings may use the checked translated noun; multiple declared IDs retain
  their complete labels/cardinality. The direct regression failed before and passed after.
- Result: the existing Claude test now stays COMPLETED_UNVERIFIED and makes no counter call;
  its remaining diagnostic mismatch is INT-A2-X06 below. Replayed all 14 count_removal importers
  in two seven-file batches: 290 passed / 5 failed, then 387 passed / 26 failed. Subsequent DTO,
  edit-path and mint fixture deltas remove their stale failures; unrelated failures stay indexed.

- Integration Step 13: migrated the mint double to the actual annotated_model_ledger hook,
  explicit v3 atomic/coverage/participant/count declarations, and unique exact count/noun quotes.
  Readings persist through the ledger carrier; repeated "two" was correctly refused until the
  fixture supplied its full, unique "two cups" / "two plates" spans. No quote default was added.
- Result: final handoff-seams-delta passed all 18 tests (12 seams, 3 context, 3 mint). A final
  two-case delta also passed the previously stale negative-scope/coordinator records; the
  negative-scope runtime needs no additional change. The remaining-node index excludes them.

### Integration findings (resume delta)

- INT-A2-X06 (reproduced): count_removal.py:411 previously collapsed two declared participants
  to one noun. Input: the existing Claude `two_entities` row plus the direct structured-ID
  regression in test_a2_integration_seams. Observed before: automatic completion; expected:
  no single-entity qualification. Owned fix now preserves cardinality. Outside sibling:
  candidate_coordinator.py:1983 still calls counted_quotes on both IDs, then :1988 returns None
  because that narrowed tuple differs from the preserved binding. Current result is safely
  unverified but reports placement_final_count_required rather than count_route_row_unmeasured.
  Its owner must preserve the same structured scope; the exact reason-code assertion is retained.
- INT-A2-X07 (stale inventory; runtime defect not proven): the support inventory omitted
  sam_max_candidates, now explicitly listed as a caller budget. The same strict test next fails
  at test_reviewed_authorization_bindings.py:857 because _REFERENCE_FIELDS does not classify
  ReferenceBinding.store_transfer_proof. Existing destination-tamper cases cannot run past the
  stale reader-policy stamp (X03). Do not exempt this field or add an untested proof mutation;
  its owner must provide the proof-bearing fixture and classify/test its authorization binding.

### Completion report — integration checkpoint

**Current status:** BLOCKED; the integrated pipeline is not accepted. All 56 assigned files have
recorded whole-file coverage, followed by targeted repairs. The final index retains 210 last
recorded failing nodes across 23 owner files; this is not a fresh frozen-head run or a sum of all
importer failures. Pending C56 integration, qualification provenance, outside seams and immutable
pins/stamps prevent a green claim. See ../.tmp/int-a2/final-remaining.json and final-remaining.md.

| Root cause | Classification | Files / fix or disposition | Tests after |
|---|---|---|---|
| Empty legacy dependencies minted dependent-only binding evidence | Source defect, fixed | requirement_ledger.py; independent ENTITY/GLOBAL stay independent | Two red proofs; final seams green |
| Cross-segment command declarations rejected despite checked receipt | Source defect, fixed | requirement_ledger.py, fold_order_types.py; execute explicit IDs across segments | Red proof; final seams green |
| Required noun lost through count DTOs | Source defect, fixed in owned callers | visual_verifier.py, generation_acceptance.py, count_qualification.py trial_request transport | Four roundtrips and missing-field refusal green; visual_composition remains X02 |
| Missing noun/prose folding bought count or preservation authority | Source defect, fixed | count_removal.py; require model noun, exclude preservation only by declared IDs | Missing-noun/unbound-CUPS red proofs; focused count suites green |
| Multiple participants collapsed to one noun | Source defect, owned part fixed | count_removal.py; preserve multi-ID scope | Direct red proof green; existing Claude test unverified, remaining X06 diagnostic |
| Disabled model fields sent to an inapplicable schema classifier | Source defect, fixed | requirement_planner.py; record existing payload_validation refusal directly | Red proof; final-contract delta and runtime refusal green |
| Constructors, removed APIs and old planner fixtures | Stale fixtures, migrated where owned | Explicit caps, tags, readings, participant IDs, v13/V27 coverage/atomic declarations; authored model excerpts replace prose splitting | Planner carriers 59 passed; schema/clarification 78 passed; placement wire 7 passed; final seams 18 passed |
| Mint double patched a retired hook / omitted count quote | Stale fixture, fixed | test_mint_two_route.py current hook, explicit declarations and unique spans | All three mint cases green in final seams |
| /3 Trial.reading derives quantities from gold with noun=None | Contract/source seam, unresolved X01 | Genuine model intent evidence has no supplier in current claim schema; never insert case.entity as fabricated evidence | Two total/relative legacy-gold refusal regressions green, including SAM refusal |
| Shared C56 helper absent on this branch | Pending integration | count_qualification_doubles.py not redone, per PM; 104 indexed failures terminate there, further count consumers depend on the same seam | Existing failing evidence retained; post-integration replay not_run |
| Source callers outside ownership | Defects/seams X02/X04/X05/X06 | visual_composition noun transport; API typed-domain-error translation; Gemini coverage_complete; coordinator participant scope | Reproduced inputs and unchanged assertions retained |
| Reader evidence and immutable bytes | Stale stamps / unresolved pins | X03; see pin inventory below | Refusals retained; no evidence rewritten |
| Support/reference inventory | Stale inventory, partially migrated X07 | sam_max_candidates explicit; store_transfer_proof still requires classification/tamper fixture | 1 passed / 1 failed in inventory-caller-delta |

**Research evidence:** installed/project source, not network or live-model evidence. The earlier
integration research table remains applicable. This delta traced count_removal._bindings through
candidate_coordinator._count_binding and qualified readers, inspected the exact required DTO in
visual_composition.py:925, and inspected reviewed_ledger.model_negative_scope before clearing its
old failing record. Runtime semantics use structured declarations/IDs only; diagnostic scripts
parse pytest metadata, not user intent. No new library, provider, model or service was introduced.

### Final integration Configuration audit (delta)

The row-by-row Integration Configuration audit above remains the inventory for the seven changed
source modules. No committed profile or config.py changed in this integration continuation.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Count participant cardinality | Existing model depends_on IDs; no operational key | A noun cannot narrow multiple participants into a single qualified row | No profile key | Direct multi-entity regression red then green; singleton translation and missing reading tested in importer delta | protocol-bound: cardinality 1 denotes one declared entity, not a deployment limit |
| Bound noun and legacy gold labels | Existing required nullable noun_quote field | Missing/null remains unverified; Trial gold cannot attest | No new profile key | Total/relative legacy-gold refusal tests; noun DTO roundtrips; missing-field refusal | protocol-bound; unresolved provenance supplier is defect X01 |
| Model/provider/endpoint/device/dtype/resources/lifecycle | Existing RuntimeSettings, unchanged | Existing validation unchanged; no service added | Profiles unchanged | test_config_key_effect and the mandatory hash/depth suites: 270 passed | configurable, unchanged |
| Worker/batch/geometry/inference/retry/deadline/storage choices | Existing settings, unchanged | No runtime default/cap/fallback introduced | Profiles unchanged | Mandatory suites above; original override/refusal tests retained | configurable, unchanged |
| SAM fixture budget / planner mode / authored count values | Test-only explicit inputs; canonical SAM cap 32 | Callers supply fields; strict inventories still reject unknown fields | Labelled CPU doubles only | Mint/caller deltas and unknown-inventory refusal; proof inventory remains X07 | test-only |

### Final checks and red-proof evidence

All pytest/mutants/probes used the canonical absolute test_slot.py limiter, foreground, no more
than two workers. No full suite or broad union was run. Complete argv/counts are retained in each
named .tmp/int-a2/*.json report and the runner scripts; original large raw logs are losslessly
archived in raw-reports.zip (SHA-256 inventory: cleanup.json).

Command convention: P = D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe;
L = D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/test_slot.py;
W = this worktree. Each named check used `P -B L -- P -B W/.tmp/int-a2/run_checks.py <name>
<recorded args>`; the runner asserts import origin, sets PYTHONNOUSERSITE/PYTHONDONTWRITEBYTECODE,
absolute worktree PYTHONPATH/pytest pythonpath, TEMP/TMP/basetemp and Hypothesis storage, and
unsets ANTHROPIC_BASE_URL. Evidence classes: unit/mock_contract; no live inference or quality claim.

- Mandatory suites: 270 passed, 1 warning (mandatory.json). Final source-dependent importer
  batches: scope-importers-0 290 passed / 5 failed; scope-importers-1 387 passed / 26 failed.
  Later exact deltas clear the DTO/edit-path/mint fixture failures without rerunning unrelated cases.
- Final command selection: handoff-seams-delta runs test_a2_integration_seams.py,
  test_count_model_context.py and test_mint_two_route.py with -n 2: 18 passed.
  final-stale-roots-delta runs the exact relation negative-scope and automatic-coordinator nodes:
  2 passed. inventory-caller-delta selects exact_inventory or cross_artifact_inventory: 1 passed /
  1 failed, X07. No assertion was weakened and no new skip/xfail was introduced.
- Red proofs retained: seams-red (7 failures); crosssegment-red (1); count-authority-red (2);
  field-refusal-red (1); multi-scope-red (1); the ten INT-C34-05 explicit-negation cases failed
  before fixture migration and then passed. Final corresponding source regressions are green.
  Sol exact-input and NFC property evidence from the initial approved fix remains earlier here.
- Mutants: initial five (nondependent binding, segment veto, lost noun, preservation erasure,
  missing-noun pass) all killed; after the new count-scope source delta, three additional mutants
  (scope_erased, scope_tail_only, scope_labels_aliased) all killed. Each used a scratch tree and
  focused tests via the limiter; no old mutant replay. Evidence: mutants.json, scope-mutants.json.
- Ruff on the 56 changed Python files: check output exactly `All checks passed!`; format --check
  output exactly `56 files already formatted`. A subsequent test-only inventory delta passed
  separately: `All checks passed!` and exact format output `1 file already formatted`.
- Mypy ran once per changed source set: six original modules, then requirement_planner, then
  count_removal after its new scope fix. All passed; exact outputs in mypy.txt, mypy-planner.txt,
  mypy-scope.txt. The final count delta reports `Success: no issues found in 1 source file` plus
  the existing unused surya.* section note. Scoped git diff --check passed before report append.

### Pins and outside consumers for PM

- No digest pin, qualification stamp or historical evidence was regenerated. The three additional
  digest/golden batches ran: import-pins-00 620 passed / 60 failed / 2 existing skips;
  import-pins-01 312 passed / 57 failed; import-pins-02 154 passed. The last batch includes
  test_requirement_pins and test_runtime_pins. Exact node IDs/arguments remain in their JSON.
- The 60 failures in test_auto_reference_off_golden.py compare profile fingerprints from the
  integrated audit migrations. PM must review the final profile bytes and expected pins together.
- Immutable mismatches retained: test_editor_placed_plan.py:401 schema hash;
  test_relation_envelope.py:1620 legacy authorization hash; test_reviewed_authorizations.py:234
  legacy bytes. These need investigation/explicit PM disposition, not blind re-pinning.
  Store-reader policy stale refusals remain at model_text_contract.py:383 and
  reviewed_authorizations.py:2346; only explicit approved requalification can replace evidence.
- The merged batch's 57 failures are not all pins: 50 come from outside edit_model_check_support.py:90
  passing deleted max_atomic_excerpt_units; the remainder include cap/enhancer/reference seams
  and a merged-vlm-v3/v4 mismatch. Detailed roots: import-pins-01-groups.json.
- Other importer roots remain in importer-roots.json (including vlm_diagnostic.py:1578's 52
  deleted-argument failures and scripts/r3_a0/fold_risks_live.py:706's old measurement settings).
  Never restore the removed APIs/keys to accommodate these callers.

### For A1 — integration additions (original v13/V27 request remains above)

1. gemini_flash_lite_planner.py:372: require coverage_complete in the manually projected schema;
   Qwen refuses a missing declaration while Gemini currently accepts it (provider-coverage).
2. vlm_diagnostic.py:1578/1921 and planner_stage's signature: remove the three retired measurement
   arguments/settings, retaining explicit model atomicity/coverage. Outside test helper
   edit_model_check_support.py:90 has the same deleted-API shape.
3. Route to the appropriate owner: visual_composition.py:925 must forward noun_quote=reading.noun;
   candidate_coordinator.py:1983 must preserve multi-ID participant cardinality (X06);
   correction_jobs_api.py:1611 must translate the specific CandidateCoordinatorError (X04).
   No merged call, template/version/digest or other outside source was edited by A2.

### not_run and cleanup

- Earlier interrupted broad run: not_run to completion, stopped at turn limit; never reported green.
- Post-C56 integration, post-owner source fixes, approved qualification redesign and stamp/pin
  requalification: not_run, changes/authorization are not present in this checkout.
- Config-profile sweep for this integration delta: not_run, no committed config/profile changed;
  initial migration's per-key audit and its prior configuration evidence remain above.
- Full suite, paid/network/GPU/live model calls: not_run, prohibited. Repeated broad baseline,
  unchanged-byte checks/mutants and OS-wide process inspection: not_run, redundant or denied.
- Every started foreground test/static/mutation command has returned; no server or detached child
  was started. No Git writes. PM's WIP commit preceded this continuation; new edits remain local.
- Cleanup verified: 82 safe owned directories removed (about 481 MB); 9 large raw reports archived
  with hashes verified. Four junction-bearing test trees retained wholesale without following
  their links: pytest-baseline, pytest-final-contract-delta, pytest-final-fixture-delta and
  pytest-import-requirement_ledger-11. Exact containment/link evidence: cleanup.json. Earlier
  .tmp/a2 evidence and other owners' scratch were not touched. The closing cleanup delta removed
  the final small test directory; cumulative cleanup.json and hash verification confirm this.

### Handoff

**Current status:** BLOCKED on the named integration dependencies; owned source fixes and explicit
fixture migrations are reviewable, with failing evidence preserved.
**What was already done:** fixed source classes and caller shapes above; 56-file owner run-first
coverage, bounded importer/digest batches, mandatory 270 tests, final 18-test seam batch, three new
scope mutants killed, final Ruff/mypy evidence, and row-by-row configuration audit are recorded.
**What the next agent must do:** integrate C56's existing helper; decide the genuine model intent
contract for qualification; route X02/X04/X05/X06 and X07; investigate/approve stamps/pins; replay
only affected deltas, then perform PM acceptance. No current integrated-green claim is available.
**What must not be repeated:** gold-to-model evidence fabrication, prose/numeral/script fallback,
quote defaults, restored APIs, assertion weakening, pin regeneration, broad union/full-suite runs,
or retries of denied tools. request_user_input_async was rejected by the exact role allowlist;
the qualification question was not delivered or answered. No permission is implied by elapsed time.

## Worker completion

- [x] **Changes:** owned source/cardinality and fixture migrations are complete for the independent
  work described above; outside seams, qualification provenance and inventory proof remain explicit.
- [x] **Checks:** passing and failing counts, exact Ruff output, mypy, red proofs, mutants and
  not_run reasons are recorded; no acceptance or live-model claim.
- [x] **Cleanup:** safe owned caches/test trees removed, raw evidence hash-verified, linked trees
  retained; no started foreground command remains and no service was launched.
- [x] **Remaining:** PM/owners must resolve X01–X07 as listed, integrate existing C56 work and
  adjudicate immutable evidence before the pipeline can be accepted.
