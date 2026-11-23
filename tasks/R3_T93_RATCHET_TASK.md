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

## Chunk 3

R-261. **Step 0, PLANNING.** Fix the 11 operator and four checker occurrences in the Chunk 2 defect table. Its recorded baseline is 1,602 scanned, 1,587 registered, 15 missing and zero stale. Build requires the PM's go. This turn is limited to this task file and owned scratch.

### Unknowns and failure modes

- A fixed suffix can hide an oversized qualifying row, an older qualifying row behind a large append, or a record cut at a UTF-8 boundary. A reverse reader must recognize LF boundaries, preserve its consumer's event predicate and OSError outcome, and distinguish a partial append from an earlier complete event. An empty or exhausted file retains the caller's existing no-event outcome.
- Validation must precede lock reclamation, temporary-note publication, archive deletion and test-child launch. Missing/invalid configuration must reach the CLI or hook as a field-specific refusal. Hooks with a mandatory exit-zero contract must emit the diagnostic and suppress the dependent action. Isolated `python -B -I` hooks require the existing file-path loader pattern.
- The C10 inventory keys for named operands incorporate all definitions in scope. Removing the purge definition changes four surviving `MAX_REPORT_BYTES` keys. Review anchors also bind source coordinates. The language scanner fix necessarily changes C25/C26 evidence. Its current baseline and post-change deltas are unmeasured for this turn.
- Some existing checker nodes depend on Git or repository-private inputs. `test_count_noun_quote_637.py:203–217` uses `tracked_configs` and searches a `runs` tree. `test_language_table_ratchet.py` also calls `tracked_configs`. Resolve their permissible inputs before the foreground run. The worktree scanner's raw input enumeration would open the brief-excluded untracked module.

### Ranked questions for PM review

1. **Slot policy.** Approve `test_slot_max_count: 4` from decision 197 and `test_slot_missing_max_count: 2` for the existing absent-file path documented in footer rule 10. A present malformed, unreadable, zero, negative or out-of-range `test-slots/max` refuses before acquisition. Required committed keys each refuse if absent. The old code accepts up to 8 and substitutes 2 for 9; decision 197 specifies at most 4 test commands, 2 while a GPU job runs. Confirm this narrowing of accepted live values 5–8 and the explicit missing-file policy.
2. **Registry consequences.** Approve mechanically rekeying the four surviving named C10 rows whose old folded identity disappears and refreshing coordinates on surviving review anchors. Keep counts, classes and reasons bound to their actual expressions. Approve measuring the C25/C26 delta and reviewing any newly found table at its source before any C25 registry edit. Recommend routing the pre-existing C25/C26 backlog and any rebaseline that exceeds this brief separately. Report an actual blocking ratchet delta to the PM before proceeding with an out-of-scope registry edit.
3. **Adjacent defects.** Keep the build on the 15 assigned occurrences and record the extra siblings below as separate work. The configured but incomplete `worker_progress` suffix and `session_context --decisions` clamp need their own consumer-level tests. The repeated atomic-replace limits in `cli_worker` and `worker_progress` also need their own review if their failure contracts are consolidated.
4. **Allowed fixture input.** Reuse Chunk 2's CI-shaped scanner input harness for the single build invocation, excluding only the named untracked file from local input enumeration and preserving the production scanners and CI scopes. Run the noun-quote large-set regression against an owned fixture tree. Run the repository-wide inventory nodes only with a PM-provided Git-free tracked file input and permitted run source, or record the blocked subchecks and why. The build's one limiter invocation is the brief's explicit exception for the canonical `test_slot.py` wrapper.

### Research required before code and evidence

The change uses project-owned contracts and Python 3.12 standard-library I/O. Verify any new stdlib call against the canonical `.venv` interpreter's bundled documentation or stdlib source before editing. No external integration is proposed.

| Question | Primary source | Read | Finding and evidence class |
| --- | --- | --- | --- |
| Which settings owner fits? | `tools/agent-workflow/memory_hooks.json`, `memory_hooks_config.py:1–19,25–38,74–182`, `hooks/ctx_nudge.py:46–53`, `hooks/session_context.py:348–365` | Raw | The existing stdlib loader validates required individual fields and exposes field-specific refusals, including under `-I`. `cli_runtime.json` owns worker CLI binary identity and `settings.example.json` is a hook installation template. Source-verified. |
| Which event must be recovered? | `cli_worker.py:1228–1257,1700–1728`, `hooks/ctx_nudge.py:66–102`, `usage_snapshot.py:111–131,146–163` | Raw | The predicates are Claude live assistant usage, main-thread assistant context, and Codex `token_count`, respectively. Codex file-count selection is already a validated independent setting. Source-verified. |
| What owns slot capacity and failure? | `tasks/archive/DECISIONS_INDEX-full-to-20261011.md` decision 197, `tasks/AGENT_BRIEF_FOOTER.md` item 10, `tools/agent-workflow/test_slot.py:4–28,48–84`, `settings_drift.py:71–88,116` | Raw | Decision 197 states 4 normally and 2 while a GPU job runs. The implementation accepts 1–8 and substitutes 2 on missing, malformed or out-of-range input. Drift currently scrapes the old fallback code and must read validated settings. Documented and source-verified. |
| Which inventory dependencies move? | `tests/support/ceiling_compare_scan.py:126–214`, `tests/unit/test_ceiling_compare_ratchet.py`, `tests/fixtures/ceiling_compare_review.json:5,6,9,13,20,30,84,549`, `tests/support/language_table_scan.py:30–108` | Raw | Four protocol report rows share the purge constant's folded value. Three seek-floor review rows and a test-only reserve row refer to the old expressions. Language registration requires identical key coverage and rejects unreviewed growth. Source-verified. |
| What does each other checker claim? | `tests/unit/test_count_noun_quote_637.py:203–233`, `tests/unit/test_retrieval_eval_cli.py:1789–1848,2282–2378` | Raw | Schema-3 coverage currently has a byte gate and a raw spelling prefilter. The reranker fixture receives exact query strings and the restoration rows bind original IDs to restored text. Source-verified. |

### Configuration impact

Proposed owner for all migrated values is `tools/agent-workflow/memory_hooks.json` with required fields in `memory_hooks_config.py::SPEC` and consuming code passing the typed values explicitly. These proposed keys affect local ops I/O, rendering, retry/reclamation and test admission. Application profiles, model/provider choices, accelerator/resource topology, inference geometry and service lifecycle have no consumers on this path. Scratch and archive roots retain the existing path containment checks. Validation uses exact integers, rejects booleans and disallows a missing key. Bounds below are schema/domain checks or relationships between configured values.

| Required key and proposed committed value | Consumer and validation | Attempt-1 override witness | Attempt-1 missing/invalid refusal witness |
| --- | --- | --- | --- |
| `cache_miss_min_shrink_tokens`: 4096 | `cache_check.py`, `workflow_metrics.py`; nonnegative; preserve existing strict threshold comparison. | Same synthetic prefix shrink changes the reported miss in both tools when the threshold crosses it. | Delete key and use negative, bool or noninteger value; both tools refuse before classifying calls. |
| `worker_log_read_chunk_bytes`: 262144 | `cli_worker.live_log`; positive; reverse-read block size, scan through BOF if needed. | Small block spans a larger valid assistant row followed by a large irrelevant/truncated append; assert read geometry and newest eligible context. | Missing/zero/bool refuses before any log open. |
| `worker_ownerless_lock_grace_seconds`: 30 | `RegistryLock.break_stale`; positive; retain owner identity and unchanged-file protections. | Fixed-clock ownerless lock is retained inside an override grace and reclaimable after it; live-owner evidence still prevents reclamation. | Missing/invalid grace yields a diagnostic and leaves the scratch lock identity intact. |
| `ctx_nudge_read_chunk_bytes`: 262144 | `ctx_nudge.context_tokens`; positive; reverse-read block size, scan through BOF if needed. | With a small block recover the newest valid main-thread usage across UTF-8/LF splits behind sidechain and bad usage events; assert real nudge. | Missing/zero/bool emits field diagnostic and suppresses the size nudge before reading the transcript. |
| `precompact_replace_attempts`: 40 | `precompact_snapshot.write_note`; positive, total attempts. | Simulated `PermissionError` then success/exhaustion observes changed attempt count and the existing fallback contract. | Missing/invalid produces the hook diagnostic before writing either the note or staging file. |
| `session_context_min_cut_keep_chars`: 40 | `session_context.assemble`; positive within the configured usable budget. | A cut that keeps 39 characters is rendered with a lower threshold, and omitted with the tracked threshold. | Missing/invalid or incompatible with the configured room refuses assembly visibly. |
| `session_context_notice_reserve_chars`: 160 | `session_context.main/assemble`; positive and below `total_inject_chars`; reserve applied exactly in both room calculations. | Use a reserve over one quarter of a small configured total and assert the exact omission and render budget. | Missing/invalid or at/over total refuses before rendering. |
| `purge_archive_max_report_bytes`: 2097152 | `purge_tmp.archive_remove/_archive_reports`; positive; validate before archive/removal. | With an owned scratch report, prove the inclusive size boundary and a different archive result under override. | Missing/invalid must refuse with zero archive copies and zero calls to the removal double. |
| `test_slot_max_count`: 4 | `test_slot._limit`; positive, live count at least one and at most configured ceiling. | In a scratch slots dir, change the ceiling and exercise the same live count under both values. | Missing/invalid ceiling and live `9`, zero, negative, blank or malformed refuse with diagnostic and no slot/child. |
| `test_slot_missing_max_count`: 2 | `test_slot._limit`; positive and at most configured ceiling, used only for absent override file. | Change the committed-policy value in a scratch profile and observe the acquisition limit with no override file. | Missing/invalid/inconsistent profile value refuses; an unreadable or malformed present override also refuses. |
| `codex_usage_read_chunk_bytes`: 1048576 | `usage_snapshot.last_token_row`; positive; reverse-read block size, scan through BOF if needed. | Small block and a long trailing non-token event recover the most recent token row and its timestamp from synthetic session input. | Missing/zero/bool refuses before opening session data and surfaces a field-specific reason. |

### Class sweep

Source sweep covered Python entry points, hooks, support helpers and PowerShell match sites in the assigned directories. Included are the actual fixed-suffix consumers, input shedding and silent clamps, with adjacent policy or wire cases distinguished by consumer.

