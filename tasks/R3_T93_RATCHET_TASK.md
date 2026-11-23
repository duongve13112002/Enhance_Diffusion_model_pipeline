# R3 T93-RATCHET: inventory drift clusters C05, C10, C13, C17, C25, C26

Template: [AGENT_TASK_TEMPLATE.md](AGENT_TASK_TEMPLATE.md). Triage: [R3_CI_TRIAGE_93_TASK.md](R3_CI_TRIAGE_93_TASK.md).

## Brief header (decision 336)

- **Goal:** each of the six ratchet tests passes because every scanned site is honestly classified (or removed as a real defect), never because a scanner was narrowed or a count raised blindly.
- **Done check:** Step 0 with per-cluster counts (unregistered, dead, changed), the cause of the drift and a classification plan; after approval, the six nodes pass with the registry diff explained per row class.
- **Scope:** Step 0 writes only this file and `.tmp/`.
- **Run limit:** CPU only; no GPU, network or provider call.
- **Trivial:** no.

## Task brief

- **Task name:** T93-RATCHET
- **Responsible role:** Codex implementer (R-261)
- **Current status:** REVIEWING (chunk 1, R-261)
- **What was already done:** CI 45090845753 (e911f4d2) still fails these nodes on both OS: `test_config_hidden_defaults.py` x3 (C05), `test_ceiling_compare_ratchet.py` x2 (C10), `test_le_cap_ratchet.py` x2 (C13), `test_bound_scope_ratchet.py` x1 (C17), `test_language_table_ratchet.py` x2 (C25, C26).
- **Expected output:** Step 0, then STOP.
- **Constraints and security cautions:** see the brief Limits.
- **What must not be repeated:** the triage analysis in `R3_CI_TRIAGE_93_TASK.md` (reuse it).
- **Ignored evidence paths:** root `.tmp/ci-logs/` (CI job logs).

### Research required before code

None for external APIs; the scanners and registries are project-owned.

### Configuration impact

None for Step 0. The census reads existing scanner inputs and inventories. It changes no schema, profile, runtime value, deployment resource or lifecycle. The follow-up must audit each confirmed deployment choice before changing runtime code, with required field, profile source, override, refusal and evidence binding.

## Step 0

### Unknowns and questions

1. **Which hits change a deployment choice?** Resolve each limit to its declaration and consumer, and check the versioned contract or profile before classifying it. Report confirmed defects with source lines. Configuration migration needs its own explicit scope and audit.
2. **How should the registries represent additional safe forms?** Keep the full scan. Propose exact, content-bound `test-only` comparison rows and a validated-profile pass-through disposition for bound calls, subject to PM approval of the witness requirements below.
3. **Which revision introduced the remaining count-only drift?** Attribute the scanner widening to the recorded audit work. Ask the PM to attach the introducing parent diff for C26 and the late C10/C13 additions during implementation. The current schema and both baseline failures are available, and Git history is outside this assignment's permissions.

### Measured baseline and cause

The project interpreter was Python 3.12.10 and loaded `image_correction` from this worktree's `src`. The census omitted only the brief-identified untracked `tests/unit/test_zz_measure_659.py` from input enumeration to match CI, using the repository scanners and leaving that file unopened. Commit identity is supplied by the assignment and corroborated by the CI checkout logs. Row counts below use the identifiers employed by each gate.

| Cluster | Scanned / registered | Missing / dead / changed | Cause and evidence |
| --- | ---: | ---: | --- |
| C05 | 140 / 108 | 47 / 15 / 1 | P5-08 (C5/C6, decisions 628–633) widened the source scope at `tests/support/runtime_scan_scope.py:26–38`, consumed by `config_default_scan.py:292–301`. This pulls test helpers and operational tooling into the earlier G9b field scan. `config_default_scan.py:223–250` also recognizes script CLI defaults and literal timing. The older default expression at registry line 125 lacks the explicit deny fields now supplied by `src/image_correction/config.py:11185–11197`. The triage records `6eecd877` as later input churn and `b88a2b6f` as a separate allowlist change. CI Windows job `137419798468` lines 941–951. |
| C10 | 1,602 / 871 | 782 / 51 / 10 named replacement pairs | G9b introduced folded named constants and shifts (`R3_LANG_MODEL_FIRST_TASK.md:1654`). The C5/C6 scope exposes tests/tools plus more definitions of the same constant name. `ceiling_compare_scan.py:126–133,175–215` folds package-wide values and scans multi-argument `min`/`max`. E.g. `b3_cluster_smoke.py:131,1995` still uses 16,777,216, while the emitted key changed from `MAX_RESPONSE_BYTES=16777216` to `MAX_RESPONSE_BYTES=262144\|16777216`. The 10 replacement pairs are already included in missing/dead, and all 51 dead records remain separately accountable. Current CI `137419798682:25386–25392` and `137419798862:929–935` agree. Earlier `f77dbde1` triage measured 778 missing. The exact four added site identities between those commits are unmeasured. |
| C13 | 1,349 / 310 | 1,039 / 0 / 0 | Decision 457's original A0 scanned `le=` and explicitly excluded `max_length` (`R3_CONFIG_CLEANUP_TASK.md:160`). P5-11 added `max_length`, `max_bytes`, `max_items`, `high`, `low` (`R3_AUDIT_FIX_C56_TASK.md:231`, `le_cap_scan.py:21–55`); `:73–77` still restricts this particular gate to the runtime package. `audit_plan.py:215–216` shows pre-existing shapes now captured. CI `137419798862:937–943` agrees. Earlier triage measured 1,346 scanned and 1,036 missing. The exact three additional sites between those commits are unmeasured. |
| C17 | 410 / 112 | 298 / 0 / 0 same-key content changes | P5-08 and P5-11 added non-runtime operator/test/tool scans and numeric `add_argument(default=...)` (`bound_scan.py:97–114,152–174`). The old key `scripts-cap` now includes files outside `scripts/`. Script reads at `scripts/qwen21_condition_size_compare.py:163,166` are picked up via `max_bytes`. This registry stores key/class/reason. A bound expression change is an add/drop, since it is part of the key. CI `137419798862:925–927`. |
| C25 | 2,267 / 978 | 1,319 / 30 / 2 shrinks | P5-08 scope plus `language_table_scan.py:67–92,110–115` discovers short literal collections from the first alphabetic entry, including fixtures. Missing: 1,117 under `tests`, 197 under `tools` (67 under workflow tests), and 5 under `src`. Dead: 20 script rows and 10 runtime rows. Changed counts apart from C26: `scripts/retrieval_eval/window_stage.py::__all__` 8→7 and `src/image_correction/language_fields.py::_REFUSED_CATEGORIES` 5→3. `tests/unit/test_stale_evidence_638.py:26` is a representative addition, and triage C25 documents later input changes from `6eecd877` and the separate literal-table changes `75da5752`/`b88a2b6f`. CI `137419798468:983–7587` confirms the missing-key failure. |
| C26 | same census as C25 | 0 / 0 / 1 growth | Registry `tests/fixtures/language_table_registry.json:1922–1927` holds `7` for an existing `protocol-bound` schema row. `config.py:9635–9651` has 12 optional memberships across 3 roles. The token rule at `language_table_scan.py:30–43` counts 7 alphabetic inner occurrences and 3 role labels, giving `10`. The count was already stale in the earlier triage (`R3_CI_TRIAGE_93_TASK.md:44`) and in `R3_CI_FIX_C10_TASK.md:154–156`. Current CI `137419798468:7589–7591`. The registry lacks a member snapshot, so the historical identities and introducing commit for the three counted additions are unmeasured. |