| Source | Disposition |
| --- | --- |
| `cli_worker.py:1708–1717`, `hooks/ctx_nudge.py:66–79`, `usage_snapshot.py:111–120` | In scope. Use full-coverage reverse reads with three configured chunk sizes. Preserve each existing event filter. |
| `hooks/worker_progress.py:38–55`, `guard_config.json:106`, `hooks/guard_config.py:401` | Additional configured fixed suffix. Can silently hide the latest text or edits. Recommend a separate change with complete reverse reads or explicit exhaustion, and coverage for the line cut exactly on a boundary. |
| `workflow_metrics.py:199–218`, `context_audit.py:119`, `usage_snapshot.py:132–160` | Explicit report selections (`last`, the usage-log input, `session_file_limit`). Their outputs are selected subsets; they are distinct from a hidden byte suffix inside a selected file. |
| `hooks/ctx_nudge.py:193`, `hooks/pm_invariants.py:467`, `hooks/tool_guard.py:1281`, `hooks/tool_monitor.py:185`, `int_delta_tests.ps1:46` | Bounded streak history, configured displayed paths and diagnostic excerpts. They truncate retained or displayed output. No latest-event reader or checker input gate. |
| `purge_tmp.py:246–272`, `test_slot.py:23–28`, `hooks/session_context.py:307,324,387` | In scope. Archive limit, silent slot substitution, renderer minimum and reserve. Replace the reserve fraction cap with budget validation and an applied configured value. |
| `hooks/session_context.py:133,144–151,448` | Additional silent clamp/fallback for explicit `--decisions`; recommend a separate parser/refusal change using the existing `decisions_max` and explicit zero/off. |
| `cli_worker.py:61,996–1002`, `hooks/worker_progress.py:34–35,141–148`, `hooks/precompact_snapshot.py:38–39,183–191` | Same replace-attempt class. This brief fixes the precompact attempt count; the other callers and independent retry delays are operator-policy siblings for PM routing. |
| `run_approval_gate.py:191,205–209`, `hooks/session_context.py:208,213`, `supervisor_events.py:65,119–136`, `hooks/ctx_nudge.py:233–234,259–260`, `hooks/worker_progress.py:69–74,89–92,105–106` | Rendering/retention limits and configured recent-file/excerpt budgets. The approval and git-line fixed display caps and the event field cap are operator-policy siblings if audited for configurability. They do not exempt inputs from approval or checker coverage. |
| `agy_backend.py:139,181`, `agy_hooks.py:148–151`, `cli_worker.py:2408`, `hooks/agy_guard.py:245–246`, `hooks/codex_guard.py:118–139,379–384,505–508`, `hooks/tool_guard.py:1078,1241` | Configured receiver/output limits with explicit overflow failure or denial. Retain their error contracts and distinguish these from silent input shedding. |
| `memory_hooks_config.py:153–156`, `owned_process_tree.py:279,300,319–326,361,383–385,525,679,824,832`, `hooks/process_guard.py:364,413,531,949`, `hooks/shell_targets.py:1550,1973` | Protocol/safety clamps and derived arithmetic. Transport limit, native waits and buffer sizes, parser offsets and guard expansion limits do not substitute an operator setting. |
| `tests/support/language_table_scan.py:36,89` | In scope. Remove both thresholds; count every eligible literal branch, irrespective of length or collection cardinality, under the existing assignment/translation scope. |
| `tests/support/config_effect_scan.py:982,1010,1144,1250,1392,1397`, `tests/support/ceiling_compare_scan.py:112`, `tests/support/config_default_scan.py:73`, `tests/support/json_parser_inventory.py:306`, `tests/support/planner_payload.py:98` | AST/call shape checks or error on an ambiguous marker. `config_effect_scan.py:1250` caps stored example paths only; the recursive walk continues. No input silently dropped by size. |
| `tests/support/bound_scan.py:127`, `tests/support/le_cap_scan.py:133`, `tests/support/literal_table_scan.py:154,178,189,194,202,210,215,218,230,368` | Annotation and key previews. Review shortened key identity separately if a collision can bind two inputs to one row. They are distinct from file/collection skips. |
| `tests/support/images_edit_mocks.py:224–225,278,420`, `tests/support/vlm_chat_mocks.py:217,227,233–234,284` | Labelled doubles. Image coordinates intersect a fixture canvas, mock request envelopes explicitly refuse overflow, and reasoning usage is bounded by the requested fixture budgets. No repository input exemption. |
| `tools/agent-workflow/tests/test_question_guard.py:568–579` | Additional count-based test skip. The property returns early for normalized text under a fixed 12 characters. Route separately to derive the tested domain from its fixture profile and assert behavior on both sides. |
| `tools/agent-workflow/tests/test_agy_binary_parity.py:57`, `test_agy_lib.py:45`, `test_process_guard.py:322`, `fake_codex.py:112`, `fake_launcher_tree.py:56`, `test_owned_process_tree_v9.py:71`, `test_agy_sanitize.py:73`, `test_cli_worker_live.py:149`, `test_hook_robustness.py:290`, `test_pm_supervisor.py:133–135` | These are full-output last-record assertions, labelled double fixture exhaustion/native wait or capacity handling, traversal grammar, exact retry injection and a readiness assertion. They neither read a byte suffix nor exempt an operator/checker input on size. |

### Plan and checkable finish line

1. After approval, extend the existing workflow settings owner and wire each affected entry point. Use a tested shared reverse LF iterator over an open binary handle and the captured end position. Stitch chunks before decoding rows, skip malformed records under each consumer's existing rules, stop on its newest match, and scan through BOF when no match exists. Test a single line wider than the former suffix, a later nonmatching append, CRLF, Unicode separators, missing files, malformed final JSON, and newest-match precedence. Keep chunk width separate from total lookback. Validate the slot policy, update `settings_drift.py` to check the committed profile and keep the current normal entry points working under isolated fixtures and `-I`.
2. Add the four attempt-1 checker witnesses. `language_table_scan` detects a two-branch module-level alternation and a word-like phrase over 40 characters, with the same classification when wrapped in a collection. The noun-quote witness uses a generated schema-3 document larger than 4,000,000 bytes with an invalid claim, and proves it is rejected. Decode candidate JSON structurally, recognize the same top-level and direct wrapped schema-3 forms even when the label is JSON-escaped, and assert the example was actually validated. The reranker uses the fixture's exact original and restored texts, with a non-ASCII original and ASCII restoration exercising both directions; unexpected identities fail the fixture. Preserve the real pipeline's scoring assertions.
3. Measure C10 against the approved CI-shaped input with the scanner and `DEFECT_CEILING = 0` intact. The initial check must account for all 15 removals, the three obsolete seek expression rows and every stale identity due to removed folded values or expressions. Cite scanned, registered, missing, stale and defect counts with command output. Only reconcile disappeared occurrences and approved identity/coordinate maintenance. Record C25/C26 measured deltas and separately identify prior red nodes. `.github/workflows/agent-workflow-ci.yml:67` enumerates workflow tests and will need the PM to add the new workflow settings and affected consumer test nodes if placed in modules the line does not already name. No invocation change is planned for `cpu-ci.yml`.
4. Use one foreground `.tmp/t93rc3/run.ps1` through canonical `test_slot.py`, `-n 2`, `-p no:cacheprovider`, a limiter timeout of at least 90 minutes and the prescribed worktree import assertion. Include the C10 ratchet nodes, attempt-1 witnesses, language and checker deltas, config profiles and key effect, evidence hash scopes, JSON-depth, digest pins and changed-module importers when permitted. Use 3–10 focused scratch-copy mutants on changed lines and run Ruff, Ruff format, flake8 and mypy on changed files with project-local temp/cache settings. Record the exact counts and format output, every configuration audit row with its override/refusal result, and specific `not_run` results. Leave changes uncommitted and remove owned scratch. Quality, performance, GPU and provider execution remain outside this build.

### Step 0 completion and handoff

- **Current status** PLANNING. Step 0 complete. Build waits for PM review of the ranked questions.
- **What was already done** Traced all 15 reported occurrences, the settings owner, callers, nearby skips and clamps, and the C10/C25 registry consequences. Isolated recall used `recall.py build --db .tmp/t93rc3/recall.sqlite` and the `hidden configuration limits`, `test slot fallback` and `language table ratchet` searches. The build indexed 258 files and 6,511 chunks. Removed the 12,513,280-byte database and empty owned directory. The host refused the recursive PowerShell sweep and the deferred Node tool. The scoped PowerShell source reads supplied the static evidence above.
- **What the next agent must do** Approve the settings and scope decisions, implement the consumer changes and run the attempt-1 checks after the explicit go. Runtime Configuration audit and all tests, mutants and lint are `not_run` in this planning turn.
- **What must not be repeated** Preserve C10 scanner scope and the zero-defect ceiling. Keep the pre-existing C16 pin failure and guarded Gemini JSON-depth witness visible. Leave the brief-excluded untracked module, live PM state, root ledgers and other worktrees untouched.

### Build approval and steps

PM approved Chunk 3 with slot ceiling 2 and missing-file count 1, mechanical C10 identity and anchor maintenance, and measurement of C25/C26. The extra siblings remain routed to follow-up as listed in the class sweep. The approved targeted run may invoke read-only `git ls-files` through repository tests.

1. Put eleven required keys in the existing workflow profile and wired the affected consumers. The three in-scope readers use the same reverse LF iterator and three independently configurable chunk sizes.
   Added consumer-level refusal and override witnesses. Slot refusal occurs before creating a claim or starting a child, and profile drift checks parse validated values.
2. Removed both language inventory thresholds, the noun-quote byte and raw-label filters, and the rerank fixture's ASCII proxy.
   Added regressions for both language defects, an escaped schema label in a large synthetic fixture, and explicitly named non-ASCII original and ASCII restored queries.
3. Reconciled the inventory. Removed the three old seek expressions, a vanished render-budget expression and its vanished test-only constant reference. Rekeyed four protocol rows and refreshed twelve surviving source-anchor rows.
   On the same post-edit source inputs, the prior language predicate yielded 2,267 keys and 16,015 entries. The current predicate yielded 3,766 keys and 17,757 entries. Against 978 registrations, missing keys increased from 1,319 to 2,818, stale keys stayed at 30, and registered rows grew from zero to three. Across all keys common to both scans, 19 grew. The registry edit is routed to the PM.
4. Started the approved foreground run under the root limiter with the worktree import probe and two pytest workers. The CI-shaped input excludes only the brief-identified untracked test before any source read.
   Scoped static checks use the repository settings for tests and the tooling E501 exemption. Strict whole-file mypy also exposes diagnostics in pre-existing test helpers outside the repository's configured mypy target.
5. The integration fixture exposed one collision: q6 uses the exact text returned by the restorer for `khong doi non la`. The scorer sees the same query string in both roles. Assign that exact shared identity the restored ordering in both calls and pin this case in the fixture regression.
   Ruff, formatting and Flake8 passed on the corrected test module. The single approved foreground run had already exited, so the fixture correction and added assertion have no pytest replay.

### Build completion report

- **C10** The seven ratchet nodes passed. The final scan of 1,902 Python modules before the fixture-only correction counted 1,582 scanned, 1,582 registered, zero missing, zero stale and zero defects. All 15 assignment defects disappeared and five old admitted occurrences disappeared with them. A syntax review of the fixture-only correction found no ordered comparison, numeric clamp, or folded constant change. The scanner, base registry and `DEFECT_CEILING = 0` remained unchanged.
- **Unit and mock-contract run** From the worktree, `& .tmp/t93rc3/run.ps1` called canonical Python 3.12.10 `-B <project>/tools/agent-workflow/test_slot.py -- <venv-python> -B -X faulthandler .tmp/t93rc3/run.py`. It asserted the worktree package origin and used `-q --tb=short -n 2 --dist=loadscope -p no:cacheprovider`, worktree `pythonpath` and an absolute scratch basetemp. The foreground run reported `2 failed, 405 passed, 1 warning in 336.26s (0:05:36)`. Selection covered the C10 module, all new setting/checker witnesses, existing live-log and usage snapshot cases, the workflow metrics and profile-consumer cases, non-runtime tool and edit-window profiles, config key effects, hash scopes/import closure, JSON depth and C16.
- **Failures** `test_rerank_pool_appends_whole_and_restored_candidates_and_scores_the_restored_prompt` failed at fixture construction on shared query text. The correction above replaced the exclusivity assumption. `test_off_mode_gate_bytes_equal_the_base_bytes` reproduced C16 at line 1094. Actual `4fa370fcb4459ce62497a8b9c68d5ed07034c2c9e92dac9491b7071aebf42d7f`, expected `49c757a3159881ba0db67e50d4c37d58d1a48d79fb653425a0ab19653a221224`. The warning is Starlette's deprecated AnyIO BlockingPortal alias.
- **Mutants** Seven of seven were killed in scratch-copy, focused child pytest processes within the same limiter invocation. They stopped the backward reader after one chunk, substituted the missing count for an invalid live slot count, made cache shrinkage inclusive, rejected an exact-fit render cut, restored the short-table skip, restored the large-set skip and restored the ASCII reranker proxy. Every child reported execution of its mutated source and one or more expected failed test nodes.
- **Static checks** `ruff check --no-cache` returned `All checks passed!`. `ruff format --check --no-cache` returned exactly `21 files already formatted`. After the fixture correction, the corresponding output was `1 file already formatted`. Flake8 passed on the five changed `tests/` files with repository settings and on the 16 tooling Python files with the tooling E501 exemption plus the repository E203/W503 ignores. Strict mypy `--follow-imports=silent` reported `Success: no issues found in 14 source files` across the changed tool code, the new workflow test and language scanner. The exploratory strict check on all 21 files reported 133 diagnostics in eight files before the final type cleanup, mostly existing test imports and untyped fixtures. Whole-file strict mypy for the older changed test modules remains open.
- **Cleanup and limits** No Git command was issued directly. A selected legacy pytest fixture initialized a disposable Git repo under its own basetemp. Windows marked its objects read-only, so scratch cleanup cleared the read-only flag on regular files confirmed inside the resolved task directory. The final removal reclaimed 6,941,752 bytes after partial cleanup; cumulative scratch writes were unmeasured. The targeted process and its seven mutation children exited. The work remains uncommitted.
- **`not_run`** The post-fix reranker pytest replay would need a new approved invocation. The guarded Gemini JSON-depth variant was deselected, and the repository-wide noun-quote scan was omitted to avoid opening live run ledgers. Full C25/C26 ratchet execution was replaced by a source inventory measurement because the PM owns registry expansion. Full suite, CI, GPU, providers, quality and performance were outside this slot run.

### Configuration audit