P5-08 and P5-11 are recorded at `tasks/R3_AUDIT_FIX_C56_TASK.md:228,231`. Decision 660 (`tasks/DECISIONS_INDEX.md:186`, `e53e55b7`) changed the separate literal-table gate. Its scope decision does not authorize narrowing these scanners. Earlier triage (`f77dbde1`) is a prior baseline, and CI `45090845753` is the current comparator.

C17's missing rows break down into 266 `max_bytes`, 5 `max_length`, 11 `low`, 3 `high` and 13 numeric defaults. By input area, 260 are under tests, 26 under scripts, 9 under tools and 3 under the runtime package. These are candidate shapes, with authority and class still to be read per site.

### Source-verified samples

Each entry below is a changed-inventory site. C26 has one registered row with growth, so its 10 entries are the contributing source occurrences of that row. Paths beginning `src` are relative to the worktree.

| Cluster | Source | Class and reason |
| --- | --- | --- |
| C05 | `tests/support/config_default_scan.py:33` | `test-only`. `DEFAULT_NAME` is the scanner's AST identifier pattern. |
| C05 | `tests/support/config_effect_allowlist.py:59` | `test-only`. Default owner label for config-effect findings. |
| C05 | `tests/support/config_effect_allowlist.py:60` | `test-only`. Builds the findings label from that owner and the marker prefix. |
| C05 | `tests/support/images_edit_mocks.py:174` | `test-only`. The labelled transport double starts without an injected fault. |
| C05 | `tests/support/merged_vlm_double.py:48` | `test-only`. Fixture response mode after the scripted cases are exhausted. |
| C05 | `tests/support/merged_vlm_double.py:49` | `test-only`. Selects the fixture's malformed-response shape. |
| C05 | `tests/unit/test_edit_batching_config.py:40` | `test-only`. Fixture maximum 5 exercises batching configuration. |
| C05 | `tests/unit/test_edit_rewrite_compilers.py:291` | `test-only`. Explicit fixture codepoint ranges drive compiler assertions. |
| C05 | `tools/agent-workflow/cli_binary.py:49,488–492` | `protocol-bound`. The adapter's `default` token delegates home lookup to the CLI and its loader accepts that token. |
| C05 | `tools/agent-workflow/codex_backend.py:55,322,523` | `protocol-bound` at the declaration. Explicit `default` token in the home setting, with a path accepted by the same consumer. Inspect the separate doctor path at `:874` before approving its operational behavior. |
| C10 | `src/image_correction/b3_cluster_smoke.py:131,1995–1996` | `protocol-bound`. Wire evidence envelope and source reads use the local 16 MiB bound. The other value in the global key needs independent provenance. |
| C10 | `src/image_correction/count_qualification.py:197,1645` | `protocol-bound`. The report writer and reader (`:1624`) share a 64 MiB report envelope. |
| C10 | `src/image_correction/flux2_private_http.py:140,2469` | `protocol-bound`. The 4 MiB private evidence record limit applies at production and readback (`:2508`). |
| C10 | `src/image_correction/images_edit_qualification.py:155,4373` | `protocol-bound`. Uses the imported report bound at write time. Review the import, since the scan includes other definitions of that name. |
| C10 | `src/image_correction/followup_edit_plan.py:34,257–260` | `protocol-bound`. Bounded read and overflow refusal for a follow-up image artifact in the replay format. |
| C10 | `src/image_correction/followup_edit_plan.py:32,171` | `protocol-bound`. Follow-up plan parser bounds the prompt field of the versioned record. |
| C10 | `tests/unit/test_config_key_effect.py:34,174` | `test-only`. Minimum 1,000 visited keys is a coverage guard on the test analysis. |
| C10 | `tests/unit/test_config_hidden_defaults.py:27,91` | `test-only`. Registry reason text assertion. |
| C10 | `tests/unit/test_json_depth.py:577` | `test-only`. Three added items are the test assertion's budget. |
| C10 | `tests/unit/test_language_table_ratchet.py:73` | `test-only`. Registry reason text assertion for the language gate. |
| C13 | `src/image_correction/audit_plan.py:215` | `protocol-bound`. `BoundedText` is the short audit wire field, 2,048 characters at `:33`. |
| C13 | `src/image_correction/audit_plan.py:216` | `protocol-bound`. `LongText` is the separate 4,096-character audit field at `:34`. |
| C13 | `src/image_correction/audit_plan.py:254` | `protocol-bound`. Requirement dependency IDs are a bounded collection in the same audit record. |
| C13 | `src/image_correction/audit_plan.py:339` | `protocol-bound`. Region target IDs use the plan's 512-item wire bound (`:32`). |
| C13 | `src/image_correction/audit_plan.py:340` | `protocol-bound`. The audit record validates the optional SAM text field at 256 characters. |
| C13 | `src/image_correction/audit_plan.py:355` | `protocol-bound`. Count region quote tuple uses the plan item cap, with separate absence handling. |
| C13 | `src/image_correction/audit_plan.py:602` | `protocol-bound`. Bounds the top-level requirement array of the versioned audit plan (`:600`). |
| C13 | `src/image_correction/audit_plan.py:603` | `protocol-bound`. Bounds the entity registry used by plan references. |
| C13 | `src/image_correction/audit_plan.py:606` | `protocol-bound`. Bounds the edits transmitted in one audit plan. |
| C13 | `src/image_correction/config.py:2475–2485` | `defect`. `gemini.approved_models` is a deployment-selected list. The validator already checks membership in the reviewed catalog and uniqueness. The independent 64-entry cap has no stated provider or record limit here. Current reachability of 65 distinct reviewed models is unmeasured. |
| C17 | `scripts/qwen21_condition_size_compare.py:163` | `configurable` pass-through. Uses the selected, validated editor image-byte setting. |
| C17 | `scripts/qwen21_condition_size_compare.py:166–169` | `configurable` pass-through with `protocol-bound` conversion. UTF-8 can use four bytes per code point. After the bounded byte read, the supplied profile character limit still governs the decoded prompt. |
| C17 | `scripts/r3_e2e/generate_count_sets.py:124,229,239–243` | `protocol-bound`. Two defined `Kind` options and uniqueness make two the collection's domain maximum. |
| C17 | `scripts/r3_e2e/licence_model.py:59,243` | `configurable` pass-through. The bounded input consumer uses the positive operator profile value supplied by the transport config. |
| C17 | `scripts/r3_e2e/run_generation_e2e.py:372` | `protocol-bound`. An explicit Images Generations count is a positive quantity. Omission remains a distinct value. |
| C17 | `scripts/r3_e2e/run_generation_e2e.py:374` (`low=0`) | `protocol-bound`. Seed field in the plan format is nonnegative. |
| C17 | `scripts/r3_e2e/run_generation_e2e.py:127,374` (`high=MAX_SEED`) | `protocol-bound` candidate. The parser uses the signed 32-bit seed representation limit. Retain only with a matched consumer/schema witness for this plan dialect. |
| C17 | `src/image_correction/vast_host.py:3781,4573` | `protocol-bound`. Zero denotes an absent listen-port override and the consumer uses the configured port in that case. |
| C17 | `src/image_correction/vast_host.py:3782,4574` | `protocol-bound`. Zero denotes an absent upstream-port override and the consumer uses the configured upstream port in that case. |
| C17 | `scripts/generation_batch_measure.py:149,186,209` | `defect`. Source supplies concurrency 1 when the caller omits `--parallel`. It is the chosen workload passed into the actual measurement and otherwise can vary up to the configured concurrent-request capacity. |
| C25 | `tests/unit/test_stale_evidence_638.py:26` | `test-only`. Declares expected keys of a stale-evidence fixture row. |
| C25 | `tests/unit/test_placement_verification_coordinator.py:49` | `test-only`. Constructs the fixture's listed independent verifier. |
| C25 | `tests/unit/test_r3_audit_nonhook.py:357` | `test-only`. Example hook payload used by the workflow audit test. |
| C25 | `tests/unit/test_route_a_config.py:279` | `test-only`. Local planner values used to build parametrized profile inputs. |
| C25 | `tests/unit/test_lmf1_set.py:34` | `test-only`. Benchmark coverage assertion over named language slices. |
| C25 | `tests/unit/test_count_qualification.py:1056` | `test-only`. Concrete test route descriptors for count qualification. |
| C25 | `tests/unit/test_count_relative.py:362` | `test-only`. Stored plan fixture for relative count. |
| C25 | `tests/unit/test_pcr2_measure.py:97` | `test-only`. Run-439 block fixture for the measurement contract. |
| C25 | `tests/unit/test_gemini_edit_gate.py:81` | `test-only`. Enumerates fixture surfaces for rejection of old settings. |
| C25 | `tests/unit/test_evidence_hash_scopes.py:172` | `test-only`. Expected module set for evidence-scope assertions. |
| C25 | `src/image_correction/claude_arm_manifest.py:65,200` | `protocol-bound`. Named SAM manifest schema admits edit tuples for that wire format. Budget and grant authority require a separate proof when reviewing the consumer. |
| C25 | `src/image_correction/qwen_smoke.py:803,812` | `protocol-bound`. Process state codes used by the `/proc` reader. |
| C25 | `src/image_correction/wp8_residency.py:43,447` | `protocol-bound` for each of `ResidencyPhase` and `__all__`. Code-owned WP8 state variants and Python module exports. |
| C25 | `src/image_correction/wp8_residency.py:45,394` | `protocol-bound` candidate. Phase traversal follows the staged WP8 workflow. Review whether any phase membership consumes a profile choice before approving this row. |
| C26 | `src/image_correction/config.py:9637,9642,9643,9646` | Four `protocol-bound` hits. Role `correction` plus its `claude`, `gemini`, and `qualification` subsection names. |
| C26 | `src/image_correction/config.py:9650` | Three `protocol-bound` hits. Role `editor` plus `gemini` and `qualification`. |
| C26 | `src/image_correction/config.py:9651` | Three `protocol-bound` hits. Role `knowledge` plus `claude` and `policy`. The five underscored correction subsection names are also part of the schema witness even though they do not enter the lexical count. |

The changed C05 `RuntimeSettings.policy` row needs a dedicated boundary witness. The correction standalone loader requires an explicit `policy` (`config.py:9621–9630,12968–12970`), while the shown default (`:11185–11197`) denies cloud, pose, layout, global and partial edits. Confirm all applicable full-profile and optional knowledge-profile uses, and the serialization identity, before carrying forward the row's class.

### Plan and finish line

1. Freeze the five scanner outputs at the implementation head and reconcile each exact row identity. Keep occurrence counts for C10 and ordinals for C13/C17. Bind every accepted classification to a source expression and location, then record the governing contract, resolved constant or profile path. Use an AST/source witness for C25/C26 so changed membership with equal count still needs review. Treat the ten C10 named replacements as paired records while preserving every add and removal.
2. Estimated review ledger from this baseline: C05 63 dispositions, C10 833 multiset edits, C13 1,039, C17 298, C25 1,351 including both decreases, C26 1 growth plus a 12-membership schema witness. Total 3,585 reconciliation entries before source migrations and cross-inventory deduplication. Counts are workload, and the number of safe additions is unmeasured. Resolve deleted sites and pure key renames against source before dropping old rows.
3. Use semi-automatic extraction for AST identities, normalized expression hashes, repeated occurrence matching, diff generation and rendering. Prefill a class only when an unchanged reviewed expression and resolved dependency have identical authority, or when syntax plus the bound consumer proves an exact domain, such as a two-member wire enum with unique entries. Names such as `MAX_REPORT_BYTES` and `max_length` alone are insufficient, as are test directory names. The 1,117 test plus 67 workflow-test language candidates can be queued for review by import/use context. Read the producer, consumer and governing contract per ambiguous row, including 130 non-test-path tool language candidates, all five runtime language candidates, dynamic expressions, named collisions, defaults and potential semantic tables. A human or model reviews those contexts. No agreed automatic coverage rate or estimated reviewer hours is available.
4. Propose a test-only comparison class with exact fixture/tool ownership and an enforced class/reason rule. For C17, the existing no-configurable-row gate at `test_bound_scope_ratchet.py:94–98` calls for an explicit reviewed distinction between a source-picked limit and a wire/storage call forwarding a validated profile value. Require positive consumer/binding proof and an invalid/missing profile witness for the latter. Keep all defect ceilings and language ceilings at zero. Route the confirmed defects by owner: `src/image_correction/config.py:2475` (Gemini approved-model list cap) and `scripts/generation_batch_measure.py:209` (omitted concurrency becomes one). Runtime changes require approval and the configuration gate. These are findings from the sample, with the remaining defect count unmeasured.
5. Regenerate both generated inventory tables from their reviewed JSON. For C26, pin and test the exact role-to-section mapping, allowed and refused sections on real standalone validation, and unchanged absence behavior. Check all six clusters green individually, scanner unit/class-sweep suites, profile validation, config key effects, evidence hash scopes, JSON depth, digest pins and changed-module importers. Prove accepted rows notice moved same-count content and out-of-date bounds with focused scratch mutants. Success requires a full source-to-registry reconciliation, zero unclassified/dead/content mismatches, zero added defect allowances and each runtime change backed by override and refusal tests. Record pre-existing digest reds separately and require a byte-exact witness for any authorized re-pin (648).

## Completion report

### Chunk 1 (approved scope, R-261)

- Reviewed C05, C17 and C26 in sequence. Static inventory input generation used the Step 0 bound candidate keys and full AST calls. The focused run uses a CI-shaped view that omits only the brief-named untracked file. The tracked scanner scope is intact.
- C05 `tests/fixtures/config_default_registry.json` has 140 rows. Added 40 test-only, 4 protocol-bound and 3 artifact-bound. Removed 14 dead safety-bound rows and 1 dead protocol-bound row. Reclassified `image_correction/config.py::RuntimeSettings.policy` from protocol-bound to safety-bound and recorded its complete expression. Its optional knowledge-role default is a strict denial, and full/correction profiles require explicit policy. The tests check omission, explicit denial, identity equivalence and an explicit knowledge override. `tests/support/config_default_scan.py` now binds the whole expression. The scanner test covers suffixes past the former 120-character truncation.
- C26 updated one protocol-bound row, with 10 scanned alphabetic occurrences and 12 actual role-section memberships. `tests/unit/test_language_table_ratchet.py` checks the AST member map and the real standalone validator's admission, foreign-section refusal and optional-member omission. C25's separate missing/dead inventory test stays in its own chunk.
- C17 has 410 scanned bound/default occurrences against 399 recorded rows (112 unchanged A4 plus 287 supplementary rows). The additions are 260 test-only, 16 protocol-bound and 11 configurable pass-through. Removed or reclassified A4 rows: 0. The supplementary fixture binds each entry to the normalized call's SHA-256, a case-specific reason and, for pass-throughs, the required producer declaration. `tests/support/bound_scan.py` provides full calls without changing site identity. `tests/unit/test_bound_scope_ratchet.py` checks the union for exact coverage, uniqueness and staleness. The zero-defect gate applies across the union.
- The A4 JSON and its generated Markdown remain byte-matched. The active C17 supplement is `tests/fixtures/bound_scope_review.json` because the approved write scope excludes the A4 Markdown. The complement changes zero defect allowances. Eleven C17 findings below remain absent from the approved rows, so the coverage node reports them.