The override functions below are in `tools/agent-workflow/tests/test_chunk3_workflow_settings.py`. All passed in the foreground run. Every row also passed the corresponding missing and invalid parameterizations of `test_required_workflow_setting_refuses_at_the_consumer` (22 cases).

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| Cache prefix shrink cutoff | `SPEC.cache_miss_min_shrink_tokens` | Exact nonnegative int; both tools consume it | `memory_hooks.json` 4096 | `test_cache_threshold_is_shared_by_both_reports`; missing, negative | configurable |
| Worker live log chunk | `SPEC.worker_log_read_chunk_bytes` | Exact positive int; full backward search | `memory_hooks.json` 262144 | `test_three_log_consumers_recover_the_latest_qualifying_row`; missing, zero | configurable |
| Ownerless lock grace | `SPEC.worker_ownerless_lock_grace_seconds` | Exact positive int; validate before stale-lock action | `memory_hooks.json` 30 | `test_ownerless_grace_controls_reclamation`; missing, bool | configurable |
| Context nudge chunk | `SPEC.ctx_nudge_read_chunk_bytes` | Exact positive int; full backward search | `memory_hooks.json` 262144 | `test_three_log_consumers_recover_the_latest_qualifying_row`; missing, zero | configurable |
| PreCompact replace attempts | `SPEC.precompact_replace_attempts` | Exact positive int, counts total attempts; validate before note write | `memory_hooks.json` 40 | `test_precompact_retry_budget_controls_the_attempt_count`; missing, string | configurable |
| SessionStart cut minimum | `SPEC.session_context_min_cut_keep_chars` | Exact positive int fitting the unreserved room | `memory_hooks.json` 40 | `test_render_minimum_and_reserve_control_the_actual_output`; missing, exceeds room | configurable |
| SessionStart notice reserve | `SPEC.session_context_notice_reserve_chars` | Exact positive int below the total; same value used to render and calculate room | `memory_hooks.json` 160 | `test_render_minimum_and_reserve_control_the_actual_output`; missing, exceeds total | configurable |
| Archive report size | `SPEC.purge_archive_max_report_bytes` | Exact positive int and inclusive report threshold | `memory_hooks.json` 2097152 | `test_report_size_override_governs_archival`; missing, zero | configurable |
| Test-slot ceiling | `SPEC.test_slot_max_count` | Exact positive int; live ASCII decimal count must be within range | `memory_hooks.json` 2 | `test_slot_limits_are_applied_and_reported_by_drift_checker`; missing, zero and `test_invalid_live_slot_counts_never_acquire_or_launch` | configurable |
| Test-slot absent-file count | `SPEC.test_slot_missing_max_count` | Exact positive int within ceiling, used only on absent override file | `memory_hooks.json` 1 | `test_slot_limits_are_applied_and_reported_by_drift_checker`; missing, exceeds ceiling and `test_invalid_live_slot_counts_never_acquire_or_launch` | configurable |
| Codex session chunk | `SPEC.codex_usage_read_chunk_bytes` | Exact positive int; full backward search in each selected file | `memory_hooks.json` 1048576 | `test_three_log_consumers_recover_the_latest_qualifying_row`; missing, bool | configurable |

Schema keys, LF, UTF-8, ASCII decimal syntax, byte zero, SEEK_END, the minimum count of one, nanosecond/time conversions and renderer separators are protocol-bound. Lock identity and archive containment are safety-bound. The test fixture ages, event sizes, literal lengths, prompt text and ordinal scores are test-only. Existing sibling operational choices remain recorded as follow-up defects, including the retained PreCompact retry delay at `hooks/precompact_snapshot.py:37–38`. No model, artifact identity, provider or device values enter the changed path.

### PM integration

Replace `.github/workflows/agent-workflow-ci.yml:67` with the following line for CI coverage of the new consumer tests.

~~~powershell
          $tests = "test_tool_guard", "test_tool_monitor", "test_guard_config", "test_guard_settings", "test_eol_check", "test_worker_progress", "test_process_guard", "test_process_guard_consumers", "test_chunk3_workflow_settings" | ForEach-Object { "tools/agent-workflow/tests/$_.py" }
~~~

Update the final sentence of `tasks/AGENT_BRIEF_FOOTER.md:16` to the wording below. The current wording is expected to produce two drift findings against the new validated profile.

> It allows 2 test commands at once (`.tmp/pm-state/test-slots/max`, else 1). Use the limiter for every test run.

### Build handoff

- **Current status** TESTING. C10 passed and the 15 fixes are present. The post-fix reranker fixture needs a replay before acceptance.
- **What was already done** Completed the eleven-row audit, measured the C25/C26 expansion, ran the single foreground selection and seven mutants, and removed owned scratch.
- **What the next agent must do** Run the two reranker witness nodes in a newly approved invocation, apply the workflow and footer changes above, and route C25/C26 and C16 with their measured evidence.
- **What must not be repeated** Preserve the C10 scope and zero-defect ceiling. Leave the C25/C26 registry expansion and C16 pin rebind to their owners. Keep the excluded untracked module and live state out of local verification.

## Chunk 3 QA round 1

R-261. **Step 0, PLANNING.** The Gemini review requests F-01 and F-02 as blocking, F-03 through F-05 as follow-up checks. The PM supplied a torn Codex receipt on line 2 and a custody refusal on 2026-11-23 12:59. The live receipt was not opened in this worktree.

### Unknowns and failure modes

- A pathname is mutable after inspection. A stale reclaimer can unlink a successor. Moving aside an active claim and later restoring it also leaves a gap if another process can acquire the name meanwhile. Slot acquisition, reclamation, restoration and release need the same stable namespace lock. A unique aside name alone provides no mutual exclusion.
- Exclusive creation publishes an empty file before the header write. A live owner may be about to write, a short write may leave a partial header, and a crash may strand it. Grace applies only to ownerless records. Permission errors, incomplete liveness observations and path redirection must preserve ownership. Existing owner headers and UTF-8 working directories must be readable on both platforms.
- Text append and a single binary write do not establish a platform-independent whole-record guarantee. Short writes, a producer dying during a write, or a reader opening a concurrent intermediate state must remain visible. Changing the Codex guard or any code it delegates to changes its trusted launch fingerprint and can invalidate existing qualification.
- Mailboxes have a second concurrency boundary. Their consumers remove a pending name by atomic rename and their producers use append or read-modify-replace. A producer can otherwise append to a file already claimed by a reader, or republish text the reader just delivered. Whole-file replacement alone does not serialize read-modify-write.

### Ranked PM questions

1. **Scope for proved siblings.** Approve migrating the 10 shared append sites in the table to one cross-process primitive. For both mailboxes, put publishing and the paired rename claim under the same stable lock. Keep the supervisor poll's snapshot and event-deduplication transaction and the PowerShell heartbeat lifecycle in separate tasks unless the PM expands scope. The table names the existing generation/ownership contracts the QA build should preserve.
2. **Lock configuration.** Propose `test_slot_ownerless_lock_grace_seconds: 30`, matching the current tracked worker grace, plus `shared_file_lock_timeout_seconds: 5` and `shared_file_lock_retry_milliseconds: 50` in the existing workflow profile if the common mutex needs a bounded retry loop. These last two values are proposed and unmeasured. The tracked Codex hook timeout is 20 seconds. Validate overrides/refusals and measure contention in scratch before treating these values as qualified. Define one per-operation deadline and preserve each caller's outer deadline and failure contract.
3. **Rollout and evidence.** Drain legacy test-slot callers before enabling the new namespace protocol. Include the shared primitive and any newly consumed settings in Codex trust inputs. Existing native hook qualification stays stale pending PM-owned requalification. Keep the historical receipt immutable and route custody recovery as a separate evidence decision.

### Research evidence