#### Chunk 1 verification

- Foreground command: `<project>/.venv/Scripts/python.exe -B <project>/tools/agent-workflow/test_slot.py -- <project>/.venv/Scripts/python.exe -B -X faulthandler .tmp/t93rc1/verify.py`. It asserted the worktree import origin, used `-q --tb=short -p no:cacheprovider`, set `-o pythonpath=<worktree>/src`, and put basetemp and temporary storage under this task's scratch. No book-keeping or source files outside the approved write scope were edited.
- Windows CPU selection: `7 failed, 274 passed, 1 warning in 884.63s (0:14:44)`. Both scanner unit modules, C26 growth/member tests, all three C05 policy witnesses, config key effects, the selected standalone profile and evidence-hash cases and the selected digest pins passed. C17 failed only its coverage node for the 11 reported source cases. Its call-content, producer-anchor, staleness, uniqueness and original A4 rendering checks passed.
- Five supporting cases stopped at the harness boundary. Three `test_bound_scope_ties.py` cases attempted Git-based tracked-profile discovery. The guard stopped them before process creation, with `TypeError` from an unspecified `executable` argument. Two `test_json_depth.py` audit-receipt cases could not create the Windows asyncio loopback self-pipe under the socket guard. These are incomplete guard-stopped checks. No Git, provider or model call ran. The rest of the selected depth, profile and digest tests passed. Additional profile sweeps and C25 whole-inventory/language-data nodes are `not_run` locally in this chunk. The changed scanner importers are covered by the primary ratchets and scanner units.
- The initial C05 content check found two older clipped expressions. Reopened the four-route verifier map at `src/image_correction/gpu_preflight.py:484–489` and the Unicode property tuple at `src/image_correction/knowledge_unicode.py:385–403`. Replaced their prefixes with their full AST values. That adds one changed `protocol-bound` and one changed `artifact-bound` snapshot, with their classes retained. `RuntimeSettings.policy` is the only existing row whose class changed. Repeated the command with `--c05-delta`, selecting only the failing C05 node with a separate basetemp. C05's missing- and dead-row nodes passed. The content node delta replay returned `exit 1`.
- All three scratch mutants were killed by their intended assertions. Moving `placement_planning` from correction to editor kept the count equal and failed AST membership. Changing the input of the Qwen size comparison read kept its key and failed the call digest. Removing `MockFault.kind`'s row failed C05 coverage. The unchanged per-mutant controls passed.
- Static checks of the seven changed Python files used project Python `-m ruff check --no-cache` and `-m ruff format --check --no-cache`. Exact outputs were `All checks passed!` and `7 files already formatted`. No CI or live quality/performance run was requested. Changes are uncommitted.
- Cleanup: Host PreToolUse review refused the recursive cleanup command for `.tmp/t93rc1/` with `tool input refused by host policy`. That owned scratch remains. The earlier `.tmp/t93ratchet/` remains under the separate Step 0 cleanup denial.

#### C17 pass-through class sweep

| Producer | Bound consumers in the supplement | Entries |
| --- | --- | ---: |
| `LocalEditorSettings.max_image_bytes`, `LocalEditorSettings.max_prompt_characters` | `scripts/qwen21_condition_size_compare.py:162,165`. The UTF-8 read multiplies by the four-byte code-point width and then checks the same decoded character limit. | 2 |
| `RightsModelConfig.credential_max_bytes` | `scripts/r3_e2e/licence_model.py:242`, forwards the validated positive setting to `SecretLoader`. | 1 |
| Required positive `--infor-max-bytes` and required `load_base.max_bytes` | `build_concept_cards.py:223,396`, `evaluate_concept_retrieval.py:288,300`, `store.py:496`. These callers pass the input to the parser path. The downstream unbounded file read is independently listed below. | 5 |
| `SweepSettings.max_dump_bytes` | `scripts/sam_count_sweep.py:58`, bounded dump parser. | 1 |
| `RunPlan.max_input_bytes` | `scripts/wp13_qwen_live.py:488`, bounded case reader. | 1 |
| `LimitSettings.max_manifest_bytes` | `scripts/wp8_editor_comparison.py:338`, bounded score import. | 1 |

#### Findings left for the owning tasks

| Source | Wrong behavior and disposition |
| --- | --- |
| `scripts/generation_batch_measure.py:209` | Omitted `--parallel` selects one concurrent probe. The configured workload bounds apply at `:149`, and the CLI-derived value sets the workload at `:186`. C17 pending. |
| `scripts/r3_e2e/run_generation_e2e.py:127,374` | The plan parser rejects any seed above 2,147,483,647. The service wire envelope is 9,223,372,036,854,775,807 and the service checks the configured maximum in `src/image_correction/image_generation.py:52,240,492`. C17 pending. |
| `scripts/retrieval_eval/store.py:419–421` | Reads the complete `infor.txt` into memory before the parser applies `max_bytes`. The received byte setting protects parsing only. C17 pending. |
| `tools/agent-workflow/audit_extract.py:182,183,184` | Three separate defaults truncate the audit window to three days, a message to 1,500 characters and aggregate output to 40,000 characters when the caller omits the options. Consumed at `:196,208`. Three C17 entries pending. |
| `tools/agent-workflow/cache_check.py:54` | Omitted `--since-hours` limits the audit to 24 hours at `:57`. C17 pending. |
| `tools/agent-workflow/context_audit.py:304` | Omission silently limits discovery to the newest 300 worker logs. C17 pending. |
| `tools/agent-workflow/eol_check.py:131` | Omitted `--timeout` fixes the Git inspection command deadline at 60 seconds. C17 pending. |
| `tools/agent-workflow/workflow_metrics.py:298,299` | Two separate omissions select metric weights 0.1 and 2.0, consumed at `:305`. Two C17 entries pending. |
| `src/image_correction/config.py:2475` | Reviewed-model allowlist length is independently capped at 64 in source, despite profile selection and uniqueness/membership validators. Prior finding, C13 scope. |
| `tests/unit/test_edit_rewrite_compilers.py:344–352` | A regex for five English image-reference words controls which normalized-text property branch runs. This is a language-dependent checker outside the C05 default forms. The independently sourced Unicode ranges at `:291` were reviewed as artifact data. |

#### Step 0 record

- **Work completed:** Step 0 report only. Measured six clusters and reviewed the above samples, two confirmed defects and the row-level follow-up plan. The tree contains user-supplied unrelated work and its Git status was not inspected.
- **Units and census:** From this worktree the foreground command was `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/test_slot.py -- D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B -X faulthandler .tmp/t93ratchet/audit.py`. Environment: project venv, worktree `src` in `PYTHONPATH` and `-o pythonpath`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `ANTHROPIC_BASE_URL` unset, `TEMP`/`TMP`/Hypothesis storage/`--basetemp` under `.tmp/t93ratchet/`. The first execution measured C05/C10/C13, then the scratch presenter incorrectly expected extra columns in the C17 registry and exited with `KeyError: 'file'` before pytest. The second execution used the real key-only C17 schema, resumed with C25/C26 and C17, and ran the focused unit selection with `-q --tb=no -p no:cacheprovider`. Result `3 failed, 177 passed, 1 deselected in 40.42s`, exit 1. The three failures are the C17 missing-row check and C25/C26 language checks. The data-file test was deselected locally because it invokes Git via `tracked_configs.py:18–25`. CI passed it (`job-137419798635.log:14495`).
- **Class sweep:** Shared `runtime_scan_scope.source_files` consumers are the five audited scanners and `tests/support/literal_table_scan.py:25,277–290`. The sibling `test_src_no_literal_tables.py` gate passed on `e911f4d2` (10 passing nodes in CI Ubuntu `job-137419798686.log`, including line 23101), with broader discovery informational as specified by decision 660. All five locally selected scanner-unit modules passed (`test_bound_scan.py`, `test_ceiling_compare_scan.py`, `test_le_cap_scan.py`, `test_config_default_scan.py`, `test_literal_table_scan.py`). The related config/digest CI baseline has known reds in `test_auto_reference_off_golden.py` and `test_vlm_provider_neutral.py` (`ci-45090845753-unique.txt:3,33`), separately owned.
- **`not_run`:** Local profile sweeps, config key effects, evidence hash scopes, JSON depth, digest pins and changed-module importers are follow-up verification after implementation scope is approved. No runtime or test code changed, so no mutants or Ruff format check ran. Linux local, model, GPU, network/provider, quality and performance are outside this Step 0 assignment.
- **Problem:** Host PreToolUse review refused the recursive cleanup command for `.tmp/t93ratchet/` with `tool input refused by host policy`. The owned scratch remains. Both foreground jobs and the isolated recall command exited. Recall indexed 258 project records into the scratch database and the query `runtime_scan_scope OR ceiling_compare_scan OR le_cap_scan OR language_table_scan` returned no hits. Primary repository sources are cited above. Scratch write volume is unmeasured.

### Research evidence

| Question | Primary source or version | Read | Evidence |
| --- | --- | --- | --- |
| Why do scanned keys differ from registry rows? | `tests/support/runtime_scan_scope.py`, the five scanner modules and their registry assertions at assigned head `e911f4d2`. C5/C6 `R3_AUDIT_FIX_C56_TASK.md:228,231` and G9b `R3_LANG_MODEL_FIRST_TASK.md:1654`. | Source and project records | Scope, syntax and key identity differences verified. Local census measured every delta. |
| Which controls can stay source-owned? | Decisions 315, 457, 576 and 648, plus the schema and consumer locations in the sample table. | Source and decision records | Confirmed schema/test forms and two operational defects. External API behavior is outside the plan. |
| Does the comparison match CI? | CI `45090845753` at `e911f4d2`, listed in root `.tmp/pmcheck/ci-45090845753-failed.txt` and `.tmp/ci-logs/job-137419798{468,635,682,686,862}.log`. | Raw logs and local CPU execution | C05/C10/C13/C17/C26 observed failure signatures match. C25 emitted the missing-key failure on both. Both Step 0 local results and CI are reported with their own coverage. |

### Configuration audit

None for Step 0 or chunk 1. The changes affect test scanners, inventories and witnesses. Existing operational values and runtime behavior were not edited. The eleven already configurable pass-throughs and their required producers are enumerated in the class sweep. Each future source fix needs its own schema/profile, override/refusal and retained-literal rows.

## Handoff

- **Current status:** REVIEWING. Chunk 1 C05/C26 evidence and C17's intentional coverage failure are recorded above.
- **What was already done:** Reviewed 47 new C05 defaults and 298 C17 cases, retained 287 documented C17 rows, pinned the exact C26 mapping and killed three mutants.
- **What the next agent must do:** Route the eleven C17 findings and the existing C13 cap to their owners. Review the supporting Git/async cases in an authorized environment and continue C10, C13 and C25 in their assigned chunks. Arrange permitted cleanup of the two scratch directories.
- **What must not be repeated:** Preserve full scanner scope, classification by content and the zero-defect ceilings. Reuse the measured baseline and rerun only changed witnesses and their affected coverage.

## Chunk 1b

### Configuration impact

This approved fix round affects required operator inputs and existing validation. The CLI schemas are the `argparse` entry points for generation measurement (`parallel`), audit extraction (`default_days`, `max_message_chars`, `max_total_chars`), cache check (`since_hours`), context audit (`usage_logs`), EOL inspection (`timeout`) and workflow metrics (`read_weight`, `write_weight`). Put the former values explicitly in their tracked callers and examples. Classify the remaining scanner-listed numeric arguments during the scoped sweep before changing any additional declaration. Missing options refuse through `argparse` exit 2.

The generation plan's `cases[].seed` uses the existing Images signed-64-bit wire envelope. Deployment seed settings remain in `ImageGenerationSettings` and the per-request service validator. Retrieval evaluation uses the existing required positive `--infor-max-bytes` from its command line. The reader applies that setting before invoking `parse_infor`. `GeminiSettings.approved_models` still requires a nonempty list of unique catalog IDs in declaring profiles, including `configs/dev.yaml` and the Gemini example overlays. No profile values, endpoints, model identities, resource budgets or lifecycle defaults are introduced.

### Research evidence

| Question | Primary source | Finding |
| --- | --- | --- |
| Which boundary decides seed validity? | `src/image_correction/image_generation.py:52,240,492–505`, `scripts/r3_e2e/run_generation_e2e.py:343–375` | The plan validates the shared wire representation. The service validates configured route limits and the final seed of the requested batch. |
| Where is file size checked? | `scripts/retrieval_eval/store.py:398–425`, `src/image_correction/knowledge_infor_import.py:97–101` | The old code read the entire file before size-checked parsing. The parser documents the existing typed refusal. |
| Which optional values and list rules reach consumers? | The named CLI entry points and `src/image_correction/config.py:2467–2485` | CLI consumers already read their arguments. The Gemini validator owns distinctness and approved catalog membership. No catalog or validation rule change is needed to remove the source cap. |

### Implementation and class sweep

- Required the nine numeric flags listed below and migrated runnable examples, hook output and test callers. The generation plan now shares the Images seed bound. The retrieval store reads at most the byte input plus one using unbuffered binary I/O, rejects oversize before parse, and keeps the parser's existing refusal.
- Removed the Gemini list-length ceiling and retained the required, nonempty, unique, catalog-backed profile schema. The rewrite property now exercises language-neutral normalization idempotence. The C17 supplement adds one protocol row, one configurable pass-through and two test-only fixture rows, and updates one matching protocol call digest. C13's removed source cap had no registered row.

| Scanner sweep | Location and disposition |
| --- | --- |
| 9 numeric CLI defaults fixed | `scripts/generation_batch_measure.py:209`; `tools/agent-workflow/audit_extract.py:182–184`, `cache_check.py:54`, `context_audit.py:304`, `eol_check.py:131`, `workflow_metrics.py:298–299` (pre-fix lines). |
| 3 flags already required for paid execution | `scripts/planner_effort_ab.py:437` and live budget validation at `:341`; `scripts/r3_a0/fold_risks_live.py:762,772–777`; `scripts/r3_a0/fold_risks_profiles.py:93,116–117`. Their zero marker is for a no-spend path. |
| 1 protocol absence marker | `tools/agent-workflow/hooks/ctx_nudge.py:288,332`. Omission passes `None` to nudge calculation, leaving the compaction window unconfigured. |
| 1 byte-bounded call fixed | `scripts/retrieval_eval/store.py:419–421` before the fix. The configured byte bound now governs the actual read as well as parsing. |
| 11 byte-bound forwards already supplied by the caller or profile | `scripts/qwen21_condition_size_compare.py:162,165`; `scripts/r3_e2e/licence_model.py:242`; `scripts/retrieval_eval/build_concept_cards.py:223,396`, `evaluate_concept_retrieval.py:288,300`, `store.py:496` (pre-fix); `scripts/sam_count_sweep.py:58`; `scripts/wp13_qwen_live.py:488`; `scripts/wp8_editor_comparison.py:338`. |
| 1 byte-bound protocol envelope | `scripts/wp8_editor_comparison.py:289` uses the baseline artifact import bound `MAX_BASELINE_IMPORT_BYTES`. |