| Question | Primary source | Read / evidence |
| --- | --- | --- |
| Is a full JSONL record atomic with one append on Windows? | Installed Python `pydoc os.write`; [Microsoft CRT _open/_wopen](https://learn.microsoft.com/en-us/cpp/c-runtime-library/reference/open-wopen); [Win32 WriteFile](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-writefile) | Installed raw help specifies a bytes write to a descriptor and supplies no record guarantee. The CRT contract documents positioning at EOF before each append write. Microsoft documents no general multi-sector atomic-write guarantee outside a transaction. The linked contracts should be checked from a permitted local copy before code if available. Record-size atomicity is unmeasured and is unnecessary with serialization. |
| Which existing native lock pattern is available? | Installed Python `pydoc msvcrt.locking`; `cli_worker.py:844–872`; [Python msvcrt.locking](https://docs.python.org/3.12/library/msvcrt.html#msvcrt.locking), [fcntl.flock](https://docs.python.org/3.12/library/fcntl.html#fcntl.flock) | Installed help confirms byte-range locking at the file position and permits a range beyond EOF. Repository code already pairs nonblocking `LK_NBLCK` with `flock` on a stable file. Source-verified. Contention behavior in the candidate remains unmeasured. |
| What must the receipt reader preserve? | `codex_hooks.py:83–96,168–211,364–439`, `hooks/codex_guard.py:422–459,502–529,550–572` | Raw source. Malformed, wrong-thread, failure, duplicate and inconsistent image receipts fail before custody. New filesystem dependencies must be covered by the trust digest. Preserve that authority and ensure incomplete final records are also refused. |
| Which observed case failed? | `.tmp/c10defqa-review.md` and the PM's 2026-11-23 12:59 witness | Review read in full. F-01 and F-02 reasoned from exact paths. F-03, F-04 and F-05 source-verified. Torn receipt is PM-measured and not independently read. |

### Configuration impact

The `tools/agent-workflow/memory_hooks.json` profile and `memory_hooks_config.py::SPEC` own any approved grace or common mutex wait settings. Use exact positive integers with consistent deadline/retry units. Missing or invalid values refuse the dependent operation, and configured values must change observed timing under a deterministic clock. Existing `test_slot_max_count` and `test_slot_missing_max_count` remain required and retain their values. `codex_profiles.json` hook timeout remains the outer execution budget. Keep existing mailbox and ledger destinations and validated containment. Sidecar naming, one-byte lock extent, binary flag, UTF-8 BOM handling, exact LF serialization and identity comparison are protocol-bound. Native identity and root-owned lock validation are safety-bound. No model/provider/device, credential or inference configuration is affected.

### Shared-file class sweep

Scope was the Python entry points and hooks and PowerShell workflow tools. Searched for append modes, exclusive creates, OS locking, rename and replace, paired readers, and lock cleanup. Paths below are relative to `tools/agent-workflow/`.

| Writer or claim site | Disposition |
| --- | --- |
| `test_slot.py:42–55,85–106,115–122` | F-01, F-02 and F-05 implemented. A namespace mutex spans inspection, rename/recheck, acquisition and generation-bound release. Witnesses: `test_unicode_slot_claim_can_be_reacquired`, `test_reclaim_and_successor_publication_share_the_namespace_mutex`, `test_reclaim_preserves_live_or_uncertain_claims`, `test_delayed_release_cannot_remove_a_successor`, `test_short_slot_header_leaves_no_claim`, `test_slot_capacity_accepts_utf8`, `test_slot_capacity_refuses_junk_and_other_encodings`. |
| `hooks/codex_guard.py:455–458,514–529,555–561` and `codex_hooks.py:364–400` | All three writers converge on `append_receipt`. Reader scans complete LF records under the same mutex before custody. Witnesses: `test_process_receipt_appends_are_complete_and_measure_contention`, `test_bad_receipt_refuses_before_custody`, existing model request/image/failure contract nodes, and `test_receipt_dependencies_are_bound_to_codex_trust`. |
| `cli_worker.py:513–517,2195` and `usage_snapshot.py:310–313` | Waiver and turn-usage records use the common append path. Witness: `test_ledger_waiver_and_guard_diagnostics_use_the_destination_mutex`. |
| `hooks/process_guard.py:1151`, `hooks/tool_guard.py:1272,1293`, `hooks/tool_monitor.py:180` | Four append sites share `process_guard.append_diagnostic`, with one destination mutex per call and the original best-effort I/O contract. Witness: `test_ledger_waiver_and_guard_diagnostics_use_the_destination_mutex`. |
| `supervisor_events.py:114–136,155–165` and `hooks/ctx_nudge.py:243–262` | PM event sizing and publication share the claimant mutex. `test_mailbox_publish_and_claim_linearize[*-pm]` exercises both orders. The poll seen-snapshot/deduplication transaction is separately routed, tests `not_run` in this QA. |
| `cli_worker.py:2613–2651` and `hooks/ctx_nudge.py:217–239` | Worker mailbox merge and rename share a mutex. Lock order is registry then mailbox. Delivery reads the unique claimed name after unlock. Witnesses: `test_mailbox_publish_and_claim_linearize[*-worker]`, `test_notify_queues_and_appends_for_a_busy_worker`, `test_parallel_hooks_deliver_the_message_exactly_once`. |
| `cli_worker.py:844–932,997–1009` | Existing registry generation and mutex retained. `test_notify_queues_and_appends_for_a_busy_worker` uses the production registry wrapper. Registry-specific concurrency replay `not_run`, outside Q1. |
| `worktree_acl.py:136–177`, `cli_worker.py:1615–1688` | Retained the separate exclusive lease and explicit recovery contract. An interrupted lease publication remains with the lease owner. Lease-specific replay `not_run`, outside Q1. |
| `hooks/codex_guard.py:408–417`, `codex_hooks.py:480–502`, `cli_worker.py:1858–1861,1954–1957,2062–2063` | One-shot existence marker, create-only image publish and owned per-turn writes. Existing image and failure tests cover the first two through the receipt entry point. Per-turn log replay `not_run`, outside Q1. |
| `hooks/precompact_snapshot.py:175–196`, `hooks/worker_progress.py:135–150`, `hooks/ctx_nudge.py:123–133`, `hooks/tool_health.py:58–69`, `hooks/tool_monitor.py:111–118`, `hooks/pm_invariants.py:503–507` | Routed PreCompact in-place exhaustion and remaining snapshot read-modify-write races separately. The F-03 case in `test_required_workflow_setting_refuses_at_the_consumer` calls `main()` and checks zero exit, diagnostics and absence of note or staging files. Other snapshot-specific replay `not_run`, outside Q1. |
| `pm-supervisor.ps1:38–53,182` | Routed heartbeat atomicity and cleanup ownership separately. PowerShell supervisor replay `not_run`, outside Q1. |
| `cli_binary.py:571–573`, `recall.py:519–522`, `run_approval_gate.py:183`, `codex_hooks.py:343–359`, `agy_hooks.py:120–122`, `codex_backend.py:1189,1493–1495`, `agy_backend.py:688`, `gemini-launch.ps1:43`, `gemini-review.ps1:44,62–63` | Whole-artifact publication or owner-local metadata. Existing Codex hook contract nodes exercise policy preparation. Other launcher metadata replay `not_run`, outside Q1. |

### Attempt-1 plan and finish line

1. Build one standard-library stable-file mutex and locked append path. On Windows use native byte-range locking and binary descriptors, and on Linux use flock. Lock acquisition must distinguish contention from other errors. Use each validated deadline and avoid unlinking mutex sidecars during their usable lifetime. Confirm path containment, file identity and isolated hook imports. For a receipt, encode the entire JSON plus LF before opening it and call `os.write` exactly once via a binary `O_APPEND` descriptor inside the mutex. Treat a short write as failure and keep the receipt reader serialized and fail-closed on any malformed or unterminated record.
2. Keep slot headers readable across upgrades. Write UTF-8 through the exclusive fd. Treat nonpositive or invalid PIDs as ownerless without querying them, and preserve the claim when liveness cannot be determined. Bind read identity and contents to one descriptor. Under the same namespace mutex, rename the judged stale claim to a unique aside path, verify the moved identity and recheck staleness before unlinking the aside. Hold the mutex through successor claim acquisition. On failure restore only without overwriting a successor and report a restoration failure. Release compares the original claim identity under that same mutex. Read live capacity with UTF-8-sig and retain the existing ASCII decimal grammar.
3. Add the required tests. F-01 uses a Unicode cwd and two clean sequential acquisitions. F-02 uses deterministic barriers between stale judgement, rename and successor acquisition with explicit proof that the competing process cannot seize a transient vacancy, and that delayed release cannot remove the successor. Include live/unknown owners, young and aged empty/corrupt claims, failed header publication and a missing/invalid grace. F-05 exercises UTF-8 with and without BOM plus invalid bytes, UTF-16, decimal lookalikes and junk. Receipt coverage uses isolated real subprocess appenders with mixed launch-bound context/image/failure shapes, records over an OS sector, exact counts and IDs, a short-write fault, and refusal of a torn receipt before any custody action. Check the mailbox and other append callers with focused serialized-write and rename interleavings. F-03 uses `hook.main() == 0`, diagnostic output and no note or staging file. F-04 exercises all invalid scalar types at the shared schema and preserves zero only for fields that admit it.
4. Run one foreground `.tmp/t93rc3/run.ps1` with the canonical limiter, 90-minute-or-longer limiter allowance, absolute scratch, confirmed worktree import, `-n 2` and `-p no:cacheprovider`. Select the QA nodes, both reranker witness nodes pending from the previous turn, C10, config profiles and key effects, evidence/import closures, JSON depth and digest pins. Keep the named untracked module unopened. Kill 3–6 focused scratch mutants that recreate the Unicode/write failure, the stale release race, the BOM refusal or concurrent/short receipt failure. Run scoped Ruff, format, Flake8 and mypy, report baseline failures explicitly, reconcile only actual C10 occurrence deltas, finish the audit with measured override/refusal results, and remove owned scratch. No live hook or PM-state read is required.

### QA Step 0 handoff

- **Current status** PLANNING. This QA brief uses the Step 0 approval gate.
- **What was already done** Read the full review and inventoried shared writers and claimants. Source-audited the slot race and trust/reader dependencies. The isolated Recall scratch creation was rejected by the host pre-tool review, so Recall execution was `not_run`. No runtime, config or test file was edited.
- **What the next agent must do** Confirm the ranked scope and settings decisions, then implement one attempt and execute the checks above.
- **What must not be repeated** Preserve zero-defect C10 coverage, strict receipt parsing and evidence custody. Keep live state, the excluded file and unrelated processes out of local work.

### QA round 1 GO

- The PM approved Q1–Q3 for this attempt. The three required fields in `memory_hooks_config.py::SPEC` and `memory_hooks.json` are `test_slot_ownerless_lock_grace_seconds=30`, `shared_file_lock_timeout_seconds=5` and `shared_file_lock_retry_milliseconds=50`. The original Configuration impact above applies. The lock retry and timeout qualify locally only after a contention measurement. The existing Codex hook timeout remains the outer deadline.
- Scope includes append serialization, both mailbox claim pairs, slot namespace ownership and the receipt reader. The namespace invariant is that cooperating processes only mutate a claim while holding its stable mutex, and may remove a claim only after verifying ownership or staleness on the moved file's identity. Store sidecars alongside their data in the existing owned state directories.
- Routed separately per PM scope: supervisor poll seen-snapshot/dedup transaction (`supervisor_events.py:149–165`), PowerShell heartbeat/cleanup (`pm-supervisor.ps1:38–53,182`), PreCompact in-place fallback (`hooks/precompact_snapshot.py:175–196`) and remaining snapshot read-modify-write races (`hooks/worker_progress.py:135–150`, `hooks/ctx_nudge.py:123–133`, `hooks/tool_health.py:58–69`, `hooks/tool_monitor.py:111–118`, `hooks/pm_invariants.py:503–507`).

### QA implementation steps

1. Added the Python standard-library sidecar mutex, binary append and checked whole-mailbox replacement to `shared_file.py`. Existing producers and consumers keep their owned destinations.  
   Added the three lock settings to the required workflow schema. The receipt helper binds the code and profile into the host fingerprint and uses the hook's entered deadline for the observer and its failure path.
2. Serialized slot transitions and preserved the original UTF-8 PID/timestamp/cwd line with a generation token on the next line. The reclaimer moves only a stale identity, checks it again, and restores atomically under the namespace mutex if the second judgement changes.  
   A timeout or unknown liveness preserves a claim. UTF-8 BOM input is accepted for capacity and non-ASCII digits remain refused. Windows `OpenProcess` and `GetExitCodeProcess` use typed handle and DWORD contracts.
3. Added deterministic slot and mailbox interleavings, real isolated receipt appenders, short write/custody refusal tests, profile overrides, F-03 and the F-04 scalar matrix.  
   Updated legacy mailbox assertions to expect the stable sidecar, and made their test state explicitly scratch-local. Refreshed nine C10 source anchors and registered the nanosecond unit conversion.
4. Prepared `.tmp/t93rc3/run.ps1` with the canonical limiter, two pytest workers, absolute scratch and worktree import assertions.  
   The first launcher stopped before worker startup because Windows' subprocess audit event supplied a null executable field. The corrected scratch harness checks the command line in that case. No pytest test or mutant ran in the aborted launch.

### QA configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| Test-slot ownerless grace | `memory_hooks_config.py::SPEC.test_slot_ownerless_lock_grace_seconds` | Exact positive integer. Wall-clock age applies only to ownerless claims, with missing or invalid values refused before creating slot state. | `memory_hooks.json` 30 s | `test_ownerless_grace_override` uses an 8 s claim with 12 s and 7 s thresholds. `test_missing_or_invalid_new_setting_refuses_before_the_claim`. | configurable |
| Shared mutex acquisition budget | `SPEC.shared_file_lock_timeout_seconds` | Exact positive integer. Per-operation monotonic deadline bounded by a supplied outer deadline. | `memory_hooks.json` 5 s | `test_lock_timeout_and_retry_overrides_respect_the_outer_deadline` uses 2 s and 3 s and a 1.25 s caller deadline. Missing/invalid consumer and all-shapes schema tests. | configurable |
| Shared mutex retry interval | `SPEC.shared_file_lock_retry_milliseconds` | Exact positive integer. Sleep consumes at most remaining operation budget. | `memory_hooks.json` 50 ms | Same override node uses 750 ms and 500 ms. Missing/invalid consumer and all-shapes schema tests. | configurable |
| Test-slot count ceiling | `SPEC.test_slot_max_count` | Exact positive integer. Validate decoded ASCII decimal live count against configured ceiling. | `memory_hooks.json` 2 slots | `test_slot_limits_are_applied_and_reported_by_drift_checker`, `test_invalid_live_slot_counts_never_acquire_or_launch`, F-05 encoding cases. | configurable |
| Test-slot absent-file count | `SPEC.test_slot_missing_max_count` | Exact positive integer bounded by ceiling. Fallback applies only to missing max file. | `memory_hooks.json` 1 slot | `test_slot_limits_are_applied_and_reported_by_drift_checker`, existing missing/invalid consumer cases. | configurable |
| Codex outer hook deadline | `codex_profiles.json::runtime.hooks.timeout_seconds` | Existing positive integer launch option. Single start captured for both main and failure append attempts. | `codex_profiles.json` 20 s | Existing hook option admission. New deterministic outer deadline case tests the remaining budget. | configurable |
| Record and platform wire values | Standard library and existing workflow formats | UTF-8 with LF for new records, legacy BOM read at stream start, binary `O_APPEND`, one write with exact byte count, native byte-range offset zero and length one, native PID width and status codes, ms and ns conversions. | N/A | Receipt, slot PID property, short write and encoding cases. | protocol-bound |
| Stable file identity and namespace | Host-owned workflow directories and existing profile paths | Refuse linked, reparse or nonregular descriptors and hard-linked destinations. Slot ownership compares filesystem identity and generation bytes. The fixed mutex, slot, aside, claim and staging suffixes identify protocol files. | N/A | Slot and mailbox interleavings, receipt custody refusal and trust input cases. | safety-bound |
| Guard log diagnostic shape | Existing log schema and size envelopes | Unchanged command fragments (300), reason list (5), traceback tail (2000), timestamps and UTF-8. The best-effort writers retain the existing I/O failure contract. | N/A | `test_ledger_waiver_and_guard_diagnostics_use_the_destination_mutex`. | protocol-bound |
| Fixture durations, IDs and record sizes | Scratch QA | Named peers and bounded waits. Synthetic payloads only. | N/A | `test_shared_file.py`. | test-only |

The pre-existing 15 s slot-availability poll is outside the three approved settings. This QA changes no inference, model, provider, endpoint, device, concurrency topology, or cache configuration. Source verification used the installed Python 3.12.10 environment and the primary-source contracts in the research table. The target-specific `fcntl.flock` path awaits Linux CI.

### QA integration

- PM integration owns the change to `.github/workflows/agent-workflow-ci.yml`. Replace the `$tests` assignment with:

  ```powershell
  $tests = "test_tool_guard", "test_tool_monitor", "test_guard_config", "test_guard_settings", "test_eol_check", "test_worker_progress", "test_process_guard", "test_process_guard_consumers", "test_chunk3_workflow_settings", "test_shared_file" | ForEach-Object { "tools/agent-workflow/tests/$_.py" }
  ```

- Drain legacy test-slot callers before enabling the namespace protocol. After merge, requalify Codex native hooks against the new fingerprint. Stable sidecars stay for the lifetime of their namespaces. The historical receipt is immutable.

### QA completion report

- **Unit and mock contract.** The one worker-executed foreground run used `& .tmp/t93rc3/run.ps1`, which invoked `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/test_slot.py -- <venv-python> -B -X faulthandler .tmp/t93rc3/run.py`. The limiter reported waiting for one slot. Python 3.12.10 asserted the worktree `src/image_correction/__init__.py` origin on the controller and both workers. Pytest options were `-q --tb=short -n 2 --dist=loadscope -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=<worktree>/.tmp/t93rc3/pytest`. The whole pass reported `3 failed, 439 passed, 1 warning, 46 errors in 306.52s (0:05:06)`. The earlier aborted launcher executed zero pytest tests and zero mutants.
- **Passing scope.** All 42 new shared-file cases passed. F-03 passed both missing and invalid consumer cases. F-04 covered 41 integer settings, eight bad shapes per setting and all zero boundaries. Both reranker nodes, the changed mailbox consumers, selected profile checks, config key effects, hash scopes/import graph and remaining JSON-depth checks passed.
- **Open verification.** Forty-three legacy Codex cases stopped at fixture setup when `World` tried to write a synthetic `.secrets/README.md`; their hook behavior is `not_run` in this pass. The scratch audit hook also refused C10's recursive enumeration during two test calls and one setup, and its teardown reporting caused two subsequent error reports. A clean pytest replay of those C10 nodes remains open under the one-run limit. The Gemini JSON-depth variant was deselected due to its synthetic credential path. C16 reproduced the prior digest failure, actual `4fa370fcb4459ce62497a8b9c68d5ed07034c2c9e92dac9491b7071aebf42d7f`, expected `49c757a3159881ba0db67e50d4c37d58d1a48d79fb653425a0ab19653a221224`.
- **C10 static verification.** `& .tmp/t93rc3/static.ps1 audit` ran the repository comparison scanner without executing pytest or reading the brief-excluded module. Measured 1,904 Python modules, 1,583 scanned occurrences and 1,583 registered, with zero missing, stale, defects, invalid anchors or unanchored files. The test scanner and its zero-defect ceiling were preserved. The approved CI-shaped source census required no protected-directory omission.
- **CPU filesystem contention.** Eight isolated Windows subprocesses appended 32 launch-bound synthetic receipts each. Verified 256 distinct turn IDs and valid LF-delimited JSON, with records 18,645–18,657 bytes each. Measured lock acquisition from entry to protected section, including profile load and descriptor checks, at p50 2.33625 ms and maximum 356.2259 ms. Producer elapsed time from release of the start gate to collection was 0.5774175 s. The provisional 5 s lock budget and 50 ms retry interval were used.
- **Mutation.** Five of five scratch-copy mutants were killed inside the same limiter invocation, each with exit 1 and its intended assertion. ASCII claim header hit `UnicodeEncodeError`, blind release deleted the successor and hit `FileNotFoundError`, ASCII capacity rejected a UTF-8 BOM, ignored short writes failed the expected refusal, and accepting a missing receipt terminator failed the pre-custody refusal.
- **Static checks.** `ruff check --no-cache` returned `All checks passed!`. `ruff format --check --no-cache` returned exactly `16 files already formatted`. Flake8 returned zero using the workflow E501 exemption, E203/W503 and per-file E402 for the existing isolated import setup. Strict `mypy --follow-imports=silent` returned `Success: no issues found in 16 source files`. Typed two older mailbox test fixtures to meet the changed-file check.
- **Limits and cleanup.** Both foreground launchers and all test peers exited. Removed 25,488,158 bytes of owned scratch without descending into links. Cumulative bytes written were unmeasured. Linux, Git/CI delivery, native hook requalification, full suite, GPU, model and provider work are `not_run`. Work is uncommitted.

### QA round 1 handoff

- **Current status** REVIEWING. Shared-file implementation and QA regressions passed. The broader run has the stated fixture, C10 harness and C16 results.
- **What was already done** Migrated ten append sites and both mailboxes, fixed F-01 through F-05, bound Codex trust, measured contention and audited C10 with zero defects.
- **What the next agent must do** Apply the exact CI line above, run the C10 pytest nodes and Codex fixture coverage in CI, drain legacy slot callers and requalify native Codex hooks after merge. The PM owns the separately routed races and the C16 digest.
- **What must not be repeated** Preserve the historical receipt, prior trust evidence status and C10's zero-defect gate. Future scratch audit guards must handle a null Windows subprocess executable and distinguish source enumeration from protected paths before pytest starts.

## Chunk 3 QA round 2, native process dispatch

### Task brief

- R-261. Fix the reproduced P2 and the other process-dispatch instances in `tools/agent-workflow/` in one attempt. The PM's 2026-11-23 14:11 replay recorded 794 passed, 1 failed and 1 skipped. The preceding Gemini re-review reported zero findings in `.tmp/c10fixqa-review.md:121` and approved at line 327. The PM owns the outstanding C16 digest and delivery.
- Done check: the untouched Codex regression and new liveness cases pass, unknown liveness preserves claims, and the two targeted mutants are killed. Use one foreground `.tmp/t93rc3/run.ps1` verification pass through the canonical limiter, at most two workers, and report Ruff, Ruff format, Flake8, mypy, exact results and owned scratch bytes removed. Honor the brief's worktree write scope and exclusions.

### Step 0

**Unknowns and failure modes.** `_inspect` screens serialized PID tokens, but it is upstream of `_alive`, not an invariant at the OS boundary. `test_slot.py:31` derives PID width from a mutable descriptive string at import and `:73` independently chooses the backend from the string at call time. The existing Windows regression substitutes a POSIX module-local view and calls `_alive(-1)`, so `:95` reaches the fake signal function. Guarding invalid PIDs alone leaves valid PIDs vulnerable to misdispatch. The same trigger selects the wrong worker process identity or ownership/termination path in the sites below. Audit kill paths for stale ownership and ambiguous access failures; the latter must retain a slot claim. The old launcher is absent at `.tmp/t93rc3/run.ps1`. A prior worker saw 43 synthetic credential-fixture errors and C10's fixture-enumeration refusal (`:642` above). Several existing worker/ownership test doubles select a platform through mutable module strings.

**Ranked PM questions.**

1. Process scope and test compatibility. Proposed: include the live dispatch rows below, preserve test-only injected adapters and migrate affected test doubles to an explicit module-local native fact. Keep the regression at `test_cli_worker_codex.py:1609–1620` byte-identical. Bind runtime behavior to Windows capability presence and keep serialized platform metadata compatible.
2. Replay scope. Proposed: run the whole Codex module only if the fixture is permitted. Under the prior `World` restriction use the existing fixture-free regression, `test_shared_file.py`, `test_chunk3_workflow_settings.py` and focused process adapter tests. Use the brief's requested config, hash, JSON depth, digest and import test sets where permitted. Delegate any Git-dependent C10 replay and the excluded fixture cases to the PM, with exact `not_run` entries.

### Research required before code and evidence

| Question | Primary source | Read | Finding | Class |
|---|---|---|---|---|
| How does the failure reach the OS boundary? | `test_slot.py:31,72–100,108–128`; `tests/test_cli_worker_codex.py:1608–1620` under `tools/agent-workflow/` | Raw worktree code; PM replay count supplied in the brief | The test patches module-local views and uses a signal canary. The parser's range check is absent from the direct liveness call. The `is False` check in `_stale` preserves `None`. | source-verified; PM replay |
| Which OS facts and widths govern dispatch? | Same worktree `cli_worker.py:40–42,520–552`, `test_slot.py:28–31,77–95`, and `owned_process_tree.py:26–29,181–188`. Reference contracts: [Python 3.12 os.kill](https://docs.python.org/3.12/library/os.html#os.kill), [Microsoft OpenProcess](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-openprocess), [Microsoft GetExitCodeProcess](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getexitcodeprocess). | Raw existing implementations and regression. Online references were not fetched in this no-network brief. | Match the existing capability check. Windows queries a DWORD PID with a typed handle and closes it after the query. POSIX signal zero accepts a signed PID. A negative POSIX PID can address a group, and Windows ordinary `os.kill` sends a termination status. | source-verified code; platform contracts cited for reference |
| How do worker callers handle uncertainty? | Same worktree `cli_worker.py:593–608,636–677,699–714,951–965`; `hooks/pm_invariants.py:167–192` | Raw | Worker identity maps unreadable observations to `UNKNOWN`. Legacy lock handling also uses boot time. A PID validation refusal must never authorize signalling an unrelated process. | source-verified |
| What does a change to native adapters invalidate? | Same worktree `codex_hooks.py:100–109`, `agy_backend.py:374–381` and round 1 integration above | Raw | Ownership and native-authority code is part of host trust fingerprinting. Requalification follows any bound byte changes and belongs to PM integration. | source-verified |

### Configuration impact

No new or changed operator setting. Process API dispatch, admissible kernel PID range and refusal of unprovable ownership follow the native host and wire contracts. The existing positive `memory_hooks_config.py::SPEC` values in `memory_hooks.json:44–48` continue to govern slot maximum 2, missing-file capacity 1, ownerless grace 30 s, mutex timeout 5 s and retry 50 ms. `test_slot._stale` still owns the distinction between uncertain liveness and ownerless grace. The `hooks/guard_config.py` `native_taskkill` command and timeout remain profile-sourced, with the same native authority, state directory and ownership validation. No change affects model/provider/endpoint/device/dtype, RAM/VRAM, worker capacity/batch, inference parameters, destinations, cache/temp/output paths, or launch/teardown budgets. The post-build audit will record each touched behavior and its verification.

### Process class sweep before the fix

Searched workflow scripts for `os.kill`, signal and group variants, `OpenProcess`, exit/identity calls, native process queries, process-control methods, `sys.platform` and `os.name`. The rows refer to pre-edit line numbers relative to `tools/agent-workflow/`.

| Site | Disposition |
|---|---|
| `test_slot.py:31,72–100,108–128` | Fix the repeated platform selection and enforce exact integer, positive and platform-width PID checks before either backend. Preserve typed `OpenProcess` and `GetExitCodeProcess`, explicit absence and unknown results. Retain `_inspect` wire validation and the claim-preserving `is False` predicate. |
| `cli_worker.py:42,520–552,593–608,625–677,699–714,753–792,1845–1874` | Reuse `NATIVE_WINDOWS` for identity, boot query, tree stop, worker launch and POSIX session creation. Validate PID at the signal/native query ingress, including direct helpers, and keep unknown identity distinct from absence. Standalone termination must validate before performing identity lookup or signalling. Preserve ownership proof and the verified Windows job stop path. |
| `cli_worker.py:182,1494,1571,1639` and `agy_backend.py:25,361,445,659`, `codex_backend.py:27,1289` | Interpreter discovery and platform metadata use a separate representation from OS process dispatch. Agy gating and Codex reader selection already capture the platform at import. Reconcile the CLI worker receipt comparisons and writer with the owned-tree import-time platform fact if the two representations link a single ownership receipt. |
| `owned_process_tree.py:139–145,183–190,240–264,482–498,528–543,611,646,668–710,772–822` | Fix runtime-selected Windows Job versus POSIX dispatch, preserving explicit fake adapter injection. Validate Windows witness PIDs before `OpenProcess` and POSIX group identifiers before group query or signal. Owned-handle/job operations stay bound to the original child and its established ownership. |
| `native_authority.py:89–116,247–255,296–299,345,384–390,410–429,562–585` | Stabilize platform branches used by native helper authorization and execution, including the host-SID path into `OpenProcessToken`. Retain installation, principal and environment enforcement and the controlled runner's provenance checks. |
| `hooks/pm_invariants.py:167–192,224,248–289` | The record reader delegates identity to `cli_worker`. Stabilize the native command-line process inventory selector and its creation flags. The line 224 regex case rule does not call a process API. |
| `shared_file.py:103–108`; `purge_tmp.py:125,225–232`; `usage_snapshot.py:203–221,270` | Shared-file selection acquires a filesystem lock only. Purge delegates busy-worker status and its local platform selector removes a link. Usage snapshot's injected/default subprocess reads usage and has no local liveness/termination selector. |
| `codex_hooks.py:337–339,509–515`; `codex_hook_probe.py:35–49,133`; `worktree_acl.py:287`; `cli_binary.py:105,121,195,211,358` | Shell command generation, filesystem publication, ACL checks and executable discovery use platform metadata. ACL/probe subprocess lifetime goes through the controlled runner above. These sites do not select a process liveness or termination backend. |
| `agy_hooks.py:100–102`; `hooks/agy_guard.py:49,113–115`; `hooks/codex_guard.py:95,306`; `hooks/process_guard.py:778–820,1106`; `hooks/shell_targets.py:30`; `hooks/tool_health.py:161` | These branches quote, parse, classify or describe commands or paths. The process guard validates PID syntax without executing the commands. |
| `pm-supervisor.ps1:42,70,87` | Reads its own start time and times out its own freshly started status children through their process objects. There is no mutable Python platform selector or untrusted PID at these calls. |

One additional scoped shell search and one multi-range read were refused by the host hook. Neither was retried. The sweep uses the successful scoped source searches and reads above.

### Plan and checkable finish line

1. After PM plan read, apply the native-platform and PID-input invariant to each live dispatch site above. Preserve claim and identity fail-closed handling and platform-neutral receipt shape. Compare the final source sweep to the pre-edit rows and classify modified literals/config paths.
2. Add the four required direct `_alive` cases (`-1`, `0`, `PID_MAX + 1`, `True`) under patched local strings with both OS adapters guarded. Add a valid PID case under the same pretended POSIX view using a typed Windows query double. The valid PID case must kill the call-time-branch mutant even after the invalid-input guard is correct. Cover unknown native results and representative sibling dispatch through canaries or owned test doubles, without signalling a real unowned process. Preserve the existing Codex regression.
3. Recreate the worktree scratch launcher, assert the `.venv` interpreter/pip and worktree `image_correction` origin, set isolated cache/temp/Hypothesis paths and run one foreground limiter command with `-n 2 -p no:cacheprovider`. Run 2 scratch-copy mutants of the changed lines (mutable branch and removed nonpositive guard), requiring the expected assertion and exit 1 for each. Record the exact pytest selections and counts, Ruff output, exact format output, Flake8 and mypy. Clean owned scratch with verified in-worktree paths and byte count.

### Configuration audit

Pending implementation and tests. No runtime changes have been made in this Step 0 turn.

### Handoff

- **Current status** PLANNING. The fresh QA round is waiting for the explicit plan read required by the supplied Step 0 footer and `PM_WORKFLOW_RULES.md:22`.
- **What was already done** Traced the PM-reproduced P2 and recorded the source class sweep, proposed process boundaries and Configuration impact. No runtime/test edits or executions.
- **What the next agent must do** Read the Step 0 plan and reply with GO for the build scope. After GO, implement the native-dispatch invariant and complete the named verification and audit in one attempt.
- **What must not be repeated** Keep the existing Windows test and C10's zero-defect gate. Do not use mutable platform strings to select a live process backend or treat an uncertain query as a dead owner.

### QA round 2 GO and steps

- PM approved Q1 and Q2. This round covers the five audited runtime modules and the associated test adapters. The PM owns Codex requalification, the `World` fixtures and the Git-dependent C10 replay.
1. Applied native platform selection to process queries, ownership, termination, worker launch and helper inventory. Retained the existing platform string in receipt metadata, captured independently of dispatch.
   Enforced bounded positive integer PIDs before liveness/termination API calls. Kept uncertainty explicit in both liveness helpers and preserved the claim/identity handling at their callers.
2. Added `test_native_process_dispatch.py` canaries for the direct slot API, worker identity/stop, owned-tree dispatch and PID entry, native authority and the PM process inventory. Migrated eight legacy fixture modules from platform strings to the explicit boolean seam.
   Verified the untouched Codex regression file SHA-256 is `38a5fa939b212949d777f4ce3bb5771640df092895cfc75cc4575a9f79376f5d` before and after the build.
3. Recreated `.tmp/t93rc3/run.ps1` and `run.py`. The foreground root limiter has been started once and reported waiting for one of one slots.
   Completed static checks while queued and inspected the trust-bound line and C10 anchor changes below.

### Final class disposition and witnesses

Paths are relative to `tools/agent-workflow/`. Witness names identify the targeted run selection; the completion report records execution results.

| Swept row | Final disposition and witness |
|---|---|
| `test_slot.py:31–32,73–104,124,129–132` | Import-time capability selects the DWORD or signed `pid_t` path and its protocol width. Both backends refuse malformed PIDs before queries. `test_slot_invalid_pid_refuses_before_any_os_call`, `test_slot_valid_pid_uses_native_query_despite_platform_strings`, `test_slot_unknown_native_liveness_preserves_claim` and the untouched Codex regression. |
| `cli_worker.py:524–562,604–620,638–690,766–807,1859–1889` | Stable identity, boot, launch/session and signal/stop selection. Direct queries and signal/termination reject invalid PIDs. Missing-only signal failures establish absence, and unprovable liveness propagates as `None`/`UNKNOWN`. `test_worker_and_owned_tree_reject_invalid_pids_before_os_calls`, `test_worker_identity_and_unowned_stop_use_native_fact`, both `test_pid_alive_*`, `test_run_turn_records_the_worker_creation_time_and_stops_only_that_identity`, `test_posix_without_a_readable_identity_only_the_popen_child_is_killed_by_its_handle` and `test_codex_stop_never_falls_back_to_parent_when_taskkill_refuses`. |
| `cli_worker.py:43,186,1509,1586,1654`; `agy_backend.py:25,361,445,659`; `codex_backend.py:27,1289` | Interpreter and backend reader metadata do not determine a live liveness or termination backend. CLI receipt validation and serialization now share an import-time platform string with the owner. `test_owned_tree_and_helper_use_native_fact` covers owner metadata; full recovery replay is outside the selected scope. |
| `owned_process_tree.py:26–27,53–54,147,253–254,500–505,552–553,621,656,684,715,782` | Stable Windows process ownership and helper selection with the existing explicit `platform`/`job_factory` test seam. Preserve member checks and ownership across invalid PID/group refusal. `test_worker_and_owned_tree_reject_invalid_pids_before_os_calls`, `test_owned_tree_and_helper_use_native_fact`, `test_posix_group_requires_matching_creation_identity_before_signal` and the selected owned-helper host/v7/v8 doubles. |
| `native_authority.py:26,92,299,347,359,386,419,431,564` | Stable host capability drives native installation, descriptor and principal/environment paths. The two `getuid` type annotations cover Windows stubs without changing the POSIX calls. `test_native_authority_checks_windows_descriptor_with_pretend_posix_strings`, `test_windows_security_reader_frees_only_owned_buffers_and_loads_system_dlls`, `test_posix_authority_requires_root_owner_and_readonly_to_other_users`, link-count properties and selected Round 3 authority tests. |
| `hooks/pm_invariants.py:44,167–192,225,249–289` | Stabilized process inventory backend and Windows creation flags. Identity delegates to the worker implementation; regex case handling at line 225 is separate. `test_pm_process_inventory_uses_native_query_and_creation_flag`. |
| `shared_file.py:103–108`; `purge_tmp.py:125–148,225–232`; `usage_snapshot.py:203–221,270` | Filesystem mutex, registry-only busy check, link removal and usage subprocess respectively. No local process signal/identity selectors. Existing shared-file overlap/claim tests exercise the lock path. |
| `codex_hooks.py:337–339,509–515`; `codex_hook_probe.py:35–49,133`; `worktree_acl.py:287`; `cli_binary.py:105,121,195,211,358` | Command generation, file publication, ACL policy and executable discovery as in Step 0. Controlled native helper lifetime is exercised in the owned-tree named tests; PM requalifies actual Codex hooks separately. |
| `agy_hooks.py:100–102`; `hooks/agy_guard.py:49,113–115`; `hooks/codex_guard.py:95,306`; `hooks/process_guard.py:778–820,1106`; `hooks/shell_targets.py:30`; `hooks/tool_health.py:161`; `pm-supervisor.ps1:42,70,87` | Command parsing/formatting or the supervisor's direct handle to its own status child. No mutable Python liveness/termination backend to change. These unchanged paths did not need new process tests. |

### Trust fingerprint and C10 integration

- `native_authority.py` post-edit lines `26` (capability), `92`, `299`, `347`, `386`, `419`, `564` (selectors), `359`, `431` (POSIX-only type annotations). SHA-256 `1f17ead51e52d03108e498b01001b08f3d4d7850a11d17285d51e534ef96afad` → `e3e5b057badc691e9e8bc3951339e1408b9730d330aeed3df90a59192e8b5b2a`.
- `owned_process_tree.py` post-edit lines `26–27` (capability and import-time receipt metadata), `53–54` (ABI widths), `147` (native Job selector), `253–254` (PID refusal), `500–501,505` (group refusal and checked ID at `getpgid`), `552–553` (metadata and native choice, with test seam), `621,656,684,715,782` (selector uses). SHA-256 `1588b8a2cc21c19f4bac5d8cc153d94e1ea17d0d7e1f9bb22d8e8d4a84b1a6f9` → `dc07c9834940efa84706534dc5e5835d2bcb080c571baaa5cee11a90ebd75f6f`.
- C10 static source/registry inspection (no pytest replay). The old `cli_worker.py` `pid >= 2 ** 32` row has two removed anchors (`526`, `640`). The new `owned_process_tree.py` `WINDOWS_PID_MAX=4294967295` and `POSIX_PID_MAX=2147483647` comparisons at `253` and `500` are protocol-bound ABI checks. Existing anchor lines on the five changed runtime paths also move. The PM owns recomputing identities/coordinates and replaying the full C10 registry. `tests/fixtures/ceiling_compare_review.json` is outside this round's write scope.
- Add `test_native_process_dispatch` to the explicit agent-workflow CI selection already routed to the PM in QA round 1. The workflow file is outside this round's write scope.

### Configuration audit, QA round 2

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal or protocol witness | Retained-literal class |
|---|---|---|---|---|---|
| Windows/POSIX dispatch and inventory | Host capability `sys.getwindowsversion` at import | Native branch remains selected with deceptive module strings, existing Windows creation flag applies only on Windows | Host fact; `win32` remains receipt metadata and the existing test adapter input | Native dispatch canaries for all five modules and untouched Codex regression | safety-bound |
| Win32 and POSIX PID width and bounds | OS API, no profile | Exact integer, `0 < pid <= 2**32-1` on Windows or `2**31-1` for POSIX signal/group APIs; disallow `bool` | DWORD and signed `pid_t` ABI widths | Four direct slot refusals, valid Win32 upper boundary and six sibling PID refusals | protocol-bound |
| Liveness verdict and handle lifecycle | OS API, no profile | Exit status `259` active, Win32 error `87` absent, access `0x1000` query-only, signal `0` POSIX-only. Unknown keeps claim; handles closed after use | Win32 and POSIX process query protocols | Typed Win32 handle double, unknown native claim preservation, POSIX liveness error cases | protocol-bound |
| Owned worker exit, matching identity and standalone stop | Existing process identity, owned tree/handle and platform receipt binding | Group call uses validated positive group ID and an identity witness; Windows unowned stop raises; persisted malformed PIDs are untrusted | Established host-owned child only | Owned-tree group/host and worker identity/stop witnesses | safety-bound |
| Host taskkill selection and execution budget | `hooks/guard_config.py::native_taskkill`, existing native authority/state profile | Existing command provenance, identity gate and bounded timeout | Existing guard profile | `test_native_tree_kill_uses_configured_command_deadline_and_state` exercises a distinct command, 17 s timeout and state path. Refusal via invalid PID cases and unchanged native authority checks | configurable |
| Slot ceiling | `memory_hooks_config.py::SPEC.test_slot_max_count` | Exact positive integer; invalid live slot file fails before launch | `memory_hooks.json` 2 | `test_slot_limits_are_applied_and_reported_by_drift_checker`, `test_invalid_live_slot_counts_never_acquire_or_launch` | configurable |
| Missing slot-file count | `memory_hooks_config.py::SPEC.test_slot_missing_max_count` | Exact positive integer at most configured maximum | `memory_hooks.json` 1 | `test_slot_limits_are_applied_and_reported_by_drift_checker`, `test_required_workflow_setting_refuses_at_the_consumer` | configurable |
| Ownerless slot grace | `memory_hooks_config.py::SPEC.test_slot_ownerless_lock_grace_seconds` | Exact positive integer; elapsed age only for ownerless claim | `memory_hooks.json` 30 s | `test_ownerless_grace_override`, `test_missing_or_invalid_new_setting_refuses_before_the_claim` | configurable |
| Mutex timeout | `memory_hooks_config.py::SPEC.shared_file_lock_timeout_seconds` | Exact positive integer with bounded lock deadline | `memory_hooks.json` 5 s | `test_lock_timeout_and_retry_overrides_respect_the_outer_deadline`, `test_missing_or_invalid_new_setting_refuses_before_the_claim` | configurable |
| Mutex retry | `memory_hooks_config.py::SPEC.shared_file_lock_retry_milliseconds` | Exact positive integer, retry within outer deadline | `memory_hooks.json` 50 ms | `test_lock_timeout_and_retry_overrides_respect_the_outer_deadline`, `test_missing_or_invalid_new_setting_refuses_before_the_claim` | configurable |
| Mock PIDs, exits, targets, timing | Test fixtures | No real unknown PID receives a signal or native query in these tests | `test_native_process_dispatch.py` and fixture adapters | Mock canaries and scratch mutants | test-only |

### Static verification

- Python `3.12.10` and pip `25.0.1` resolved from the canonical `.venv`. `ruff check --no-cache` returned `All checks passed!`. `ruff format --check --no-cache` returned exactly `14 files already formatted`.
- Flake8 7.3.0 exited zero across 14 files with `E203,E501,W503` ignored, plus per-file E402 for the isolated imports and F401/F811 for imported pytest fixtures in the four legacy fixture modules. Ruff also checked all 14 files.
- Strict mypy 2.3.1 `--follow-imports=silent --no-incremental --cache-dir <scratch>/mypy` returned `Success: no issues found in 6 source files` (five runtime modules and the new test). The eight older fixture modules are outside the project mypy target and do have strict errors. A scratch copy reversing the exact fixture edits produced 342 strict diagnostics versus 334 final, with zero added and eight removed by `(file, diagnostic)` count. The first broad mypy invocation wrote to the pre-existing worktree `.mypy_cache` before the cache was redirected to owned scratch. The existing cache was left in place.
- After the three test-only fixture edits below, Ruff returned `All checks passed!`, `ruff format --check --no-cache` returned exactly `3 files already formatted`, and Flake8 exited zero on those files. Strict mypy on the new test module returned `Success: no issues found in 1 source file`.

### Completion report, QA round 2

- **Unit and mock contract.** One foreground invocation of `& .tmp/t93rc3/run.ps1` used `<project>/.venv/Scripts/python.exe -B <project>/tools/agent-workflow/test_slot.py -- <venv-python> -B -X faulthandler <worktree>/.tmp/t93rc3/run.py`. The slot reported a capacity of 1. The controller asserted the worktree `src/image_correction/__init__.py`. The internal `<venv-python> -B -X faulthandler -m pytest -q --tb=short -n 2 --dist=loadscope -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=<worktree>/.tmp/t93rc3/pytest` selected the named process nodes above, complete `test_shared_file.py`, `test_chunk3_workflow_settings.py`, `test_non_runtime_tool_profiles.py`, `test_edit_window_profiles.py`, `test_config_key_effect.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py` (one deselection below), `test_requirement_pins.py`, `test_cpu_profile_import_graph.py` and the C16 node. Temp, cache and `HYPOTHESIS_STORAGE_DIRECTORY` were under the task scratch. Result `3 failed, 458 passed, 1 warning in 293.57s (0:04:53)`. The Starlette warning concerned AnyIO's deprecated `BlockingPortal` alias.
- **Passing regressions.** The original Windows regression, all four invalid slot PID cases, valid unsigned Windows boundary and typed handle, both unknown claim cases, worker/owned-tree PID and dispatch canaries, PM inventory canary, shared-file and chunk 3 settings replay passed. The reported native/POSIX APIs used test doubles in these dispatch cases.
- **Fixture repair.** The new `test_native_authority_checks_windows_descriptor_with_pretend_posix_strings` reached native descriptor validation and failed because its fake `sys` omitted `modules`; the proxy now preserves the module table. `test_run_turn_records_the_worker_creation_time_and_stops_only_that_identity` stopped before its assertion when its POSIX launch double redirected registry locking to the Windows-missing `fcntl`. The identity and live POSIX launch fixtures now isolate the single-client registry mutex and POSIX PID observation, so a simulated launch can exercise the real registry writes without using the simulated host's APIs. All three changes are test-only. The one-run limit leaves post-repair pytest replay `not_run`.
- **Known digest failure.** C16 `test_auto_reference_off_golden.py::test_off_mode_gate_bytes_equal_the_base_bytes` reproduced the previously recorded digest at line 1094. Observed `4fa370fcb4459ce62497a8b9c68d5ed07034c2c9e92dac9491b7071aebf42d7f`, expected `49c757a3159881ba0db67e50d4c37d58d1a48d79fb653425a0ab19653a221224`. The PM owns the rebind.
- **Mutation.** Both one-line mutations ran as scratch copies of `test_slot.py` within the same root limiter invocation. The valid upper-width PID killed the restored call-time branch at the signal canary `(4294967295, 0)` with exit 1 in 0.39 s. The negative PID killed the removed lower guard at the `WinDLL` canary with exit 1 in 0.40 s. Observed `mutants killed=2/2`.
- **`not_run`.** Full `test_cli_worker_codex.py`, the Codex hook/fixture replay and real hook qualification belong to the PM under the synthetic credential path restriction. The JSON-depth `test_stored_review_bundle_with_audit_receipt_depth[gemini]` was deselected for the same fixture path restriction. Full C10 replay and unrelated Git-path profile tests require the PM's Git-approved run. The two repaired nodes and four legacy live POSIX-launch fixture users await PM pytest replay under the one-foreground-run limit. Linux native execution, full-suite CI, model, GPU, cloud, quality and performance are outside the local task scope.
- **Cleanup and delivery.** Foreground replay, mutants and static subprocesses exited. `.tmp/t93rc3/cleanup.py` removed 61,332,951 bytes across 688 files and 195 directories from the verified owned scratch without traversing links. Cumulative bytes written are unmeasured. The change is uncommitted under the brief's Git prohibition.

### QA round 2 handoff

- **Current status** REVIEWING. The process class is fixed. The unchanged regression and both mutants are verified, with the two test-only fixture corrections awaiting replay.
- **What was already done** Applied five runtime fixes, added native/POSIX canaries, recorded the trust-bound changes and C10 anchor delta, ran the selected suites once and removed owned scratch.
- **What the next agent must do** Replay the repaired fixture nodes, their POSIX launch siblings, Codex `World` and C10. Update the explicit CI selection, reconcile C10 anchors and requalify Codex trust after merge. Track C16 separately.
- **What must not be repeated** Preserve the original Codex regression and C10's full scope and zero-defect ceiling. Keep native process selection independent of mutable strings, and use explicit scratch cache paths on the first static invocation.

## Chunk 3 QA round 3, PM replay failures

### Step 0

R-261. PM replay of 18 files returned `5 failed, 1455 passed, 9 skipped in 210.99s`. The failure trace is `.tmp/pmc10fix3/c10fix-pm.log:29–534`. Build awaits the PM plan read. The host PreToolUse hook rejected the requested read-only `git diff --no-ext-diff 72dd9492 ...` command. Committed-head comparison and the introducing commit for the older metrics change remain unverified. No Git action was retried.

| PM failure | Cause and attribution before the fix | Planned disposition |
|---|---|---|
| 1. Native Git authority positive runner case | PM observed `(-1, b'ValueError')` at `test_native_authority.py:130`. `hooks/shell_targets.py:1991–2006` deliberately reduces multiple `ValueError` sources to that tuple. The configured fixture stubs `native.controlled_run`, so the test does not enter `owned_process_tree` PID validation if the module instance is shared. Code paths before that runner include module origin, executable path/identity, principal and state checks. A separate native Windows probe with inert `git.exe`, the same runner/policy/timeout/state doubles, and production `PathPolicy` returned `(0, b'')`, called its runner once and returned `(-1, b'ValueError')` for absent configuration. `NATIVE_WINDOWS=True`, `sys.platform=win32`, `os.name=nt` in the probe. PM run's first exception and branch attribution remain unverified. | Capture the first exception, resolved module identity and whether the inert runner was reached in the PM's mixed suite or a scratch replay of the same setup before editing. Compare selectors with the committed source when the PM supplies permitted evidence. Fix the proved cause. Change an input fixture only if it violates a quoted authority contract or if its simulated boundary was proved inconsistent with its stated scope. Preserve fail-closed errors and runner provenance. |
| 2. C7 metrics reports wrong exit | `test_c7_contract.py:513` invokes `workflow_metrics --json` without either weight. `workflow_metrics.py:312–320` requires and validates both, so `argparse` exits 2 before reading the registry. The Chunk 1b record at lines 227 and 247–248 attributes both required flags to the earlier T93 configuration work, before the native dispatch changes. Exact introducing commit and presence at `72dd9492` are unverified due to the Git denial. | If introduced by the branch under review, pass explicit example weights `0.1` and `2.0` in this fixture while retaining its malformed-row and non-Claude assertions. If already present and unrelated at the baseline, record the introducing commit and leave it with the owning task. Keep both runtime-required flags and existing omission/invalid-value tests. |
| 3. C10 anchor drift | This branch. `test_ceiling_compare_ratchet.py:118–158` binds exact AST `(line, column, expression)` tuples. `PROCESS_TIME_TOLERANCE_SECONDS=2.0` retained its behavior but its first CLI anchor moved from 712 to 725. The five runtime files have 10 retained keys covering 16 existing anchors. | Rebind every affected retained anchor after all source edits. Compute AST coordinates using the existing gate, preserve the expression, reason and occurrence count. |
| 4. C10 misses two PID rows | This branch. PM replay reports exactly two missing rows. `owned_process_tree.py:253,500` added order comparisons against the native-width constants `WINDOWS_PID_MAX=4294967295` and `POSIX_PID_MAX=2147483647`. | Add the two rows as `protocol-bound` with DWORD and signed `pid_t` reasons and exact expression anchors. |
| 5. C10 retains two removed occurrences | This branch. The two `pid >= 2 ** 32` comparisons registered at the old `cli_worker.py:526,640` were replaced by `_valid_pid` at the query boundaries. PM replay reports two stale occurrences of that key. Current comparisons use `maximum` in `_valid_pid`, with Windows and POSIX ABI widths passed independently. | Remove the single count-2 row only after verifying both old AST expressions are absent. Preserve the guarded behavior and C10's zero-defect ceiling. |

### Ranked PM questions

1. Can the PM provide the committed parser/fixture evidence and the native-authority exception text from the mixed replay? Proposed fallback after GO: capture the original exception with a scratch diagnostic before implementing, preserve all authority checks, and leave unknown attribution explicit where the baseline is inaccessible.
2. Replay scope under host restrictions. Proposed: include the six requested files and named project checks in one targeted foreground run, with exact `not_run` reasons for any synthetic credential access or forbidden Git dependency. The C10 `source_root()` reads the worktree `PYTHONPATH` and the scanner traverses the configured source scope directly, so this gate itself requires no Git command. Preserve scanner scope and report any protected-source refusal without excluding files to green the gate.

### Research evidence and class sweep

| Source | Observed or source-verified result |
|---|---|
| `.tmp/pmc10fix3/c10fix-pm.log:29–61,404–534` | Reproduces the collapsed native-authority failure, old C7 argv, and three C10 failures. The message does not expose the original native authority exception. |
| `.tmp/pmc10fix3/qa3-discovery/probe.py`; Python 3.12.10; invoked through canonical `test_slot.py` | Isolated diagnostic with no Git subprocess and an inert runner. The configured path reaches the runner and the missing path refuses at `_git:1994`. The diagnostic is evidence against attributing the PM failure to new PID validation alone. |
| `native_authority.py:37–49,56–87,395–455,513–612`; `hooks/shell_targets.py:1801–1819,1991–2023` | Before spawn, `_git` passes policy, configured executable, worktree and timeout through the same resolver and environment builder as other callers. Runtime preserves source-closure checks, installation protections and typed owned process dispatch. `_tracked` and `_worktree_paths` share `_git` and fail closed on error. |
| `hooks/tool_guard.py:549–562,881–885`; `hooks/tool_health.py:207–211`; `worktree_acl.py:187,285`; `cli_worker.py:781`; `codex_backend.py:1327,1473`; `codex_hook_probe.py:38`; `agy_backend.py:651` | All controlled-run users have a configured command/timeout and pass the launched child to process ownership. None takes a caller-supplied raw PID into the new `WindowsJob.retain` path. The worker's standalone tree kill separately validates its target PID. Recheck these boundaries if the traced cause requires a source fix. |
| `test_slot.py:31–32,75,77,124,132` | Positive exact-int PID and native host ABI select a dynamic `PID_MAX`; the scanner folds neither branch expression as one numeric constant and the PM coverage gate reports no missing slot row. Keep the protocol classification and rebind the existing nanoseconds anchor. |
| `cli_worker.py:42–46,524–562,575,605,640,650,690,770,772,800,804,1289,1860` | Native capability and receipt metadata are platform facts; DWORD/signed `pid_t` values, Win32 exit/error status and signal `0` are protocol-bound. Comparisons now take the validated `maximum` parameter. The two stale literal anchors and three retained keys are accounted for above. |
| `owned_process_tree.py:26–27,53–54,147,253,500,552–553,621,656,684,715,782` | Import-time native fact and explicit mock adapter. Two new protocol rows needed. Four other keys retain their expression and move only coordinates. `win32` continues to identify the existing injected test adapter and receipt spelling. |
| `native_authority.py:26,92,299,347,386,419,564`; `hooks/pm_invariants.py:44,250,265,275` | Native fact is safety-bound and does not add a C10 numerical comparison. The existing Windows process command/creation flag are protocol-bound. Existing native state path and PM rate comparison anchors move. |
| `tests/support/source_root.py:11–18`, `tests/support/ceiling_compare_scan.py`, `tests/unit/test_ceiling_compare_ratchet.py:66–85,118–172` | Source-backed checks enforce complete comparison coverage, absence of stale rows, exact anchors and zero defects. No scanner, fixture scope or integrity limit change is planned. |

### Configuration impact

No operator settings are planned to change. The authority path uses the existing `guard_config.json` native Git command, timeout, state directory and validated `trusted_extra_principals`/`worker_principals` (`hooks/guard_config.py::native_principals`). Keep those contracts and state containment. Metrics `--read-weight` and `--write-weight` remain explicit finite nonnegative inputs, with the documented example passed only in a test if authorized by provenance. The change in C10 is review data for native ABIs and source coordinates. No model, device, resource, inference, output, cache, deadline or lifecycle configuration changes are planned. If the first exception calls for production logic beyond a fixture correction, document the affected validation and witnesses before that edit.

### Plan and finish checks

1. Confirm failure 1's first exception and failure 2's baseline provenance before the corresponding edits. Resolve the former at the actual boundary. Scope the latter by the commit evidence and keep the existing required-flags contract.
2. Reconcile `tests/fixtures/ceiling_compare_review.json` verbatim against the final source. Check two added protocol rows, two removed AST occurrences and all retained coordinates. Audit any additional source-file anchor shift from the failure-1 or failure-2 fix.
3. Use one foreground canonical limiter run in `.tmp/pmc10fix3/` with `-n 2 -p no:cacheprovider`, worktree import assertion and isolated temp/Hypothesis/cache. Include requested suites where permitted and 1–3 scratch-copy mutants with exact expected failure witnesses. Run Ruff, Ruff format and Flake8 on the changed files, record all five dispositions and `not_run` cases, and remove owned scratch with byte count.

### Step 0 handoff

- **Current status** PLANNING. The Step 0 review gate applies. The exact mixed-suite authority exception and the old metrics commit remain open.
- **What was already done** Traced all five paths, verified the isolated native positive and negative controls, and mapped the C10 delta and affected authority consumers. No production, test or registry edits and no pytest run.
- **What the next agent must do** Read the plan, supply any available PM replay/commit evidence and give GO. Establish the remaining two attributions, then build and verify the complete fix.
- **What must not be repeated** Preserve the original process regression, the validated authority boundary and C10 scope. The host rejected the PowerShell scratch cleanup, so the cited 2,419-byte diagnostic remains. Its generated temporary fixture tree and its foreground process exited; no cleanup retry was attempted.

### QA round 3 GO and steps

- PM approved the plan. Supplied Git evidence: committed `72dd9492` already requires the metrics weight flags, whereas the batch head still defaults `--read-weight` to `0.1`. Commit `e328c37d` introduced the required flags in T93 Chunk 1b. The C7 test omitted both, so failure 2 belongs to this branch.
1. Ran a traced discovery replay through the root limiter with C7, native authority, native dispatch, owned-process host, Codex worker, shared-file and chunk 3 settings modules. Excluded the known stale metrics node and `World`/Git-owned fixture dependencies under this worker's restrictions. Result `320 passed, 8 skipped in 12.25s`. At the authority test the fixture and cached `native_authority` module were identical. The only traced `ValueError` was the expected missing-configuration branch at `shell_targets.py:1994`, so the PM's positive-case refusal remains unidentified.
   Retained the dispatcher and authority implementation while investigating the difference in mixed setup. No source change is supported by the passing trace.
2. Updated the C7 test argv to pass the documented example values `0.1` and `2.0` alongside `--json`.
   Preserved both required parser flags, their invalid/omitted refusal tests, and the malformed-row/non-Claude assertions.
3. The expanded traced replay included 17 files or partial modules and returned `2 failed, 631 passed, 9 skipped in 24.41s`. Its authority test also passed with a shared canonical module and only the expected missing-configuration exception.
   Fixed the two additional failures in `test_owned_process_tree.py`: the Linux tests mutated `.platform` after construction, which now changes receipt metadata only. Both now select `linux` through the existing constructor seam via an indirect fixture parameter. Their refusal assertions remain intact.
   Swept direct platform assignments. `test_agy_review_fixes.py::test_linux_escaped_descendant_prevents_complete_exit_claim` intentionally converts a started Windows setup double into a legacy Linux owner; it now also selects the Linux dispatcher explicitly.
4. `reproduce_leak.py`, executed through the root limiter in one interpreter, exercised the copied `codex_guard.load_policy` path insertion and `check_tool` import behind `test_codex_hooks.py::test_shell_shared_guards_refuse[Stop-Process -Name python]`. After restoring `sys.path`, the copied `shell_targets` remained cached. `native_authority()` raised `native authority imported from an untrusted source`; `_git` returned `(-1, b'ValueError')` with zero inert runner calls. This reproduces the PM symptom and excludes the new PID validation path. The failing PM worker's exact first importing node remains unmeasured. The in-process fixture leak predates the native-dispatch code change; its introducing commit is unverified under the Git refusal, and this branch's replay exposed it.
   `test_codex_hooks` and `test_codex_hook_probe` now scope search path and copied imports to their synthetic `World`. The context restores the original path and restores or removes only modules loaded from that fixture root. `test_copied_codex_hook_imports_leave_native_authority_bound_to_host` exercises copied import refusal and the succeeding real authority path without a credential fixture. Production provenance is preserved.
5. Reconciled the registry with the AST inventory: updated 16 runtime and 3 test anchors, added 2 ABI rows and removed the obsolete count-2 CLI row after the AST returned zero matching former comparisons.
   Kept the full scanner and `DEFECT_CEILING = 0`. The Codex regression module and both previously changed trust-bound runtime modules retained their QA round 2 SHA-256s.

### Workflow metrics caller sweep

| Caller or reference | Disposition |
|---|---|
| `tools/agent-workflow/tests/test_c7_contract.py:493,513–516` | Fixed the only located executable caller missing both weight flags. Synthetic `REGISTRY` and `JOBS` keep the test off live ledgers. |
| `tools/agent-workflow/workflow_metrics.py:16`; `tools/agent-workflow/README.md:263,265,267`; `tools/agent-workflow/CLAUDE_CLI_SUBAGENTS.md:87` | Every runnable example supplies both weights. The README table at `:255` describes the same values. |
| `tools/agent-workflow/tests/test_chunk3_workflow_settings.py:83,97,371–373`; `test_workflow_metrics.py:12–17,66`; `test_hook_robustness.py:396` in the same tests directory | Direct worker analysis with an explicit weight tuple, or log reader only. They do not invoke argparse. |
| `.github/workflows/{agent-workflow-ci,cpu-ci,frontend-ci}.yml`, `scripts/` top-level and immediate script subdirectories, top-level `docs/*.md` | Scoped searches returned zero direct references. The host refused the initial broad recursive search. |
| `docs/note/R3-fable-workflow-review.md:50,100,119` | References the reporting script or prior `not_run` status. No command omits required flags. |
| `tools/agent-workflow/README.md:43,189,250`; `CLAUDE_CLI_SUBAGENTS.md:67,91` | Inventory, monitoring or output descriptions, with runnable commands above. |

### Configuration audit, QA round 3

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal or protocol witness | Retained-literal class |
|---|---|---|---|---|---|
| Metrics read and write weights | `workflow_metrics.py::main`, CLI `--read-weight`, `--write-weight` | Both required and each finite and nonnegative. The parser and refusal paths are unchanged. | `tools/agent-workflow/README.md:263`, `0.1` and `2.0` | C7 invokes the example values, and the omitted-both scratch mutant exercises exit 2. | configurable |
| Native helper Git command, timeout, state and principals | `guard_config.json::native_git`, `git_timeout_seconds`, `native_state_dir`, `trusted_extra_principals`, `worker_principals` | Unchanged path, origin, installation, environment and ownership validation. Positive authority and missing-authority fixtures remain separate assertions. | Shipped guard profile; test uses inert executable, scoped state and 19 s | `test_shared_git_authority_overrides_reach_runner_and_absence_refuses` and `test_copied_codex_hook_imports_leave_native_authority_bound_to_host`. | configurable |
| Named native PID envelopes | Windows DWORD, POSIX signed `pid_t`. No profile knob. | `owned_process_tree.py:253,500` native API input validation; 4,294,967,295 and 2,147,483,647. | ABI definitions. | PID canaries plus C10 coverage, anchor and stale-row checks. | protocol-bound |
| Test import lifetime and fake platform inputs | Per-test scratch, saved `sys.path` and prior bindings, named `linux`/`win32` fixture seams | Copy remains untrusted. Fixture finalizer restores the search path and removes newly cached copied modules. Fixture Linux tests use the correct rejection backend. | Synthetic roots only. | Copied import refusal and host positive regression; Linux owner refusal tests and cached-module mutant. | test-only |

Ruff `check --no-cache` returned `All checks passed!`; `ruff format --check --no-cache` returned exactly `7 files already formatted`. Flake8 exited zero across the seven changed Python modules with the workflow E203/E501/W503 exclusions, E402 on the existing isolated native test import and F401/F811 for pre-existing pytest fixture re-exports. The three SHA-256s match QA round 2 line 729/749–750, and C10 still declares `DEFECT_CEILING = 0` at line 32.

### Completion report, QA round 3

- **Failure 1, fixture leak.** The production origin check rejected the shared real `native_authority` from a copied `shell_targets` at `hooks/shell_targets.py:1811`, before any process dispatch. `hooks/codex_guard.py:480–481` prepends the copied paths when `World` patches `guard.__file__`. Its Bash branch at `:299` lazily imports `tool_guard`, which imports `shell_targets` at `hooks/tool_guard.py:38`. The traced trigger uses the same import path as `test_codex_hooks.py::test_shell_shared_guards_refuse[Stop-Process -Name python]`; `test_shell_safe_inspection_and_strict_arguments` and the `test_codex_hook_probe.py:55,245` copied-root paths share that boundary. A fresh alias was required to reproduce the leak. The historical PM node that first warmed the alias is unmeasured because the PM log contains only the final collapsed error. This test harness defect existed independently of native dispatch, and its introducing commit is unverified following the Git denial. The fixture-scoped rebind at `tests/conftest.py::copied_hook_import_scope` fixes it without changing production. Both the original positive/refusal test and the copied-import regression passed.
- **Failures 2–5.** The C7 omission originated in this branch at `e328c37d` per PM provenance and the fixture now passes both required values. This branch moved 19 registered anchors across 13 rows, added two native ABI rows, and retired one count-2 row after proving both source occurrences left. Coverage, stale-row, anchor-binding and zero-defect checks all passed. The two Linux tests found in discovery and their legacy-owner sibling passed with the explicit dispatch seams.
- **Verification, unit/mock contract.** The one final `& .tmp/pmc10fix3/qa3-build/run.ps1 verify` invoked `<project>/.venv/Scripts/python.exe -B <project>/tools/agent-workflow/test_slot.py -- <venv-python> -B -X faulthandler <scratch>/run.py verify`. It confirmed the worktree `src/image_correction` import. The replay used `-q --tb=short -n 2 -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=<scratch>/verify` and isolated temp, cache and Hypothesis storage. It included all six requested modules, the ownership fixture tests, fixture-free hook/probe tests, workflow metrics, edit and non-runtime profiles, config key effects, hash scopes, JSON depth, dependency pins and import graph. Measured `719 passed, 8 skipped, 1 warning in 221.15s (0:03:41)`. The warning was Starlette's deprecated AnyIO alias. Both diagnostic replays were used to isolate the mixed setup before fixing the authority issue, and the separate scratch import probe reproduced the refusal without invoking Git.
- **Mutation.** Two scratch copies in the final limiter invocation. Restoring the stale C7 argv failed with argparse's required-flags message, pytest exit 1 in 1.24 s. Leaving the copied module cached failed the native authority regression's `sys.modules` assertion, pytest exit 1 in 1.06 s. Observed `mutants killed=2/2` and launcher exit 0.
- **`not_run`.** Codex `World` and any `guard_repo` fixture-dependent tests were deselected because they read synthetic credential paths or write Git metadata. Actual `World` probe replays belong to the PM. Three native installation tests and five Windows hard-link live tests skipped as PM-host-only. Gemini JSON-depth synthetic credentials were deselected. The known C16 digest node was not repeated on unchanged product code, and full suite, Git/CI, Linux native, GPU, model, provider, quality and performance are outside local scope. The host refused the optional prompt for the exact ordered PM replay list, so it was not requested again.
- **Cleanup and delivery.** The replay and mutant processes exited. Removed 17,285,266 bytes from `.tmp/pmc10fix3/qa3-build` (2,469 files and 3,105 directories), without descending through reparse points. The separately denied Step 0 `.tmp/pmc10fix3/qa3-discovery/probe.py` remains at 2,419 bytes for PM cleanup. Cumulative bytes written are unmeasured. The PM log remains in place. Changes are uncommitted.

### QA round 3 handoff

- **Current status** REVIEWING. The failure-1 mechanism, C7 omission and all three C10 issues have passing targeted checks. The local verification used fixture-safe selections.
- **What was already done** Isolated copied hook imports, repaired the C7 test and three Linux platform fixtures, reconciled the C10 registry, killed both mutants and removed this build's scratch.
- **What the next agent must do** Replay the original mixed selection with Codex `World` fixtures enabled in the PM environment. Remove the previously denied Step 0 scratch and carry forward the existing Codex requalification and C16 work.
- **What must not be repeated** Preserve the runtime authority and PID guards, the C7 required flags and C10's full zero-defect check. Keep fixture imports confined to the test that copied them.