Tracked callers and examples updated in `scripts/README.md`, `tools/agent-workflow/README.md`, `CLAUDE_CLI_SUBAGENTS.md`, `audit_brief.md`, CLI usage docstrings, `hooks/tool_monitor.py`, `tests/test_audit_extract.py`, `tests/test_clean_checkout.py`, `tests/test_eol_check.py` (all under the workflow directory except the scripts README), and `docs/note/R3-fable-workflow-review.md`. The hook forwards its validated Git timeout. The Ubuntu call at `.github/workflows/agent-workflow-ci.yml:73` and the PowerShell call at `.github/workflows/cpu-ci.yml:216` need `--timeout 60`. Both files are outside this chunk's write scope. The two jobs will refuse the current invocation with exit 2 if integrated before that edit.

### Configuration audit

| Field or parameter | Class | Authority and caller value | Override / refusal witness |
| --- | --- | --- | --- |
| Generation `--parallel` | configurable | Required option. Example retains 1. Client `max_concurrent_requests` limits the accepted value at `generation_batch_measure.py:149–153`. | `test_batch_parallel_is_required_and_reaches_the_runner`: 5 forwarded, absent/0 exit 2. |
| Extract `--default-days` | configurable | Required. Example 3, consumed by the fallback date when no audit or `--since` supplies it. | `test_audit_requires_all_three_budgets_and_passes_overrides`: 5 reaches cutoff, absent/0 exit 2. |
| Extract `--max-message-chars` | configurable | Required. Example 1,500, consumed by digest render. | Same test forwards 31, absent/0 exit 2. Existing truncation test checks rendered text. |
| Extract `--max-total-chars` | configurable | Required. Example 40,000, consumed by digest render. | Same test forwards 127, absent/0 exit 2. Existing truncation test checks dropped entries. |
| Cache `--since-hours` | configurable | Required, finite and nonnegative. Example 24, consumed by both log paths. | `test_cache_window_applies_to_worker_and_gemini_logs`: 2/12 around an 8-hour fixture, absent/NaN exit 2. |
| Context `--usage-logs` | configurable | Required positive. Example 300, consumed by report builder. | `test_context_usage_log_limit_is_required_and_forwarded`: 7 reaches builder, absent/0 exit 2. |
| EOL `--timeout` | configurable | Required positive. Example 60, hook uses validated `git_timeout_seconds`. | `test_timeout_override_and_refusal`: 7 reaches subprocess double, absent/0/noninteger exit 2. |
| Metrics `--read-weight` | configurable | Required, finite and nonnegative. Example 0.1, workflow analyser consumes it. | `test_metric_weights_are_required_and_forwarded`: 0.5 forwarded, omitted/negative exit 2. |
| Metrics `--write-weight` | configurable | Required, finite and nonnegative. Example 2.0, workflow analyser consumes it. | Same test forwards 3, omitted/infinite exit 2. |
| Plan `cases[].seed` | protocol-bound | Explicit seeds 0 to 2⁶³−1 use Images transport envelope, with configured service rejection in `image_generation.py:492–505`. | `test_plan_seed_covers_the_images_wire_range`: accepts 2⁶³−1, refuses −1 and 2⁶³. |
| Retrieval `--infor-max-bytes` | configurable | Existing required positive input forwards to `load_real_concepts.max_bytes`. One overflow byte is a read sentinel. | `test_concept_read_stops_at_the_explicit_byte_budget`: exact-size fixture accepted, 0 and 5 bytes refuse, at most 6 read for 5-byte budget. |
| `gemini.approved_models` | configurable | Existing declared profile list is validated against reviewed model IDs. | `test_profile_approvals_have_catalog_and_uniqueness_checks_without_a_count_cap`: 65 additional catalog-double IDs, four refusals (missing, empty, duplicate and unknown). |
| Rewrite property fixtures | test-only | Generated Unicode text exercises the normalizer as a fixed point. | Existing compiler refusal tests plus the rewritten property. |

### Completion report

- Windows CPU verification used the root `tools/agent-workflow/test_slot.py` through project Python `-B`, with the child on the same Python using `-B -X faulthandler`, `-o pythonpath=<worktree>/src`, the asserted worktree import origin and task-local absolute basetemps. No C05 replay was selected. An initial combined launcher setup was refused by the host pre-tool review with `tool input refused by host policy`. The allowed commands used the limiter directly for ratchets and a task-local runner for focused tests and mutants.
- Direct foreground command selected `test_bound_scope_ratchet.py test_le_cap_ratchet.py test_bound_scan.py test_le_cap_scan.py` with `-q --tb=short -p no:cacheprovider`. Result `2 failed, 30 passed in 203.01s (0:03:23)`. C17 passed coverage, staleness, full-call binding, producer anchors, legacy Markdown and zero defects. The 403 covered occurrences correspond to 112 A4 and 291 supplementary rows. C13 has 1,348 scanned, 310 registered, 1,038 unclassified, zero stale. The two failures are coverage and total equality. Removing the previously unregistered `GeminiSettings.approved_models` cap reduced scanned and unclassified by one. The tracked C13 inventory and both ratchet ceilings required zero edits.
- The scoped CPU replay `verify.py tests` returned `7 failed, 576 passed in 148.55s (0:02:28)`. Every new refusal and override witness, the rewrite property, selected standalone config profiles, config-key row validity, two evidence-scope/import-closure checks, JSON depth boundaries and profile digest pins passed. The runner blocked Windows `platform.platform()` starting its version-discovery child in two batch cases and five driver lifecycle cases before their target assertions. These seven checks are incomplete. The first attempt also blocked Windows asyncio self-pipe setup at collection. The replay admitted Python's local asyncio self-pipe and retained the external socket and subprocess guards. The test-double results make no claims about live services.
- Scratch mutants ran separately through the limiter. Restoring `--parallel=1` caused the missing-flag refusal assertion to report `DID NOT RAISE SystemExit`. Unbounding the read requested `-1` instead of `6` bytes in the recorder. Restoring the profile cap rejected 67 entries with `Tuple should have at most 64 items after validation, not 67`. Each reproduction exited 1 at its intended assertion. The default mutant was replayed after supplying the existing required preflight flag in its fixture. All three unchanged controls passed in the scoped CPU run.
- Ruff checked all 16 changed Python files with project Python `-m ruff check --no-cache` and `-m ruff format --check --no-cache`. Exact outputs `All checks passed!` and `16 files already formatted`. The Git-dependent EOL integration cases, full supporting-suite sweeps, and live or CI execution are `not_run` under this chunk's constraints. No Git, external network, models, GPU or provider calls ran. Changes are uncommitted.
- All foreground commands exited. The host pre-tool review rejected the verified-path cleanup action with `tool input refused by host policy`. The owned `.tmp/t93rc1b/` remains for PM cleanup. Final scratch bytes and total GB written are unmeasured because cleanup enumeration was refused.

### Handoff

- **Current status** Twelve source findings fixed in the worktree. C17 is green at 403/403. C13 retains 1,038 unclassified caps, and the two CI EOL calls still omit the newly required option.
- **What was already done** Nine CLI migrations, seed wire validation, bounded infor reads, Gemini catalog validation, language-neutral test property, scanner sweep, four new C17 rows, one rebound call hash, all three mutants, and Ruff.
- **What the next agent must do** Add `--timeout 60` to both workflow calls before integration. Replay the seven Windows guard-stopped cases with `platform.platform()` initialized before an audit guard that denies Git. PM owns C05 replay, the remaining C13/C10/C25 work, and scratch cleanup.
- **What must not be repeated** Scanner filtering in tracked code, defect-ceiling increases, or a rerun of the green or known-deferred checks on identical files. The next Windows test run only needs the seven guard-stopped cases.

## Chunk 2

R-261. Step 0 items 1–5 approved for C10 at the assigned `e328c37d` baseline. This inventory work changes no runtime configuration or behavior.

### Steps

1. Froze the unchanged scanner over 1,900 Python files. The CI-shaped harness excluded only the brief-identified untracked test and left it unopened. The prior partial B3 deletion was reconstructed in memory when comparing with the original registry.
2. Reviewed 782 missing occurrences by AST expression and consumer. The 736 admitted keys cover 767 occurrences. The 15 remaining occurrences have explicit defect dispositions below.
3. Removed exactly 51 stale occurrences. The supplement stores the file, normalized expression, AST coordinates, multiplicity and case-specific rationale. For a named key, the rationale cites the local binding or governing contract.
4. Retained the full scanner and zero-defect gate. The stale, source-anchor and class tests check the combined inventory. The comparison-move mutant exercises equal-count drift.
5. Ran the foreground CPU verification and Ruff. Test and cleanup results are recorded in the completion report.

### Configuration impact

None. The tracked changes consist of a test registry, its test supplement and source witnesses. Existing deployment choices and bounds remain in place for their assigned owners.

### Research evidence

| Question | Primary source | Finding |
| --- | --- | --- |
| What is a C10 row? | `tests/support/ceiling_compare_scan.py:126–214`, `tests/support/runtime_scan_scope.py:26–38` | Literal expressions form a file/expression multiset. A named operand yields one file/name key containing package-wide values; the consumer's actual definition decides the class. |
| What can be admitted? | `AGENTS.md` sections 5 and 7, decisions 315 and 457, S27 in the brief | Retain protocol/artifact/safety invariants and fixture machinery with a positive content witness. Route operational caps and hardcoded language/content checkers as defects. |
| Which contracts govern the rebound rows? | `count_qualification.py:197,1624,1645`, `images_edit_served_evidence.py:82`, `followup_edit_plan.py:32,34,171,257–260`, `ocr_worker_wire.py:23,158,177`, `sam_count_route.py:59,109,488` | Imported or locally declared byte, nesting and field-width bounds protect specific report or wire representations. The supplement cites the producer and binds every affected comparison. |

### Registry diff and class sweep

| Class | Added occurrences | Removed occurrences | Reclassification in named pairs |
| --- | ---: | ---: | --- |
| protocol-bound | 66 | 16 | 7 in from safety-bound |
| safety-bound | 11 | 21 | 7 out to protocol-bound |
| artifact-bound | 0 | 14 | 0 |
| test-only | 690 | 0 | 0 |
| defect | 0 | 0 | 0 |

The counts include both sides of all 10 named pairs. Three retain their class and seven change from safety-bound to protocol-bound because their authority is the record format. A further 41 entries are deletion-only. The frozen subtraction identifies each by exact file and expression. Examples checked against current source include `embedding_families.py:252–279` (explicit profile image dimensions and bytes), `run_generation_e2e.py:127,362` (parser envelope, former case cap absent), `reviewed_placement.py:444` (shared stored JSON validation) and `removal_flag_probe.py:57–65` (explicit minimum function input).

| File | Old key | New key | Class |
| --- | --- | --- | --- |
| `image_correction/b3_cluster_smoke.py` | `MAX_RESPONSE_BYTES=16777216` | `MAX_RESPONSE_BYTES=262144\|16777216` | `protocol-bound → protocol-bound` |
| `image_correction/count_qualification.py` | `MAX_REPORT_BYTES=4194304\|67108864` | `MAX_REPORT_BYTES=2097152\|4194304\|67108864` | `safety-bound → protocol-bound` |
| `image_correction/flux2_private_http.py` | `MAX_REPORT_BYTES=4194304\|67108864` | `MAX_REPORT_BYTES=2097152\|4194304\|67108864` | `safety-bound → protocol-bound` |
| `image_correction/followup_edit_plan.py` | `MAX_IMAGE_BYTES=67108864` | `MAX_IMAGE_BYTES=1000000\|67108864` | `safety-bound → protocol-bound` |
| `image_correction/followup_edit_plan.py` | `MAX_PROMPT_CHARACTERS=2000\|65536` | `MAX_PROMPT_CHARACTERS=65536` | `safety-bound → protocol-bound` |
| `image_correction/images_edit_qualification.py` | `MAX_REPORT_BYTES=4194304\|67108864` | `MAX_REPORT_BYTES=2097152\|4194304\|67108864` | `safety-bound → protocol-bound` |
| `image_correction/ocr_worker_wire.py` | `MAX_DEPTH=16` | `MAX_DEPTH=4\|16` | `protocol-bound → protocol-bound` |
| `image_correction/sam_count_dump.py` | `MAX_REPORT_BYTES=4194304\|67108864` | `MAX_REPORT_BYTES=2097152\|4194304\|67108864` | `safety-bound → protocol-bound` |
| `image_correction/sam_count_route.py` | `CONCEPT_MAX_CHARACTERS=64` | `CONCEPT_MAX_CHARACTERS=512` | `protocol-bound → protocol-bound` |
| `scripts/r3_e2e/run_generation_e2e.py` | `MAX_PROMPT_CHARACTERS=2000\|65536` | `MAX_PROMPT_CHARACTERS=65536` | `safety-bound → protocol-bound` |

### Defects left open

These 15 source-reasoned dispositions are excluded from admitted rows. The 11 operator defects and four test-checker defects account for every missing occurrence in the frozen multiset.

| File and line | Count | Comparison key | Wrong behavior |
| --- | ---: | --- | --- |
| `tools/agent-workflow/cache_check.py:83` | 1 | `MISS_TOKENS=4096` | A prefix shrink of 4095 tokens is treated as noise by the cache audit even if it was a real miss. The cache classification threshold has no validated operator setting. |
| `tools/agent-workflow/cli_worker.py:1710` | 1 | `LOG_TAIL_BYTES=2000\|262144` | live_log seeks into a fixed 256 KiB suffix. An assistant event that starts before it can disappear from live status; the operator has no read-window setting. |
| `tools/agent-workflow/cli_worker.py:900` | 1 | `STALE_LOCK_SECONDS=30` | RegistryLock.break_stale can remove an unchanged ownerless lock after 30 seconds even if its creator is still delayed before publishing identity. The elapsed grace is a fixed recovery policy with no configured producer. |
| `tools/agent-workflow/hooks/ctx_nudge.py:72` | 1 | `TAIL_BYTES=262144\|1048576` | context_tokens reads a fixed 256 KiB transcript suffix. When the last token-bearing event begins before that suffix, its evidence can be missed regardless of the configured context threshold. |
| `tools/agent-workflow/hooks/precompact_snapshot.py:188` | 1 | `REPLACE_ATTEMPTS=40` | precompact_snapshot stops publishing a replacement after the fortieth access-denied attempt. The retry count is a fixed operational policy for temporary sharing errors. |
| `tools/agent-workflow/hooks/session_context.py:324` | 1 | `MIN_CUT_KEEP=40` | A truncated context block retaining only 39 characters is omitted based on an unconfigurable presentation threshold even when it fits the operator's total budget. |
| `tools/agent-workflow/hooks/session_context.py:307, 387` | 1 | `NOTICE_RESERVE=160` | Reserve for the omission notice stays capped at 160 characters even when the configured context limit increases. The operator cannot choose this rendering budget. |
| `tools/agent-workflow/purge_tmp.py:266` | 1 | `MAX_REPORT_BYTES=2097152\|4194304\|67108864` | _archive_reports skips eligible report files over 2 MiB. A larger report can be omitted from the archive preceding cleanup without an operator-selected policy. |
| `tools/agent-workflow/test_slot.py:28` | 1 | `1 <= value <= 8` | The slot limiter replaces the explicitly configured positive value 9 with 2. _acquire uses the returned count and obscures that rejection. |
| `tools/agent-workflow/usage_snapshot.py:116` | 1 | `TAIL_BYTES=262144\|1048576` | usage_snapshot reads a fixed one-MiB suffix of each session. A larger trailing event can hide the last token row from the usage report with no operator-selectable read window. |
| `tools/agent-workflow/workflow_metrics.py:159` | 1 | `MISS_TOKENS=4096` | The workflow metrics cache miss count uses an unconfigurable 4096-token noise threshold. A real prefix shrink smaller than that is suppressed. |
| `tests/support/language_table_scan.py:89` | 1 | `MIN_ENTRIES=8` | The inventory checker drops module-level noncollection AST expressions with fewer than eight word-like entries. Short alternation strings can escape this checker based only on count. |
| `tests/support/language_table_scan.py:36` | 1 | `PROSE_LENGTH=40` | The inventory checker skips any string with internal whitespace and over 40 characters before checking its word-like content. An equivalent long literal form can escape this checker. |
| `tests/unit/test_count_noun_quote_637.py:216` | 1 | `path.stat().st_size > 4000000` | The repository-set checker silently skips JSON over 4,000,000 bytes before testing for schema 3 and noun_quote. A larger applicable set can miss validation even though the test claims every set. |
| `tests/unit/test_retrieval_eval_cli.py:2292` | 1 | `ord(character) > 127` | PromptAwareReranker selects opposite score orders according to whether a query contains a non-ASCII character. The fixture uses a language-proxy character rule to decide its scores instead of explicit fixture identities. |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation and authority | Example/profile | Override / refusal evidence | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| 66 accepted protocol occurrences | N/A, existing record, integer, geometry or tool wire representation | Per-row local declaration or source contract and AST anchors in `ceiling_compare_review.json` | Source and synthetic wire fixtures | Ratchet stale and source binding checks | protocol-bound |
| 11 accepted safety occurrences | N/A, parser or disclosure invariant | Per-row bounded parse, authority or redaction predicate and AST anchors in the supplement | Source guard contracts | Ratchet stale and source binding checks | safety-bound |
| 690 accepted test occurrences | N/A, fixture or test machinery | Per-row fixture rationale, exact file and AST anchors | Tracked test cases | Ratchet class and ownership checks; focused literal, removal and move witnesses | test-only |
| 15 routed occurrences | Owner follow-up | Exact source reasoning in the defects table | N/A | Runtime or test-checker corrections outside this chunk | defect |

### Completion report

- Census command: `<project>/.venv/Scripts/python.exe -B <project>/tools/agent-workflow/test_slot.py -- <project>/.venv/Scripts/python.exe -B -X faulthandler .tmp/t93rc2/census.py`. Python 3.12.10 asserted the worktree import. The scanner reported 1,602 occurrences, 871 original registrations, 782 missing and 51 stale across 1,900 files. Frozen manifest SHA-256 `2b736d1728d73cd18fa1a6ef8a83eaf1d869f7bae02f93c11a8a34b861bbc98a`.
- Verification used the same limiter and interpreter with `.tmp/t93rc2/verify.py c10`. Pytest ran with `-q --tb=short -s -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=<worktree>/.tmp/t93rc2/pytest-c10`. The first launcher stopped before collection when the scratch subprocess guard blocked Windows version discovery for Hypothesis. The corrected launcher initialized platform metadata before installing the guard. It ran each selected test once.
- Windows CPU result `3 failed, 318 passed, 1 warning in 158.37s (0:02:38)`. C10 reported 1,602 scanned, 1,587 registered, 15 missing and 0 stale. Its coverage node failed on the listed defects. The other six ratchet checks passed, including staleness, source anchors, owner and reason consistency, and the zero-defect gate. Both scanner-unit selections and all three focused mutants passed. The mutants caught a changed literal, a removed row and a same-multiset move at their intended assertions. Each used a scratch copy of the one changed file or registry.
- The standalone profile smoke, config key-effect module, selected evidence hash scopes and remaining JSON-depth/digest selections passed. Exceptions were `test_stored_review_bundle_with_audit_receipt_depth[gemini]`, stopped before the assertion by the guard on the synthetic credential write, and `test_off_mode_gate_bytes_equal_the_base_bytes`, which reproduced CI C16's exact digest mismatch. Observed edit digest `4fa370fcb4459ce62497a8b9c68d5ed07034c2c9e92dac9491b7071aebf42d7f`, expected `49c757a3159881ba0db67e50d4c37d58d1a48d79fb653425a0ab19653a221224`. See [C16 triage](R3_CI_TRIAGE_93_TASK.md#exact-node-and-evidence-index). The warning was Starlette's deprecated AnyIO BlockingPortal alias. A separate replay of these exceptions was outside the verification scope.
- Static checks used project Python `-m ruff check --no-cache tests/unit/test_ceiling_compare_ratchet.py` and `-m ruff format --check --no-cache tests/unit/test_ceiling_compare_ratchet.py`. Exact outputs `All checks passed!` and `1 file already formatted`.
- All owned commands exited. The pytest branch contains an excluded test-fixture directory and stayed outside cleanup. The safe remainder contained 398 regular files and 4 directories totaling 14,999,561 bytes. Host pre-tool review refused its deletion with `tool input refused by host policy`. Zero bytes were reclaimed by that attempt. Total disk writes are unmeasured. No Git, network, model, GPU or provider operation ran. Changes are uncommitted.

### Handoff

- **Current status** REVIEWING. All C10 inventory differences are reconciled. One C10 coverage node remains red for 15 routed defects.
- **What was already done** Bound 767 admitted occurrences, removed 51 stale occurrences, including 10 named pairs, and killed three mutants. Ruff passed.
- **What the next agent must do** Route the 11 operator and four test-checker defects. C16 retains its known digest failure and the guarded Gemini JSON-depth case is incomplete. Arrange permitted cleanup of the task scratch.
- **What must not be repeated** Keep full scanner coverage and the zero-defect ceiling. Require the field-level digest witness and authorized setup for any later C16 update or Gemini fixture replay.


## Chunk 1b worker completion

- [x] Changes: Fixed the 12 source findings, changed the rewrite property and migrated in-scope callers. C17 gained four content-bound rows and one call hash update.
- [x] Checks: C17 and the scanner modules passed. C13 reported the 1,038 remaining inventory gaps. The focused CPU selection had 576 passes and seven Windows guard failures. Three mutants were killed and Ruff passed.
- [x] Cleanup: All owned commands exited. The host refused deletion of `.tmp/t93rc1b/`. PM cleanup remains.
- [x] Remaining: Two EOL workflow invocations need `--timeout 60` in files excluded by the write scope. Seven Windows checks require a guard-corrected replay. The deferred C05, C10, C13 and C25 work remains with the PM.


## Worker completion

- [x] Changes: Reconciled 782 missing and 51 stale C10 occurrences. Kept 767 admitted review occurrences and documented 15 defects. Changes are uncommitted.
- [x] Checks: C10 measured 1,602 scanned, 1,587 registered and zero stale. The coverage node reports 15 routed defects. Three mutants were killed and Ruff passed. The scoped run returned 318 passes and three reported failures.
- [x] Cleanup: All owned commands exited. The safe deletion attempt was refused by host review and the test-fixture branch was excluded. Scratch remains.
- [x] Remaining: Route the 15 source and test-checker defects, the separately tracked C16 mismatch and the guarded Gemini JSON-depth witness. Arrange permitted cleanup.
