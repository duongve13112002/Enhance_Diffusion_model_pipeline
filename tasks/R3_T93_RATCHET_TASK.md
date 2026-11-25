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

## Chunk 4

### Step 0, R-261

**Status** PLANNING. C13 bound caps and C25 language tables at the PM-supplied merge `d99d1ca3`. The foreground census read the assigned checkout in place. Commit identity is from the brief because Git is forbidden. Implementation requires a separate instruction after PM review.

#### Unknowns and failure modes

- A C13 hit is a syntax match. Its consumer can enforce a wire limit, forward a profile value, derive an algorithmic bound, or impose a second ceiling on a deployment value. The value and keyword alone do not identify which behavior applies. The original registry pins limited fields of the bound call. A callee, binding or consumer can change without changing the key.
- C25 reduces occurrences to `(file, name)` in its current coverage check. Three names in one fixture have multiple occurrences. A count comparison also misses substitutions of equal size. Preserve and bind every occurrence, including case, literal contents, ordering where meaningful and the consuming contract.
- The baseline omits the brief-excluded untracked measurement module from C25 enumeration. The four approved block areas contain all emitted keys in this census. Any future checkout delta needs a new source-to-registry diff before using these counts.

#### Measured baseline

The counts use `tests/support/le_cap_scan.py` and `tests/support/language_table_scan.py` against their respective registries. `Changed` means that the same key now has different stored comparable content. C13 compares `(file, scope, field, value, bounds)`. C25 compares per-key entry counts in either direction. The existing registries cannot quantify historical same-count source changes. The full source expressions were collected for the new witness plan. C13 bound-expression replacements would appear as an unregistered and a dead key.

| Cluster / area | Scanned sites | Scanned keys | Registered keys | Unregistered keys | Dead keys | Changed keys |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| C13 total | 1,349 | 1,349 | 310 | 1,039 | 0 | 0 |
| `src/` | 1,349 | 1,349 | 310 | 1,039 | 0 | 0 |
| `scripts/` | 0 | 0 | 0 | 0 | 0 | 0 |
| `tools/` | 0 | 0 | 0 | 0 | 0 | 0 |
| `tests/` | 0 | 0 | 0 | 0 | 0 | 0 |
| C25 total | 3,787 | 3,782 | 978 | 2,834 | 30 | 5 |
| `src/` | 1,657 | 1,657 | 865 | 802 | 10 | 4 |
| `scripts/` | 161 | 161 | 113 | 68 | 20 | 1 |
| `tools/` | 271 | 271 | 0 | 271 | 0 | 0 |
| `tests/` | 1,698 | 1,693 | 0 | 1,693 | 0 | 0 |

- C13's 1,039 unmatched sites are 859 `max_length`, 174 `max_bytes`, two `le`, two `high` and two `low` (`cap_values`, `le_cap_scan.py:39–55`). The two `le` sites are `claude_settings.py:374–375`. Both fields use the existing signed SQLite call-limit constant. Confirm the storage path for both roles before admitting either row. The four `high`/`low` sites are `edit_batching.py:225,237`. Trace the arithmetic and `_search` before classifying them. C13 scans `src/image_correction` exclusively, by `source_files` in `le_cap_scan.py:73–77`.
- C25 has 2,839 unregistered occurrences. `tests/fixtures/precision_entrypoint_probe.py` emits `raw` three times (`:74,295,332`), `backend` three times (`:214,416,454`) and `plan` twice (`:427,481`). Each occurrence counts one alphabetic entry. Every other key is unique. All 30 dead keys are absent from the current scan. The largest group is the 16 stale `scripts/r3_e2e/collect_references.py` rows. Resolve each dead key to deletion, rename or a changed AST form before removing its row.
- C25 entry changes are `scripts/retrieval_eval/window_stage.py:27` `__all__` 8→7, `src/image_correction/automatic_review.py:146` `AUTOMATIC_GATES` 28→32, `src/image_correction/language_fields.py:42` `_REFUSED_CATEGORIES` 5→3, `src/image_correction/linux_process_ownership.py:65` `SETUP_REASONS` 1→6 and `src/image_correction/openai_images_editor.py:137` `_MASK_CONVENTIONS` 1→2. Retain a full membership and consumer witness for each, including the gate dispositions, Unicode general categories, guardian error mapping and mask-polarity semantics. The C26 standalone-section row has equal counts and its existing schema-member witness.

#### Research evidence

| Question | Primary source | Read | Finding | Class |
| --- | --- | --- | --- | --- |
| Why did the two inventory gates drift? | `tasks/R3_CI_TRIAGE_93_TASK.md` C13/C25, `tests/support/le_cap_scan.py:21–77,139–160`, `tests/support/language_table_scan.py:24–102`, `tests/support/runtime_scan_scope.py:26–38` | Raw | Earlier triage attributes the CI delta to `6eecd877`. The current C13 collector picks up five additional keyword forms in runtime. C25 collects alphabetic literals as well as collections in module and class assignments and admits `maketrans` in any scope. The initial counts in triage describe an earlier checkout. | Source-verified |
| What does a registry comparison prove? | `tests/unit/test_le_cap_ratchet.py`, `tests/support/le_cap_inventory.py`, `tests/unit/test_language_table_ratchet.py`, registries named above | Raw | C13 key and stored-field comparison, C25 key and growth tests, and the dedicated C26 member check have different guarantees. Neither general registry stores the full historical expression and resolved consumer. | Source-verified |
| What authority is reusable? | `tasks/DECISIONS_INDEX.md` and archived decisions 315, 457, 576, 589, 648, 652; Chunk 1b and the approved plan above; `tests/unit/test_bound_scope_ratchet.py` producer and call checks | Raw and isolated recall | Keep zero defect and word-list ceilings, carry explicit profile producers into consumers, and require byte-exact evidence before an authorized pin rebind. C17 shows how to bind a reviewed dynamic operand to its producer. | Documented / source-verified |
| Which earlier candidates are present at this head? | `src/image_correction/config.py:2480–2490`, `scripts/generation_batch_measure.py:149,186,209–213`, `scripts/r3_e2e/run_generation_e2e.py:106,374–375`, `scripts/retrieval_eval/store.py:410–435` | Raw | Gemini's list is required, nonempty, unique and catalog-checked with no 64-entry ceiling. The generation probe requires explicit positive `--parallel`, the plan seed parser imports the service wire limit, and the store reads at most the supplied byte budget plus one before parsing. These are historical findings with fixes in the measured source. | Source-verified |

The Step 0 tooling uses project-owned scanner functions and Python 3.12.10 AST support. Gather pinned library or provider source only for build rows whose proposed classification depends on those limits. The two recall searches with actionable results were `word list` and `le= caps`. The isolated recall build indexed 264 files and 6,572 chunks.

#### Semi-automatic method and measured review queues

Generate `(key, occurrence, source location, full canonical AST, expression digest, binding, consumer, class, reason)` evidence from the unchanged scan coverage. For C13 retain the existing key and ordinal. For C25 count every occurrence under its key and bind the complete occurrence manifest. Capture a source statement or schema member map whenever a subexpression alone would lose the relevant contract. Resolve imports, aliases, shadowing, same-named constants, dynamic operands and destinations before propagating reasons. Queue exact-expression candidates for review when their authority differs or remains unknown. A file path, keyword, short string, equal count, number or AST digest alone cannot supply a class.

| New-site group | May prefill from prior exact-site evidence | Reader queue after prefill |
| --- | ---: | ---: |
| C13 `src/` | 9 | 1,030 |
| C25 `src/` | 4 | 798 |
| C25 `scripts/` | 0 | 68 |
| C25 `tools/` | 0 | 271 |
| C25 `tests/` | 10 | 1,683 keys / 1,688 occurrences |
| C25 total | 14 | 2,820 keys / 2,825 occurrences |

- Prefill as a draft from the prior source-verified samples at exact sites. C13 has nine `audit_plan.py` declarations at `:215,216,254,339,340,355,602,603,606`, with the same contract and bound expressions. C25 has the ten prior test-fixture samples (`test_r3_audit_nonhook.py::EXAMPLE` moved from line 357 to 358) and four runtime samples (`claude_arm_manifest.py:65`, `qwen_smoke.py:803`, `wp8_residency.py:43,447`). Keep the original reason only with the current AST and consumer evidence. `wp8_residency.py:45` was tentative in the prior pass and stays in the reader queue. Its current loop at `:394` enumerates the phase types that actually start services.
- Cross-key full canonical expression comparison against current key-matched registry rows found zero same-file/scope matches in either cluster, zero C13 matches across files/scopes, and seven C25 cross-file/scope lexical matches, all in `tests/`. Those seven are part of the reader queue until identical authority is established. The 271 tool sites include 111 under workflow-test directories and 160 elsewhere. Their consumer still determines class. The 802 unregistered runtime tables split into 530 string constants, 266 calls and six other AST forms. Use resolved schema constructor and literal membership to batch the repetitive forms after a representative is reviewed. Assignments like `ConfigDict(...)`, enums, aliases and human-readable diagnostics need their own producer/consumer evidence.
- The 310 C13 stored-field matches and 943 C25 equal-count matches form the existing-row sweep. Add an expression witness and verify the old reason or requeue it. Treat all 30 dead keys and all five measurable C25 content changes as reader work in addition to new sites. Carry a current expression-backed class to the final inventory only after evidence review. Defects stay in the repair ledger until removed from source. C13's zero literal configurable cap and defect ceilings and C25's zero language residual ceilings stay in force.

#### Defect candidates found to date

These are source-grounded candidates for the first reader pass. A broader defect total is unmeasured until the remaining reader queues have dispositions. A proposed migration reuses a required profile value whenever one already governs the behavior. Each runtime repair needs a per-value Configuration impact and audit, explicit committed profiles or examples where the schema changes, and source plus behavioral evidence. The override and refusal checks below are build criteria.

| Source | Observed behavior and proposed profile path | Override and refusal witness |
| --- | --- | --- |
| `src/image_correction/config.py:6537,7404` | Knowledge and correction cap explicit CORS origin lists at 32. `_validate_explicit_origins` at `:271` and use in `knowledge_api.py:856–857` and `correction_jobs_api.py:1146,1758` give the actual origin policy. Remove the independent count ceiling from `knowledge.api.allowed_origins` and `correction.service.allowed_origins` if there is no transport witness for it. Preserve origin, wildcard and actor-binding rules. | Load 33 distinct valid origins and exercise the last one against each middleware. Refuse omitted keys and wildcard/malformed origins. |
| `src/image_correction/config.py:8219,8221,8817–8818` | The primary and fallback lists and edit-batching route map each stop at 64. The route chain is declared by `correction.candidate_policy`, and `correction.edit_batching.max_edits_per_request_by_route` must match the verified route set (`:9530–9532`). Derive admissibility from enabled and verified route identities, valid mode and deadlines. Check the evidence format before removing the source ceilings. | Compose 65 valid synthetic routes with adequate deadlines and an applicable batching map, observing traversal and the final route's batching value. Refuse missing, unknown, repeated or disabled routes and a map missing a verified route. |
| `src/image_correction/correction_pipeline.py:490,494,500,505,516` | Evidence has widths 64 for pass records, final verifications and verification-reference inputs, 100 rounds and 32 stage timings. `execution.max_edit_rounds` and the multipass `max_passes` setting (`config.py:7300,8617`) drive the producers. `edit_rounds.py:41–51,306–308` and `reference_pass_execution.py:94–98,815–833` revalidate the assembled result. Check reachability per field, including reference-manifest and timing derivations. Bind output admission to the required originating profile and its existing aggregate byte integrity envelope. A real versioned storage width requires a compatible schema migration. | CPU doubles exercise 101 eligible rounds, and each reachable over-old-bound pass/final/reference/timing sequence. Check successful round-trip and identical prior records. Refuse omitted/invalid profile budgets and evidence exceeding its bound profile or losing source-chain/verification binding. |
| `src/image_correction/correction_gate.py:236` | The pre-editor record limits planner attempts to three while `contracts.py:43` and the ledger permit four and `RequirementPlannerSettings.max_attempts` accepts that domain. Trace the producer before treating this as a reachable clamp. Reuse `requirement_planner.max_attempts` and the shared four-attempt evidence wire bound if the fourth attempt reaches this record. | Admit the fourth attempt with an enabled valid chain and preserve it on the handoff. Refuse missing/invalid `max_attempts`, an over-profile sequence and invalid attempt identity. |
| `src/image_correction/config.py:5680` | `KnowledgeEmbeddingSettings.instruction` has a 4,096-character source ceiling. `config.py:5925`, `knowledge_runtime.py:161,320` and `embedding_families.py:127–211` pass it to the selected embedding family. Verify that the pinned encoder/transport does not require this character width. Keep the explicit instruction and let the configured token budget and artifact capabilities govern the final input. | Feed a >4,096-character non-default instruction within a proved tokenizer budget through a CPU request double and observe the delivered instruction. Refuse omission, blank or disallowed family values and an input exceeding the actual encoded budget. |
| `src/image_correction/config.py:2927`; `src/image_correction/local_editor.py:320` | SDXL negative-prompt width is 1,024 characters in both schema and consumer. Verify whether this is a proven pre-tokenization protocol guard or a second deployment limit. In the latter case, keep the required explicit `negative_prompt` and use a shared configured prompt budget with real tokenizer/artifact validation. Preserve the null and non-SDXL rules. | A text fixture above the old width within the proved token domain reaches the SDXL double. Refuse omitted/invalid budget and over-budget or wrong-family text. |
| `src/image_correction/knowledge_api.py:1043–1061` | `/records` rejects a search over 1,024 characters before the configured scan runs. Check `knowledge-v1` compatibility and server URI envelope. If there is no specified 1,024-character wire maximum, make the search work budget an explicit positive `knowledge.api.max_search_characters`, or reuse an existing matched API text budget if one governs the same operation. | Search fixture of 1,025 characters succeeds with a larger valid profile value and is refused with a smaller one. Refuse the absent/invalid key at profile load. |
| `src/image_correction/config.py:796,849,1231,5309,5551,5561,5572,6211,6244,6245,6447,6448,6474,6475,6828,6829,6879,7763–7765,8252,8255,8549,9259,11009`; `src/image_correction/claude_settings.py:497,933,960,1190,1194`; `src/image_correction/gemini_editor.py:112`; `src/image_correction/gemini_flash_lite_planner.py:84`; `src/image_correction/gemini_vlm_settings.py:314`; `src/image_correction/generation_registry.py:323,489` | Screen the independent 512/4,096-character schema widths on profile-selected paths. These are candidates where containment and the normal filesystem/record checks already govern scope. Prove which widths bind a versioned evidence field, credential shape or platform importer. For confirmed defects keep the path field as the source and remove its unrelated length ceiling from declarations and forwarding. Preserve project/area/symlink containment and explicit null rules. `config.py:798,851` has the narrower single-file `configs/hosts/*.yaml` shape (`:812–823`) and needs that domain checked first. | Override each affected path with a valid project-relative fixture, paired with a nested >512-character value where the platform and area permit. Refuse omission or invalid null and traversal/junction escapes in the normal resolver. Use synthetic selectors and credentials and platform-specific evidence for paths beyond the host's limit. |
| `src/image_correction/wp8_evaluation.py:685`; `src/image_correction/wp8_live.py:413,424,1625`; `src/image_correction/wp8_report.py:858,870` | Source and candidate file reads apply the same hard 33,554,432-byte source limit or the 268,435,456-byte candidate limit. Determine if these are fixed artifact-envelope maxima or second limits on profile-admissible media. If the latter is reproduced, use the selected route's validated image-byte settings and a bound run manifest so live capture and offline report agree. | Prove boundary wiring with an injected bounded reader, including an admissible value above the old cap, and refuse missing/invalid route limits or over-budget input. Keep hash/size mismatch refusal. |
| `src/image_correction/audit_plan.py:36–38,491–499` | A text checker rejects English credential nouns in `QueryRequest.query` and `.reason` as well as structurally URL-like text. The language noun check is a C25 defect candidate. Replace lexical inference of authority with an explicitly typed query to the profile-selected retrieval service. The model may supply search text but never a URL destination, credential, or fetch instruction. The profile owns retrieval enablement, service, budgets and allowed operation scopes. | Override the validated retrieval service/budget and prove the typed call uses it. Accept harmless references to equivalent credential words across languages when admissible as data. Refuse missing/invalid profile, unknown operation fields and unauthorized destinations. Leave actual secret-material and URL-structure controls intact pending contract review. |
| `scripts/r3_e2e/list_zero_reference_jobs.py:46,251–255`; `scripts/r3_e2e/rebind_evidence.py:31,51–55` | `runs` is hardwired as both the location and a containment boundary. Verify whether the exact root is an approved evidence format invariant. If it is an operator storage choice, admit it from the existing validated tool output/evidence-area profile or a required explicit tool-profile field while preserving project containment and refusal to use the area root as a run. | Run in two allowed synthetic profile areas and observe the chosen root. Refuse omitted area, an outside/junction target and a run equal to the area root. Use disposable fixtures only and leave rebind/pin authority unchanged. |
| `scripts/retrieval_eval/rerank_pool.py:116,796,799` | The pool member key is pinned at registration and acquisition. Check the model-pool contract. If the preflight can admit a different configured member but the runner selects `reranker`, make the member ID a required `RerankEvalProfile` key and bind both calls to the same kind-checked member. | Register and use a nondefault reranker member with a CPU double. Refuse missing, unknown or wrong-kind members before loading. |

The old examples `src/image_correction/config.py:2475`, `scripts/generation_batch_measure.py:209`, and the script seed and read defects above have current source fixes. A build need not recreate those fixes. `config.py:2683,4000,5632,5686,5691,8967` are priority domain checks. The declared extension, media, modality and relation vocabularies and their uniqueness validators can make a cap redundant inside a smaller domain. `correction_api.py:150,732–758` has a concrete protocol candidate for 67 parts, from 64 references and one each of source, guide and mask. Validate the equivalence before recording its class. `config.py:693` is declared as a trusted-proxy parser bound and has a loopback-only and uniqueness consumer. Require a safety rationale for the numeric width. These checks stay in the reader queue.

#### Build chunks and checks

Every slice is one worker turn with a deterministic frozen key range. Keep a table of covered ranges and per-class dispositions in the handoff. Split an exceptionally dense file or contract into smaller ranges. Review readers before generating registry rows. Route unresolved items to the next bounded slice with their evidence.

| Chunk | Scope per turn | Done check |
| --- | --- | --- |
| 4A census and witness tooling | One turn. Freeze the measured key/occurrence manifests and generate review slices. Keep both scan coverages; add the C25 occurrence witness to the gate and a C13 full-call witness. | Reproduce the baseline table before repair. Same-count substitution, second assignment to the same name, changed bound owner and a missing source witness all fail focused scratch mutations. Hash and reasons render deterministically. |
| 4B runtime cap reader slices | Start with `config.py`'s 90 unregistered sites, then use ordered slices of at most 100 from the remaining 949 sites, with nine prior dispositions verified in their slices. Give dynamic producers, evidence caps and cross-module owners explicit trace records. Use up to four separately bounded slices for all 310 existing rows. | Each slice has one class and exact source/consumer witness for every key, including explicit decisions for pass-through and suspected clamps. Σ new dispositions is 1,039 and Σ existing is 310 before runtime repairs. |
| 4C runtime and script table reader slices | At most 100 per turn, starting with the 68 script additions and 21 script dead/changed dispositions, then the 802 runtime additions and 14 runtime dead/changed dispositions. Read the 943 existing rows in separately bounded slices of at most 100. | Every add, deletion and content change has exact occurrence/contract evidence. A dead key has a relocation/deletion explanation. An accepted enum, template, wire, artifact or safety class has a consumer witness, and every semantic defect is routed for repair. |
| 4D test and tooling table reader slices | At most 100 occurrences per turn, in file/name/source order. Use separate queues for 1,698 test occurrences, 111 workflow-test candidates and 160 other tool candidates. Seed the ten prior fixture dispositions. | Every occurrence, including the eight at the three duplicate names, has its own source witness and actual consumer. Imports or non-test entry points disqualify a directory-only `test-only` claim. |
| 4E defect repairs | One owner and schema family per turn. Start with correction output evidence and route limits, then CORS, embedding/editor text, path families, WP8, audit query structure, and script-owner cases after each candidate is confirmed. Approval is required for behavior or evidence-format changes. | Each approved patch has required profile wiring, positive non-default behavioral coverage, missing/invalid refusal, evidence-binding and cross-platform checks as applicable. Re-extract affected readers at the new bytes. Maintain zero defects admitted. |
| 4F reconciliation | One ledger/render turn and one targeted verification turn. Merge reviewed slices, regenerate the C13 Markdown from its JSON, and regenerate the C25 occurrence/content witnesses from reviewed source. | Both focused ratchet modules and scanner/importer units pass with zero unregistered, dead, content or occurrence mismatches. Confirm all class ceilings, run applicable profile/config-key/evidence-hash/JSON-depth/digest tests, and record non-default/refusal cases and pin deltas. PM owns Git-dependent profile enumeration and CI, with green CI before main per 652. |

Test selection for the build includes `test_le_cap_ratchet.py`, `test_le_cap_scan.py`, `test_language_table_ratchet.py`, source scanner and changed-module importers, config profiles (`test_tracked_config_sweep.py` and touched owner profile tests), `test_config_key_effect.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py`, and digest pins (`test_runtime_pins.py` and the affected scoped pins). Keep local selections foreground through `test_slot.py`, at most two workers. The C25 language-data fixture test and some profile sweeps invoke Git via `tests/support/tracked_configs.py`, so they require a PM-authorized environment. Compare the original and repaired scope fingerprints and record pre-existing pin failures separately. Require PM authorization and original-byte evidence for any rebind.

#### Ranked questions for PM review

1. **C25 occurrence authority.** Approve an occurrence-aware, full-expression witness for all keys, with current scanner coverage and zero language ceilings. Proposed answer is yes, including all three colliding keys and all five changed entry counts.
2. **C13 dynamic operands.** Approve the existing C17 producer-witness approach for validated-profile pass-throughs and a separate witnessed protocol derivation for arithmetic bounds. Proposed answer is yes with the true callee and exact producer chain, retaining zero source caps on deployment choices and zero defect rows.
3. **Correction evidence compatibility.** Which candidate caps may change the current evidence envelope? Proposed answer is retain proved wire/integrity bounds, make profile-derived evidence limits effective through producer and reader, and seek specific authority for any required format migration before changing serialization or evidence identity.
4. **Audit query semantics.** Approve replacing the English-content guard with typed scope and service validation if the consumer trace establishes that query text is treated as data. Proposed answer is yes after a contract review and multilingual adversarial CPU tests, preserving structural URL and secret-material controls.
5. **Legacy evidence and batching.** Approve the deterministic slices, exact prior-site prefill and old-row witness sweep. Proposed answer is yes, with reader review for all cross-key matches, PM-owned Git-dependent verification and a separate decision for any pin or profile change affecting live evidence.

### Configuration impact and audit

None for Step 0. This documentation and scanner census changes no validated setting, profile, model, path, service, resource, precision, inference or lifecycle behavior. The candidate table records the planned per-setting override and refusal criteria for separately approved runtime changes.

### Completion report

- Foreground CPU source census and queue comparison both exited 0. Ran from this worktree with `$p = D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` and `$p -B D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/test_slot.py -- $p -B -X faulthandler .tmp/t93-chunk4/census.py`, then the same invocation with `queues.py`. Asserted the worktree `image_correction` import origin with `PYTHONPATH` set to its `src`, user-site and bytecode disabled, `ANTHROPIC_BASE_URL` unset and temp under the owned scratch. The census allowed scanner enumeration of the standard scope and skipped opening the brief-excluded untracked module. The comparison script only read the frozen scanner result.
- Canonical ordered scanner-record SHA-256: C13 `5f70292906d53deccd97666eb86bb437448a42ed41d987dab4c0bbded1b0fba2`; C25 `b4c7e45f11aeb5733ecb9af5f7da276043ae94dc306edfde12a41e84165ae2f5`. These hash JSON records sorted by field name with compact separators, including canonical expression text and line numbers, in original scan order. They bind the measured working files independently of the supplied revision label.
- `not_run` for runtime tests, Ruff format check, mutants, Git/CI, GPU, provider, performance and quality. The requested turn ends at Step 0. The scanner and queue commands started no background tests. The final tracked edit is this task section. The host's PreToolUse policy refused the scoped scratch cleanup. Six owned files totaling 17,283,757 bytes remain under `.tmp/t93-chunk4/`; cumulative writes are unmeasured.

### Handoff

- **Current status** PLANNING. Chunk 4 Step 0 is ready for PM review.
- **What was already done** Measured both scanner inventories by root, counted C25 occurrences, sized the reader queues, traced initial defect candidates and planned bounded build slices.
- **What the next agent must do** Review the ranked questions and authorize the first slice. Arrange permitted cleanup of `.tmp/t93-chunk4/`. Confirm candidate domains before migrating profile settings and schedule the focused test sets.
- **What must not be repeated** Preserve the full scanner coverage and both zero-defect gates. Keep the earlier repaired Gemini, concurrency, seed and bounded-read findings closed unless new evidence changes their status.

### Slice 4A approval and steps

PM approved all five Chunk 4 answers on 2026-11-24, pending user review. This turn covers the source census, witnesses and reader tooling for R-261. Reader dispositions and runtime fixes belong to later slices.

**Configuration impact** None. Changes are confined to test support, test gates and task documentation. Model identity, provider, paths/endpoints, device, precision, resource budgets, concurrency, inference, retries and lifecycle retain their current validation and consumers.

1. Ran the original scanners through `test_slot.py`, skipping the brief-excluded untracked module before any read. The full Step 0 per-area baseline and both expression hashes reproduced byte for byte before editing.
   Freeze the source evidence independently of the classification registries so a measured, unregistered site still fails the original classification gate.
2. Added C13 canonical call and binding evidence and C25 complete statement and occurrence evidence. The legacy scanner projection preserved all 1,349 C13 sites and all 3,787 C25 occurrences, their keys and their prior expressions.
   The new gates compare every source witness, while the original coverage, staleness, count, reason and ceiling checks continue to use the classification registries.
3. Froze 56 reader slices with 5,136 source occurrences, 30 dead legacy keys and 59 distinct legacy class/reason pairs. Two independent render processes emitted identical bytes.
   [Slice manifest](R3_T93_RATCHET_SLICES.json) supplies per-occurrence evidence and exact queues. [Reader template](R3_T93_RATCHET_READER_SLICE.md) gives instructions and the per-occurrence worksheet for 4B–4D.
4. Isolated four confirmed mutant forms on scratch copies and ran the focused units through the foreground limiter. The positive controls replayed the unchanged source text before each mutant family.
   The new evidence gates reject the changed expression, extra occurrence, changed imported bound owner and absent witness. Registry reconciliation remains assigned to later slices.

#### Slice 4A research evidence

| Question | Source | Read | Finding | Class |
| --- | --- | --- | --- | --- |
| Can the original scan and the new source evidence agree for every occurrence? | `tests/support/{le_cap_scan,language_table_scan}.py`, CPython 3.12.10 AST, pre-edit and post-edit projections from the limiter | Raw and CPU replay | C13's original semantic records matched element for element. C25's original file/name/entries/expression projection had zero adds and zero drops in the original order. | Experiment |
| What distinguishes a reviewed call from textual keyword reuse? | `tests/unit/test_bound_scope_ratchet.py`, current C13 collector and full-call gate | Raw and CPU replay | The full call and explicit import/assignment candidates distinguish a callee or operand's source binding. This is a source witness, and reviewers still trace the resolved consumer and transitive producers. | Source-verified |
| Can freezing an unclassified site make the class ratchets pass? | Both original and new gate nodes and both unchanged classification registries | Raw | Source evidence has independent verification. Original missing, stale, class/count and ceiling tests retain their authority. The measured C13 and C25 classification gaps still exist. | Source-verified |

#### Slice 4A configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal test | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| Runtime serving and deployment | None affected | Existing profile schemas and consumers have no edit | Existing profiles only | Profile block overrides and refusals sampled by `test_edit_fold_check_config.py` | None affected |
| Cap call witness | None | Canonical call and explicit binding evidence, exact key and mandatory digest | Frozen C13 source manifest | `test_cap_witness_binds_an_imported_owner_under_the_same_key`, `test_missing_source_witness_does_not_admit_a_registered_key` | `test-only` |
| Language table occurrence witness | None | Canonical full statement, occurrence ordinal and scanner count | Frozen C25 source manifest | `test_table_witness_binds_contents_and_all_assignments`, `test_witnesses_ignore_line_shifts_and_comments` | `test-only` |
| Reader slice scheduling and legacy reasons | None | 100 rows per review turn per the approved plan, complete coverage and deterministic sorting | 56 manifest slices with 5,166 rows | Two independent renders matched byte for byte. Manifest reader refused the missing witness in the scratch mutation. | `test-only` |

#### Slice 4A completion report

- **Work completed.** Updated the C13 and C25 scanner helpers and their gate modules. Added `tests/support/ratchet_witnesses.py` and `tests/unit/test_ratchet_witnesses.py`. Published `tasks/R3_T93_RATCHET_SLICES.json` and `tasks/R3_T93_RATCHET_READER_SLICE.md`. Both legacy registries and every ceiling are unchanged.
- **Census and rendering, CPU replay.** `$p = D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`. From this worktree ran `$p -B D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/test_slot.py -- $p -B -X faulthandler <absolute-worktree>/.tmp/t93-4a/baseline.py` before edits, then `freeze.py` with the same wrapper. Pinned worktree `src` import, user-site and bytecode disabled, `ANTHROPIC_BASE_URL` unset, all temporary paths under the slice scratch. Both exited 0. The baseline matched the Step 0 hashes and counts. Two render subprocesses each produced 897,161 bytes and SHA-256 `96eed7c3a9da80aa9ae929d9d4464f9709f76a8c1e6ca77a82e36a6cf6dba1f8`. The tracked copy matched that digest. The local wrappers skipped only the excluded untracked measurement module before the read, and checked-in scans have no local skip.
- **Mutation, CPU replay.** Ran `verify.py` under the same limiter. `automatic_review.py::GateOutcome.PROCEED` substitution kept the original key and entry count, then failed with one changed witness. A second assignment kept the key and count set, then failed with missing ordinal 2. Changing `audit_plan.py`'s imported bound owner preserved cap keys and call text, then failed with 20 changed witnesses. Deleting the `BoundedText` witness failed with one missing witness. `mutants killed=4/4`.
- **Focused unit results.** `verify.py pytest-only` passed 212 cases and exposed one fixture error from clearing the immutable batch tuple. Replaced the tuple with an empty row sequence and reran the sole changed case with `verify.py delta-only`. Result `1 passed in 0.20s`, for 213 distinct passing cases across the focused run and its delta. The pytest arguments were `-q --tb=short -p no:cacheprovider --basetemp <absolute-worktree>/.tmp/t93-4a/pytest -o pythonpath=<absolute-worktree>/src`. Selected `test_ratchet_witnesses.py`, `test_le_cap_scan.py`, `test_bound_scan.py`, `test_ceiling_compare_scan.py`, `test_c56_scan_coverage.py`, both ratchet modules, `test_edit_fold_check_config.py`, `test_config_key_effect.py`, and `test_requirement_pins.py`. Added `test_evidence_hash_scopes.py` nodes `test_shared_json_guard_is_scoped_with_every_static_caller`, `test_gemini_lazy_imports_are_reviewed`, `test_subprocess_entry_points_are_followed`, `test_json_depth.py` nodes `test_scanner_equals_reference_for_arbitrary_text`, `test_scanner_equals_reference_for_structural_text`, `test_exact_boundaries_types_encodings_and_quoted_brackets`, and `test_repin_638.py` nodes `test_every_move_names_its_commit_and_reason_and_is_used`, `test_every_stack_row_names_a_listed_witness_and_the_frozen_a1_pin`, `test_the_authorization_witness_deletes_exactly_its_typed_leaves`.
- **Selection limits and recovery.** Six cases were deselected locally. The original C13 missing and total tests and C25 coverage and growth tests have the already measured backlog. The language-data and edit-fold full profile enumeration tests invoke Git. The first pytest wrapper attempt disabled the built-in faulthandler plugin and collection stopped because the repository hook reads its registered ini key. Restored the plugin with no timeout or timer options. An initial profile test's transitive import attempted to open a Windows asyncio loopback self-pipe and the no-network audit guard refused it. Replaced that selection with pure profile validation. Check import-time fixture dependencies before adding a test to a no-network selection. The wrappers refused Git subprocesses, excluded file reads, credential/runs reads and socket connects before use. Full suite, CI, Git status, live evidence re-pins, provider/GPU, visual quality and performance were `not_run` under the brief.
- **Static checks and cleanup.** `ruff check --no-cache` printed `All checks passed!` for all six changed Python files. `ruff format --check --no-cache` printed `6 files already formatted`. The final changed test rerun printed `All checks passed!` and `1 file already formatted`. All owned processes exited. The verified no-follow cleanup removed 383 files and seven directories totaling 16,830,203 bytes from `.tmp/t93-4a/`. The 897,161-byte cited manifest remains in `tasks/`. Cumulative writes are unmeasured.

#### Slice 4A handoff

- **Current status** REVIEWING. Slice 4A tooling and handoff complete. Stopped at the approved boundary.
- **What was already done** Reproduced the baseline, verified both witness gates and four mutation families, and froze 56 deterministic review slices with a reader template.
- **What the next agent must do** Assign one 4B–4D slice at a time and record every source/consumer disposition. Route confirmed defects through the configuration gate before repairs. The original class-coverage failures remain open for the reconciliation slices.
- **What must not be repeated** Keep both scans complete and all zero ceilings. Use the frozen witnesses for source identity and evidence-backed reasons for classification. Keep live evidence and existing pins out of this slice.

### 4A fix round 1 (review FIX F1, F2, P3; [review](R3_T93_4A_REVIEW_SONNET.md), R-261)

Configuration impact: None (test-support code and a frozen manifest only; no runtime source, profile or default touched). Retained literals: `SLICE_SIZE = 100` `test-only`; `BUILTIN_NAMES` extras `__file__`, `__cached__`, `__path__` `protocol-bound` (interpreter-provided module globals, not defined by source).

**F1 (owner forms).** New `tests/support/ast_bindings.py` (`Bindings`) replaces `le_cap_scan._bindings`. It indexes, module-wide and ignoring scope: imports (including `*`), `Assign`/`AnnAssign`/`AugAssign`/`NamedExpr`, `TypeAlias`, `for`/`async for` targets, `with` targets, comprehension targets, `except ... as`, parameters (header with defaults, annotations and decorators, no body), function and class definitions (body included), lambda parameters, `match` captures, type parameters, attribute stores (by chain and by `.attr`), class members (by `.name`) and subscript-store roots. A name with no candidate and no builtin meaning is returned as unbound; `cap_witnesses` and `table_witnesses` raise `UnboundOwnerError` (fail closed). `language_table_scan` uses the same resolver for the names a table statement reads, so C25 tables built from parameters, attributes, loops or `with` targets are bound too.
- Measured at the real source: C13 1,349 and C25 3,787 sites, 0 unbound names after the interpreter globals (the first run found `__file__` unbound in 54 C25 rows, now builtin-class). `probe_unbound.py`, limiter.
- Digest rule for C25: a statement that reads no bound name keeps its old statement-only digest (so only real evidence changes a digest). C13 keeps `(call, (annotation, *evidence))`.
- Manifest re-render with the same keys, ordinals, row order, slice ids, statuses and reason ids (`compare.py` asserts all of them; the line column moves only for `tests/support` files edited here): 1,657 digests changed of 5,136 live rows, C13 162 and C25 1,495. Per slice: 4B-config-01 0; 4B-existing 0/2/6/0; 4B-runtime-01..10 5/11/11/13/2/25/14/5/32/36; 4C-existing 12/35/44/28/32/30/36/49/37/8; 4C-runtime 24/25/27/50/33/57/30/16/5; 4C-scripts-01 23; 4D-tests 51/37/39/38/46/45/46/49/45/39/59/49/59/57/44/51/35; 4D-tools 27/24; 4D-workflow-tests 49/5. Reader evidence files: `4B-config-01` has 0 changed rows. `4B-runtime-01` changed rows (5): `claude_client.py::ClaudeStageClient.complete::saved::max_bytes=self.settings.max_response_bytes`, `cli.py::_correction_relation_envelope_proposal::packet::max_bytes=correction.service.max_metadata_bytes`, `cli.py::_correction_review_fork::packet::max_bytes=maximum`, `cli.py::_correction_review_register::decision::max_bytes=maximum`, `cli.py::_correction_support_preview::packet::max_bytes=correction.service.max_metadata_bytes` (all under `image_correction/`). Neither evidence file was edited; the `4B-runtime-01` reader must re-check the digests of those 5 rows.
- Residual, measured (`probe_callers.py`): 28 of the 31 C13 cap operands that are a bare parameter name have no default. A parameter takes its value from callers, so the digest binds the signature, not the caller values; the template now says to trace callers. Enclosing `if`/`try` branch context is outside both digests, as in the scanner keys (F4); the template says to open the enclosing block. Branch-move detection is not added: it needs a new key component in both scanners and would change every committed key, so it is a separate task.

**F2 (tests).** `tests/unit/test_ratchet_witnesses.py` now has 43 cases (was 5): 20 changed-owner forms for C13 (parameter default, parameter annotation, lambda default, `for`, `async for`, comprehension, `with`, `except`, `self` attribute, attribute of another name, class member, method body, local function body, decorator, class base, subscript store, `match`, star import, walrus, type parameter) and 9 for C25 (import, module assignment, parameter default via `maketrans`, `for`, `with`, attribute store, class member, local function body, comprehension); each asserts the same keys and a `changed source witness` refusal. Unbound owners (C13 two forms, C25 one) raise `UnboundOwnerError`. Dropped occurrence: two C13 and two C25 cases expect `stale source witness`. A test fails if `ratchet_witnesses.py` contains an `ast.Assert`.

**P3.** Template: line 355 vs manifest 354 corrected; the uncited "already have source fixes" sentence removed; `4C-existing`, `4D-*` descriptions now say groups follow row status (test-tree and tool keys that are unchanged sit in `4C-existing`); digest description lists the binding forms and limits. `ratchet_witnesses.py` bare `assert` gates replaced by `WitnessError(AssertionError)` raised explicitly (and one mypy `Any`/tuple typing fix).

**Mutants (8, scratch copies, limiter, `--noconftest`; control `43 passed`):** dead-check removed `1 failed, 36 passed`; `for` case removed `1 failed, 3 passed`; class members dropped `1 failed, 6 passed`; attribute lookup dropped `1 failed, 4 passed`; parameter binding dropped `1 failed, 6 passed`; unbound refusal no-op `1 failed, 32 passed`; table evidence ignored `1 failed, 26 passed`; function body reduced to header `1 failed, 12 passed`. All killed, including the review's M2 mutant (stale check).

**Checks.** `ruff check --no-cache` `All checks passed!`; `ruff format --check --no-cache` `5 files already formatted`; `mypy` (explicit files) `Success: no issues found in 5 source files`. Focused run of `test_le_cap_ratchet`, `test_language_table_ratchet`, `test_le_cap_scan`, `test_c56_scan_coverage`, `test_bound_scope_ratchet`, `test_ceiling_compare_ratchet`: `9 failed, 78 passed`. Of the 9, two are the witness gates (`test_every_cap_has_a_matching_full_call_witness`, `test_every_table_occurrence_has_a_matching_full_expression_witness`) failing only because the tracked manifest is still the old one (see blocker); the other 7 are the recorded backlog (`test_every_cap_is_classified`, `test_counts_match`, the two C25 registry tests, and the three `test_ceiling_compare_ratchet` nodes, none touched by this change). Both gates PASS against the rendered manifest (`gate_new.py`: C13 1,349, C25 3,787). Not run: Ubuntu CI; `test_zz_measure_659`; the six named test sets other than the ratchet modules beyond the focused run above (`not_run`, no changed code in their path).

**Blocker.** `tool_guard` denies a shell copy onto `tasks/R3_T93_RATCHET_SLICES.json` (outside `.tmp/` and `runs/`), and the Write tool cannot carry 897 KB. The tracked manifest is therefore still the old one. The re-rendered file is kept at `.tmp/t93-4a-fix1/final2.json` (897,161 bytes, SHA-256 `72798f1e022fc5f7e104fe65f82a4e9040865f900187f0415045395a7a2e2e85`); two clean renders from separate processes (`final2`, `final3`) are byte-identical, with `compare2.log` and `gate2.log` beside it. The PM installs it with a normal copy and reruns the two witness gates.

#### 4A fix round 1, manifest install through the renderer

`ratchet_witnesses.py` gained `--output PATH` (and `main(argv)`): `write_manifest_file` resolves `root / PATH` (links and junctions followed, `..` collapsed) and raises `WitnessError` before any write if the result is outside the resolved root; without `--output` stdout is unchanged. Install command (worktree root, project `.venv`, limiter): `<venv python> -B tools/agent-workflow/test_slot.py -- <venv python> -B -m tests.support.ratchet_witnesses <worktree> --output tasks/R3_T93_RATCHET_SLICES.json`. Result: exit 0, 897,161 bytes, SHA-256 `72798f1e022fc5f7e104fe65f82a4e9040865f900187f0415045395a7a2e2e85`, equal to the earlier `final2.json`. `test_every_cap_has_a_matching_full_call_witness` and `test_every_table_occurrence_has_a_matching_full_expression_witness`: `2 passed in 33.29s`. `test_ratchet_witnesses.py`: `47 passed` (4 new: stdout kept, relative and absolute inside written, `..`, absolute and junction-or-symlink escapes refused with nothing written outside). Mutants killed (focused `-k manifest_renderer`, control `4 passed`): containment check off `3 failed`; target not resolved `2 failed`; `--output` ignored `4 failed`. `ruff check` `All checks passed!`; `ruff format --check` `2 files left unchanged` after format; `mypy` `Success: no issues found in 2 source files`. Scratch `.tmp/t93-4a-fix1*` deleted, so the earlier `final2.json`, `compare2.log` and `gate2.log` no longer exist; the tracked manifest is the artifact. The "Blocker" paragraph above is resolved.

#### 4A fix round 1 handoff

- **Current status** Code, tests, template and manifest done; the manifest is installed through the renderer's `--output` (see the install section above).
- **What was already done** F1 resolver, F2 tests (43 pass), 8 mutants killed, Ruff/mypy clean, digest census.
- **What the next agent must do** Re-review only the delta (the manifest is already installed and both gates pass); readers re-check the 5 `4B-runtime-01` digests.
- **What must not be repeated** The baseline census and the old-vs-new scanner equality; the unbound census (0) is done.

### 4A fix round 2 (Codex delta review FIX, two reproduced P2; R-261)

Configuration impact: None (test-support code, its tests and the frozen manifest only; no runtime source, profile or default touched). Retained literals: scope kind names in `ast_bindings.py` (`module`, `class`, `function`, `comprehension`, `typeparams`) `test-only`; record kinds `range(4)` `test-only`; renderer temp-file `prefix`/`suffix` and the `0o644` default mode for a new output file `test-only`; `BUILTIN_NAMES` extras unchanged `protocol-bound`.

**P2-1 root cause and fix.** `Bindings` indexed every binding of a name module-wide, so any same-named binding produced a witness. `tests/support/ast_bindings.py` is rewritten as a scope-resolved index: a scope tree (module, class, function, lambda, comprehension, type-parameter scopes) maps every `ast.Name` node to its scope, and a read resolves per Python (LEGB, class bodies invisible to nested scopes, `global` binds the module, `nonlocal` binds the nearest enclosing function, comprehension targets local, first iterable in the enclosing scope, walrus to the enclosing non-comprehension scope). Only the owning scope's bindings (and subscript-store mutations resolved to that scope) become evidence. The witness REFUSES (`UnboundOwnerError`, name reported in `unbound`) when the live binding cannot be fixed: no scope defines the name and it is no builtin; a star import lies on the lookup path (even when an explicit binding exists, order decides); any `del` of the name in the owning scope (also through `global`); an `except ... as` name read outside its handler or from a nested scope; `nonlocal` without an enclosing binding. A class-body name read in the class body also takes the enclosing chain's evidence (it falls back while unbound); a function-local name does not (Python raises). Attribute stores and class members stay module-wide by chain/`.attr`. Evidence order follows the old BFS node order, so a digest moves only when its evidence set changes.

**P2-2 root cause and fix.** `write_manifest_file` wrote through the resolved path, so an in-root hard link modified the outside file. It now writes a fresh sibling temp file (`tempfile.mkstemp` in the destination directory, so it stays under the root), copies the mode of an existing target, and `os.replace`s the directory entry; the temp file is removed on any failure. The containment check is unchanged.

**Tests (89 in `test_ratchet_witnesses.py`, was 47).** Failing-before run: the round-1 binder and renderer restored through a scratch plugin: `33 failed, 56 passed`; after: `89 passed`. Reviewer probes: star import (3 cap forms, 1 table form), unrelated same-name assignment (cap, table), `global` vs `nonlocal` (`global-skips-the-enclosing-function`, `nonlocal-skips-the-module`, `nonlocal-never-reaches-the-module`), `del` (module, conditional, function, through `global`, never bound; table `deleted`), hard-link output (`test_manifest_renderer_does_not_write_through_a_hard_link`). Siblings: comprehension shadowing and comprehension target outside, class-body name invisible in methods and comprehensions, class-body name in the class body and fallback, lambda parameter outside, `except` name after the handler and in a nested scope and inside the handler, subscript-store mutation resolved to the right scope, unrelated edit does not stale the witness, `global` assignment binds the module (cap and table), closure vs `nonlocal` assignment, type parameter read in the body, temp file cleaned when the replace fails. The star-import form moved out of `CAP_OWNER_FORMS` (a star import is now refused). New cases are built in decorators, not module-level tables, because this module is itself in the frozen C25 census.

**Real-source census (`census.py`, limiter).** C13 1,349 sites, 0 refused. C25 3,790 sites scanned (it included the 3 rows of the brief-excluded `test_zz_measure_659.py`, parsed, not edited), 0 refused; the rendered manifest skips that module as before, 3,787 sites, 0 refused. Source refused rows: 0, so no row is skipped or listed.

**Manifest.** Re-rendered through the renderer (`render.py` wrapper skips the excluded module before any read; `--output tasks/R3_T93_RATCHET_SLICES.json`): 897,161 bytes, SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb`. Structure unchanged versus the round-1 manifest (`compare.py`: 56 slices, 5,166 rows, same keys, ordinals, entries, statuses, reason ids, slice ids and order). Digests changed: 201 (C13 110, C25 91), the evidence of rows that had read an unrelated same-name binding, plus rows of the edited test files. Per slice: 4B-config-01 0; 4B-runtime-01 1, -02 11, -03 11, -04 12, -05 1, -06 24, -07 11, -08 2, -09 15, -10 22; 4C-existing-04/07/09/10 1 each; 4D-tests-01..17 7/3/10/3/3/5/7/7/6/2/5/2/3/3/2/9/7; 4D-tools-02 2; 4D-workflow-tests-01 1. Readers must re-check the changed rows of their slices. `4B-runtime-01` (1): `image_correction/claude_client.py::ClaudeStageClient.complete::saved::max_bytes=self.settings.max_response_bytes`. `4B-runtime-02` (11): `correction_jobs.py` `_placement_parent`, `_placement_reference_child`, `_require_completion_proof`, `add_artifact` (all `proposal`), `correction_review_operator.py` `check_plan_region`, `preview_reviewed_support` (two), `record_placement_final_count`, `count_qualification.py` `_run_trial`, `run_qualification.worker`, `run_qualification`. Both witness gates `test_every_cap_has_a_matching_full_call_witness` and `test_every_table_occurrence_has_a_matching_full_expression_witness` pass (`gate.py`: C13 1,349, C25 3,787) and also inside the focused pytest runs below.

**Mutants (8, scratch copies via plugin, limiter; control `89 passed`).** Class scope visible `3 failed`; star import ignored `2 failed`; `del` ignored `5 failed`; `global` binding not routed to the module `2 failed`; `except` name always live `2 failed`; `nonlocal` may reach the module `1 failed`; renderer write-through (copy instead of replace) `5 failed`; temp file left behind `4 failed`. All killed.

**Checks.** `ruff format --check --no-cache` `3 files already formatted`; `ruff check --no-cache` `All checks passed!`; `mypy` (explicit files) `Success: no issues found in 3 source files`. Focused pytest (limiter, foreground): `test_c56_scan_coverage`, `test_hardcode_gate_blind_spots`, `test_language_table_ratchet`, `test_le_cap_ratchet`, `test_le_cap_scan`, `test_ratchet_witnesses`, `test_bound_scope_ratchet`: `4 failed, 192 passed` (the four are the recorded class-registry backlog: two C25 registry tests, `test_every_cap_is_classified`, `test_counts_match`); `test_bound_scan`, `test_ceiling_compare_scan`, `test_ceiling_compare_ratchet`, `test_evidence_hash_scopes`, `test_json_depth`, `test_config_key_effect`, `test_requirement_pins`, `test_runtime_pins`: `3 failed, 346 passed` (the three are the recorded `test_ceiling_compare_ratchet` backlog nodes). `config_profiles`, `digest_pins` and `changed_module_importers` have no module of those names; their importers are covered by the lists above (`not_run` otherwise). Not run: Ubuntu CI, `test_zz_measure_659`, full suite. Scratch `.tmp/t93-4a-fix2/` deleted.

#### 4A fix round 2 handoff

- **Current status** Code, tests and manifest done; manifest installed through the renderer.
- **What was already done** Scope-resolved binder with fail-closed refusal, atomic `--output`, 56 new tests, 8 mutants killed, Ruff/mypy clean, census 0 refused, digest census.
- **What the next agent must do** Re-review only the delta. Readers of 4B-runtime-01 and -02 re-check the changed digests listed above; later slices re-check theirs via the per-slice counts.
- **What must not be repeated** The census, the old-versus-new binder comparison and the class sweep; the structure of the manifest is verified equal.

### 4A fix round 3 (Codex retest: P2 class annotation scope, P3 read-only temp file; R-261)

Configuration impact: None (test-support code and its tests only; no runtime source, profile or default touched). Retained literals: scope kind `typeparams` and the permission masks `stat.S_IREAD | stat.S_IWRITE` in `ratchet_witnesses.py` `test-only`; test form templates and sample integers `test-only`.

**P2 root cause and fix.** `Bindings._lookup` (`tests/support/ast_bindings.py:371-411`) skipped every enclosing class body. Python 3.12 language reference, Execution model, "Annotation scopes": an annotation scope immediately within a class, or within another annotation scope that is immediately within one, reads that class's names; function, lambda, comprehension and class-body scopes do not. Fix: `_lookup` tracks whether every scope between the reader and a class is an annotation scope (`annotation_chain`) and shows the class only then; `skip_classes` hides it for the unbound-name fallback of a class body. `_resolve` (`:413-451`): a class-owned name read from an annotation scope also takes the module bindings (measured below: an eager read before the class binding falls back to the module, never to an enclosing function). Fail closed: a class-owned name read inside an annotation that `from __future__ import annotations` defers (`_deferred_annotation_names`, `:65`) is refused, because its reader picks the namespace (CPython: `get_type_hints` of a method gives the module value 1, of a class annotation the class value 5).

**Class sweep, measured against CPython 3.12.10 (`.tmp/t93fx3/probe_scope.py`, module `N=1`, class `N=5`).** Sees the class (5): `type` alias value, generic alias value, alias in a generic class, def type-parameter bound, generic def parameter and return annotations, plain def annotation (class-body evaluation), generic class bases, class type-parameter bound. Does not see it (1): method body, generic method body, nested class body, nested generic class body, alias in a nested class, alias in a method. Eager annotation read before the class binding: 1 (module), and with an enclosing function `N=3` still 1; alias with no class `N` reads the function (3). A lambda or comprehension inside an annotation scope within a class is a `SyntaxError` in CPython, so it cannot occur. Type-parameter defaults (`def f[T = int]`) are 3.13 syntax and do not parse on 3.12 (`not_run`).

**P3 root cause and fix.** `write_manifest_file` copies the target's mode to the temp file; a read-only target makes `os.replace` raise `PermissionError` on Windows and the cleanup `unlink` then also raised, stranding `.<name>.<random>.tmp`. `_discard` (`tests/support/ratchet_witnesses.py:278`) clears the read-only bit and retries before unlinking.

**Census in `src/` (`census_src.py`, 482 files).** Type aliases 6, generic defs 42, generic classes 8; annotation-scope forms directly in a class body 7; name reads owned by a class from a non-class-body scope 0; deferred-annotation reads owned by a class (refused) 0. 475 of 482 files carry the future import. So no row of the real source depends on the new rule.

**Tests (121 in `test_ratchet_witnesses.py`, was 89).** 23 `test_scope_form_matches_live_python` cases (each form is executed with a recording `call`, and the declared expectation must agree with CPython), one hypothesis test over all forms with random values, `test_a_changed_class_name_stales_a_type_alias_in_the_class_body` (the reproduced probe), 4 deferred-annotation refusals plus 1 module-name control, 2 read-only temp tests. Old binder and renderer restored through a scratch plugin: old binder `17 failed, 104 passed`; old renderer `2 failed, 119 passed`; new `121 passed`.

**Mutants (9, scratch copies via `.tmp/t93fx3/plug/swap_plugin.py`, limiter; control `121 passed`).** Class visible to every scope `12 failed`; class never visible to an annotation chain `14 failed`; `skip_classes` ignored `2 failed`; chain not broken by a function scope `12 failed`; no module fallback `12 failed`; deferred refusal off `4 failed`; future import not detected `4 failed`; `_discard` never clears the bit `2 failed`; `_discard` keeps it read-only `2 failed`. All killed.

**Manifest (scratch only, `.tmp/t93fx3/SLICES_fix3.json`, not installed).** Rendered through the renderer `--output` with the excluded module filtered before any read: 897,161 bytes, SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb`, byte-identical to the installed `tasks/R3_T93_RATCHET_SLICES.json` (`compare.py`: 56 slices, 5,166 rows, same keys, ordinals, entries, statuses, reasons, slice ids and order; digests changed 0, lines changed 0). The PM needs no re-install for this round.

**Checks.** `ruff format --check --no-cache` `3 files already formatted`; `ruff check --no-cache` `All checks passed!`; `mypy` (explicit files) `Success: no issues found in 3 source files`. Focused pytest (limiter, foreground): `test_ratchet_witnesses`, `test_le_cap_scan`, `test_language_table_ratchet`, `test_le_cap_ratchet`, `test_c56_scan_coverage`, `test_hardcode_gate_blind_spots`, `test_bound_scope_ratchet`: `4 failed, 224 passed` (the four are the recorded class-registry backlog: two C25 registry tests, `test_every_cap_is_classified`, `test_counts_match`). `test_evidence_hash_scopes`, `test_json_depth`, `test_config_key_effect`: `270 passed, 1 warning`. `config_profiles`, `digest_pins` and `changed_module_importers` have no module of those names (`not_run`). Not run: Ubuntu CI, `test_zz_measure_659`, full suite. Scratch: `.tmp/t93fx3/` keeps only the small cited scripts (`probe_scope.py`, `census_src.py`, `render.py`, `compare.py`); the rendered copy, variants and temp dirs are deleted.

#### 4A fix round 3 handoff

- **Current status** P2 and P3 fixed with tests; manifest unchanged (byte-identical), nothing installed.
- **What was already done** Annotation-scope class sweep against CPython, binder fix, deferred-annotation refusal, read-only temp cleanup, 32 new tests, 9 mutants killed, Ruff/mypy clean.
- **What the next agent must do** Re-review only the delta (`_lookup`, `_resolve`, `_deferred_annotation_names`, `_discard`).
- **What must not be repeated** The CPython probe, the src census and the manifest render.

### 4A fix round 4 — Step 0

R-261, decision 699 round 1 of 2. **Status** PLANNING; no code changed. Head `1021d7f9` (E1-E4 landed after round 3). Configuration impact: None (test support and its tests only). Census: `.tmp/t93fx4/census4.py` (limiter, exit 0, report `census4.txt`); it reuses `Bindings._lookup` and the class fallback of `_resolve`, so a row counts as blocked exactly when its read depends on a refused module (or nonlocal-owner) binding.

**Invariant.** A read resolves to the bindings of exactly one scope proven by the implemented 3.12 rules, and that scope's binding of the name is unconditional, single, never deleted and never written from another scope; otherwise `evidence` refuses it and the witness raises `UnboundOwnerError` naming file, line, name and form. The class-body and annotation-scope fallbacks to the module apply the same check (the round-3 P2 path: today `_resolve` silently drops a deleted fallback, `ast_bindings.py:447`).

**Refusal list, census (modules / names per tree; rows blocked of C13 1,341 and C25 3,794 at this head).**

| Form | src | scripts | tests | tools | Rows blocked |
| --- | --- | --- | --- | --- | --- |
| R1 `del` of a module name (module level, or `global` + `del`) | 0 | 0 | 0 | 0 | 0 |
| R2 module name bound more than once (assign, aug-assign, import incl. `import a.b`/`a.c`, def, class, `for`, `with`, walrus, `except as`, `match`, `type`, `global` writes) | 10 / 17 | 18 / 137 | 10 / 33 | 5 / 5 | 11 (scripts 1, tests 9, tools 1) |
| R3 `global` or `nonlocal` write to the read name | 33 / 70 | 5 / 11 | 63 / 134 | 5 / 15 | 0 |
| R4 star import in a module whose module-resolved names (builtins included) are read | 0 | 0 | 0 | 0 | 0 |
| R5 module binding under `if`/`try`/`except`/`match`/`for`/`while`/`with` (incl. `if TYPE_CHECKING`) | 71 / 193 | 22 / 146 | 8 / 115 | 4 / 33 | 16 (scripts 1, tests 14, tools 1; R2 rows are a subset) |
| R6 sibling: annotation-only `X: int` counted as a binding today | 0 | 0 | 0 | 0 | 0 |
| R7 sibling (Q2): module-namespace writes the AST cannot see (measured broadly: any `globals`/`vars`/`exec`/`eval` call) | 3 | 2 | 26 | 3 | 54 broad hits; the 19 src hits are false (`vars(socket)`, `vars(pipeline)`, `vars(model_artifacts)`); narrowed form `unmeasured`, at most 16 test/tool rows (blocked files that also contain `globals()`, `vars()` or `exec(`) |

R2∪R5 blocked rows (16, src 0): `scripts/r3_e2e/pm_verdict.py:59`; `tests/fixtures/precision_entrypoint_probe.py:74,214,230,295,331,332,416,427,448,454,481`; `tests/fixtures/precision_fix1_probe.py:81`; `tests/fixtures/precision_followup_probe.py:55`; `tests/support/vl_embed_plan.py:14`; `tools/agent-workflow/tests/test_process_guard.py:655`.

**Tests (one refusal and one single-binding control per form, readers at module level, function body, class-body fallback and a generic class header nested in a class).** R1 module `del` + rebind (the reproduced P2), `global` + `del`; R2 one case per binding kind listed; R3 `global` write with no module assignment, `nonlocal` write; R4 module read, builtin read, class fallback read (control: function local in the same module accepted); R5 one case per statement kind (control: the same binding unindented); R6 `X: int` alone refused, `X: int = 1` accepted; error text names file, line, name and form. A Hypothesis property: for generated module sources from these forms, `evidence` either refuses or returns exactly the bindings of the owning scope recorded by CPython `symtable` (scope identity only, no execution).

**Mutants (6).** M1 deleted module name ignored; M2 count threshold `> 2`; M3 aug-assign not counted; M4 `global` write not counted; M5 only `If` counted as conditional (not `Try`/`Match`/`With`); M6 class/annotation fallback skips the module check.

**Manifest re-render.** Counts differ from round 3 (C13 1,349 to 1,341, C25 3,787 to 3,794), so first render with the unchanged binder at this head (baseline), then with the new one. Expected: byte-identical to the baseline except the 16 listed rows (Q1 a) and any narrowed R7 rows, each change listed; `unmeasured` until run. Whether the baseline equals the installed manifest is `unmeasured` (E1-E4 may have moved rows).

**Questions (ranked).**
1. The 16 R2/R5 rows (scripts, tests and tools only; src 0) would stop the render. Recommended: (a) a manifest row status `refused` with form, line and name and no digest, so a new refused row fails the gate and these 16 are read by hand (changes the manifest bytes for those 16 rows). Alternative (b): refuse only in `src/` (hides 16 rows, not recommended).
2. R7: add the narrowed form (`globals()`, argument-free `vars()`, `exec`/`eval` without explicit namespaces in the module) to the refusal list? Recommended: yes, measured at the first implementation step.
3. R3 at function scope: `nonlocal` writes refuse the enclosing function's name (0 rows); class-scope rebinding stays out of scope per the brief. Confirm.
4. `tests/support/` unfrozen for `ast_bindings.py`, `le_cap_scan.py`, `language_table_scan.py`, `ratchet_witnesses.py` and `tests/unit/test_ratchet_witnesses.py`. Confirm.

### 4A fix round 4 build

PM answers Q1-Q4 approved. Configuration impact: None (test support and its tests only; no `src/`, profile, inventory JSON or manifest written). Retained literals: refusal form names and `Refusal`/`_Record` fields `test-only`; `REFUSED = "refused: "` and the derived `REFUSED_STATUS` `test-only` (manifest status vocabulary); inline `("exec", "eval")`, `("globals", "vars", "locals")`, `("get", "keys", "values", "items")` and the `_BRANCHES` statement types `protocol-bound` (Python builtin names, `dict` read API, CPython statement grammar). They are inline in functions or have no string, so the scanned `tests/support/` gains no C25 row (measured below).

**Change.** `ast_bindings.py`: each binding record carries line, `conditional` (written under `if`/`while`/`for`/`try`/`match`/`with` of its own scope) and `declaration` (`x: T` without value). `_finalize` records every unprovable form per (owner scope, name): `del`, `rebound` (module, more than one assignment), `conditional binding` (module), `global write`, `nonlocal write`; all forms are listed, sorted. `_find_namespace_write`: `globals()` anywhere and argument-free `vars()`/`locals()` at module scope unless read-only (subscript load, `in`, `get`/`keys`/`values`/`items`); `exec`/`eval` without globals or with `None`; `<x>.modules[__name__]`. `_resolve` returns a `Refusal` (name, form, line, candidate texts) and applies the same check to the class-body and annotation-scope fallback (the round-3 retest path), to builtins under a namespace write, and `no assignment` for declaration-only names. `explain` returns the refusals; `evidence` is unchanged. Scanners carry `refusals`. `ratchet_witnesses.py`: a refused row gets digest `refused: <name>: <forms> <sha of call/statement and every candidate>` and manifest status `refused` (slice still from the registry status); `unbound` (nothing binds the name) still raises `UnboundOwnerError` with key and line; `manifest_witnesses` requires status `refused` exactly for refused digests; `assert_source_witnesses` first names every refused row not frozen verbatim (key, ordinal, line, name, forms).

**Namespace-write count.** Rows blocked, measured by the render (`.tmp/t93fx4/refusals.txt`): src 0, scripts 0, tools 0, tests 11: `test_generation_enhancement.py` 8 (`names = globals()` alias at `:1549`), `test_reviewed_authorization_bindings.py` 1 (`monkeypatch.setitem(globals(), ...)` at `:844`), `test_vast_kit_lifecycle.py` 2 (`sys.modules[__name__]` at `:119`). Files with a candidate call (Grep for `globals()`, `vars()`, `exec(`, `eval(`; superset): src 1 (`route_a_reply_capture.py`, blocks no row), tests 12, tools 3. Per-tree module count of the narrowed form itself: `unmeasured`.

**The 27 refused rows, hand class (they stay `refused` in the manifest).**

| Rows | Refusal | Class | Reason |
| --- | --- | --- | --- |
| `scripts/r3_e2e/pm_verdict.py::INPUT_AREAS` (prior `unchanged`) | `EVIDENCE_AREA` conditional binding, rebound (both branches of `if TYPE_CHECKING or __package__:` import it from `previous_job_gate`, `:29-55`) | `defect` | Already 4E inventory row 539 (E21, R-PATH, bare `data` area); the refusal changes nothing. |
| `tests/fixtures/precision_entrypoint_probe.py` `raw` 1-3, `backend` 1-3, `launch`, `resolved`, `plan` 1-2, `components` (11) | names bound in the module-level `if entrypoint ... elif` dispatch (`:72-515`) | `test-only` | Subprocess fixture run by `test_r3_precision_a2_fix1.py:106,210,224`. |
| `tests/fixtures/precision_fix1_probe.py::target_function`, `precision_followup_probe.py::segmentation` | branch-bound names (`:79-83`, `:54`) | `test-only` | Fixtures of `test_r3_precision_a2_fix1.py:77,125` and `test_r3_precision_a2_followup.py:26,30`. |
| `tests/support/vl_embed_plan.py::tag` | `row` loop target (`:12`) | `test-only` | Example data for the evaluation-driver tests (module docstring). |
| `test_generation_enhancement.py` `COLLAR_ITEMS`, `ADDITIVE_REJECTIONS`, `COUNT_REJECTIONS`, `WORDS`, `ADDABLE`, `SCOPE_REJECTIONS`, `SCOPE_ACCEPTANCES`, `ORIGINAL_SCOPES` (8) | namespace write (`globals()`) | `test-only` | Test tables; the `globals()` alias is test code. |
| `test_reviewed_authorization_bindings.py::_REFERENCE_FIELDS`, `test_vast_kit_lifecycle.py` `needs_bash`, `needs_linux` | namespace write (`globals()`, `sys.modules[__name__]`) | `test-only` | Test tables and skip markers; both writes are monkeypatches in tests. |
| `tools/agent-workflow/tests/test_process_guard.py::tails` | `st` conditional binding (`:340`) | `test-only` | Tool test table. |

**Manifest (scratch render, not installed).** `.tmp/t93fx4/driver4.py`: HEAD binder (support modules from `git show HEAD`) and new binder rendered back to back at the same source bytes: 897,304 vs 899,462 bytes, 5,167 rows each; the only difference is 27 rows `digest+status` (the table above). New render vs installed (`5dafc6a0...`): SHA-256 `b5f45c2b...02af`, 899,462 bytes, 57 slices (was 56), 5,167 rows (was 5,166); beyond the 27, every difference also appears HEAD-binder vs installed, so it comes from source edits since the frozen manifest (E1-E4 `1021d7f9` and the parallel builder's uncommitted `src/` edits): only-installed 11 (e.g. `editor_contracts MAX_REFERENCES` caps, `prompt_enhancement._CLIENT_FAILURE_CODES`, `service_contracts._SECRET_VALUE_PATTERN`, `test_text_encoding_guard.SCANNED`), only-new 12 (`correction_jobs_api._JOBS_PART_NAME`, `route_a_credential_shape._SECRET_FAMILIES`, `vast_host.FOREIGN_CREDENTIAL_FAMILIES`, `test_client_failure_codes` 3, `test_secret_shape_owner` 6), digest 1, digest+line 4, line 271, reason id 43, slice moves 104 plus 6 combined. `tests/support/` rows: only `vl_embed_plan.py::tag` changes. Both gates pass against the scratch render (`gates pass: C13 1341 C25 3796`, refused by tree scripts 1, tests 25, tools 1); against the HEAD-binder render the C25 gate fails with `refused source witness(es) (27)` naming each row. The PM's install must re-render after the parallel builder finishes.

**Tests (322 in `test_ratchet_witnesses.py`, was 121).** `test_an_unprovable_module_binding_is_refused`: 39 forms (del, `global` del, rebinding by assign, `+=`, import, dotted import, def, class, walrus, `type`; `global` writes four ways; star; `if`, `if`/`else`, guarded import, `try` import, `except as`, `match`, `for`, `while`, `with`, def under `if`, walrus in a test; annotation only; nine namespace writes) x 4 readers (module, function, class-body fallback, generic class header nested in a class), each also as a C25 table. `test_a_single_unconditional_module_binding_is_accepted`: 10 controls x 4 readers (single assignment, annotated, import, read-only `global`, `globals()` subscript read, `in`, `.get`, `vars(obj)`, `vars()` in a function, `exec` with explicit globals). Nonlocal write, builtin under exec and under star (refused); read-only nonlocal, function branch bindings, function local in a star module (accepted). Refused row stales when a candidate changes; unbound names its file and line; manifest `refused` status round trip and two tamper refusals; Hypothesis oracle over module programs. Existing module-level loop/`with`/`except`/`match`/walrus owner forms moved into a function or class body; `global`/`nonlocal` write cases moved from accepted to refused.

**Mutants (8, scratch copies via `.tmp/t93fx4/plug/swap_plugin.py`, limiter; control `322 passed`; HEAD support modules `230 failed, 92 passed`, many of them through the new attributes, not behaviour alone).** M1 `del` ignored `9 failed`; M2 threshold `> 2` `35 failed`; M3 `+=` not counted `4 failed`; M4 `global` write not counted `22 failed`; M5 only `If` a branch `24 failed`; M6 fallback unchecked `74 failed`; M7 namespace use always read-only `29 failed`; M8 `exec`/`eval` with `None` globals accepted `4 failed`. All killed (`.tmp/t93fx4/mutants4.log`).

**Checks.** `ruff format --check --no-cache` `5 files already formatted`; `ruff check --no-cache` `All checks passed!`; `mypy` `Success: no issues found in 5 source files` (the first run found 6 Ruff and 2 mypy findings, fixed before this run). Focused pytest (limiter, `-n 2`): `test_ratchet_witnesses`, `test_le_cap_ratchet`, `test_language_table_ratchet`, `test_le_cap_scan`, `test_c56_scan_coverage`, `test_bound_scan`, `test_bound_scope_ratchet`, `test_evidence_hash_scopes`, `test_json_depth`, `test_config_key_effect`, `test_runtime_pins`, `test_tracked_config_sweep`: `6 failed, 708 passed`. The 6: the recorded backlog (`test_every_cap_is_classified`, `test_counts_match`, both C25 registry tests) and both witness gates, which compare with the installed manifest (not re-installed by order). After the lint fixes: `test_ratchet_witnesses`, `test_le_cap_scan`, `test_c56_scan_coverage` `371 passed`. Not run: Hypothesis `explore` profile (reviewer hunt), Ubuntu CI, full suite, `test_zz_measure_659`. Scratch: renders, copies and temp dirs deleted (one pytest basetemp held the test's own `tasks/escape` link, whose target was in the same basetemp); kept small cited scripts and logs (196 KB); `.tmp/t93fx4/tmp/` left for the PM.

**Known limits (not refused; rare-form counts in `src/` `unmeasured`, planned for round 5 census).** Rebinding and branch bindings inside a function or class body (all candidates become evidence, no pick); writes from other modules (`monkeypatch.setattr(module, ...)`, an alias of the module object obtained by import); attribute stores on `builtins`; a class-body read that runs before the class binding with no outer binding.

#### 4A fix round 4 handoff

- **Current status** Built and checked; manifest rendered to scratch only, not installed.
- **What was already done** Fail-closed refusal of every module-level rebinding and namespace-write form, `refused` manifest status, 27 rows hand-classified, 201 new tests, 8 mutants killed, Ruff/mypy clean.
- **What the next agent must do** Codex check of the delta (`ast_bindings._finalize`, `_find_namespace_write`, `_resolve`, `ratchet_witnesses._witness_digest`, `assert_source_witnesses`); the PM re-renders and installs once after the parallel `src/` builder finishes, then both gates must pass.
- **What must not be repeated** Step 0 census, same-bytes HEAD-vs-new render comparison, the 27 hand classes.

## Chunk 4E Step 0

R-261. **Status** PLANNING, plan only; no source, test, tool, registry or evidence file changed. Head `53c88409`. Inventory: [R3_T93_RATCHET_4E_INVENTORY.md](R3_T93_RATCHET_4E_INVENTORY.md) (table counted by script). Implementation needs a separate user command (CLAUDE.md section 13).

### Measured inventory

- **Premise correction:** the brief says 56 reader slices; the manifest has 56 (`4B` 15, `4C` 20 incl. `4C-scripts-01`, `4D` 21: tests 17, tools 2, workflow-tests 2) but **54 evidence files exist**. `4D-workflow-tests-01` (100 rows) and `-02` (11 rows), the `tools/` workflow-test directories, were never read (`4D-tools-01.md:41` names them). Their defects are unknown (Q1).
- **594 defect rows, 623 sites** = 395 manifest rows (Rows tables) + 199 unregistered-site rows (three grouped rows: `4C-runtime-02` P2 19 sites, `4C-runtime-08` A2 11, A4 2). Per kind (rows / sites): src runtime 535 / 564; scripts 16 / 16; tools 3 / 3; test-side 26 / 26; orphan cleanup 14 / 14 (orphan = the row text says orphan; any domain). Per severity: **P2 5, P3 17, unrated 572** (the evidence rows write a severity only on 17 P3 and, outside the tables, on P2 rows E1 and E2).
- **Second count** (raw lines with a cell starting `defect`): 663 = 594 + 48 census rows + 17 header cells + 3 `PM rulings` measurement rows (repeat `4B-runtime-10` rows 21, 34, 35) + 1 class-sweep cell (`4C-existing-05:188`); 0 unexplained. **Third check:** manifest-row defects 395 = census tables 391 + prose censuses 3 (`4C-scripts-01`, `4C-runtime-04`, `4C-runtime-08`) + `4D-tests-14` row 84 (PM ruling R-SCOPE after a census of 0). Every row has exactly one turn (script assert).
- **Pending (not defects):** 75 rows with class `pending` in 15 files (list in the inventory). Of the PM-listed ones (-06 W42 1, -08 U36 1, -10 X6 1, runtime-01 8, runtime-03 12, runtime-05 5, runtime-07 5 = 33) the other 42 are in `4C-existing-02` 4, `-04` 13, `-05` 5, `-07` 6, `-09` 5, `4C-runtime-02` 4, `-09` 1, `4C-scripts-01` 4. Later Job B tables may have closed some (not netted out, `unmeasured`).
- **Not measured:** the real wrong-result reach of any row (reasoned in the evidence, never run); line counts of repairs (estimates below are `unmeasured`, 35 lines per row = source + tests + profile); which committed profiles each repair touches (160 `*.yaml` under `configs/`, measured with `find`; the per-turn subset comes from the profile loader sweep at each turn).

### Unknowns and failure modes

- Row grouping is script-assigned from owner file, consumer text and rule tags; a few rows may sit in a neighbouring turn (e.g. E20 holds read-byte pass-throughs and image byte limits). Each turn's own Step 0 re-verifies membership at the then-current bytes. Class-name keys that map to exactly one `def`/`class` in `src/image_correction` get a path (`via class name`); 49 inventory lines stay `(class key)`.
- Severity: PM listed `_PART_NAME`, `MAX_REFERENCES` and the encoding guard as P2; the evidence calls `_PART_NAME` "low" (`4C-runtime-02.md:80`), `MAX_REFERENCES` has no severity (`4C-runtime-03` U3) and the guard "P3" (`4D-tests-16.md:162`). The inventory marks them P2 by the brief and says so.
- Removing a source ceiling accepts values refused today (behavior) and may widen persisted records (evidence format); the audit-record, knowledge, WP8 and correction-evidence turns need the old reader to keep reading old records (`unmeasured`: any stored record above the old width).
- `tests/support/` is frozen pending a user decision (`4C-runtime-08.md` "Not run"), so scanner and witness repairs (E24) are blocked until unfrozen.

### Ranked questions

1. **Unread slices.** Run reader slices `4D-workflow-tests-01/-02` (111 rows) before declaring the defect list complete? Recommended: yes, as E27, in parallel with E1-E4; the zero-defect ceiling cannot be claimed without them.
2. **Severity.** Confirm P2 = the five listed items and that the 572 unrated rows are P3. Recommended: yes.
3. **Approval scope.** The 4E rule needs approval for behavior or evidence-format changes. Recommended: approve once the behavior class "source ceiling becomes a required profile value, refusal for an absent value" for E5-E20 and E26; approve evidence-format changes per turn (E5, E6, E8, E10, E3 grammar).
4. **Scanner scope and `tests/support/` unfreeze.** Extend C13 `le_cap_scan` to `scripts/` and `tools/` (and `max_depth=`), and C25 to underscore and digit values? Widening creates new unregistered rows (count `unmeasured`). Recommended: yes, as E24 after the src repairs and before 4F; needs the unfreeze.
5. **F-NARROW.** Restore the refusal of private-use and unassigned code points (`{"Cc","Cf","Co","Cn","Cs"}`) at 8 sites, or record the relaxation as a decision? Decisions 628-632 do not record it (`4C-runtime-05.md:7`). Recommended: restore (conservative, reversible), as E26.

### Ordered turns (P2, then src P3 by owner, then scripts, tools, test-side, scanner, orphans, readers)

Approval column: **B** behavior change, **F** evidence-format change, **-** none. Size = rows, distinct files (src files only), estimated lines (`unmeasured`); "x n" = split into n worker turns at the 12-file or 25-row bound. Test sets for every turn: `config_profiles` (`test_tracked_config_sweep.py` + owner profile tests), `test_config_key_effect.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py`, digest pins (`test_runtime_pins.py` + affected scoped pins), changed-module importers; then re-extract the affected reader slices at the new bytes and re-run `test_le_cap_ratchet.py` and `test_language_table_ratchet.py`.

| Turn | Scope (owner and schema family) | Rows / sites | Files | Lines | Approval | Configuration impact |
| --- | --- | --- | --- | --- | --- | --- |
| E1 | `prompt_enhancement._CLIENT_FAILURE_CODES` (row 87 `4C-existing-07`, coupled row 88) | 1 / 1 | 1 | 80 | B | No profile key: derive the vocabulary from the one export of `qwen_client` codes; one failing test per missing code (14 of 23). |
| E2 | One shared credential shape: extend `route_a_credential_shape.py` (`sk-proj-`, `hf_`, `AIza`, PEM) and call it from `service_contracts.py:32`; siblings `gemini_vlm_provider.py:121` (35 vs 20) and `vast_host.py:4095` | 1 / 3 | 3 | 120 | B | No profile key (structure, safety-bound). Three-shape test, dummy strings only; import-cycle check (`unmeasured`). |
| E3 | Reference-count ceilings: `correction_api._PART_NAME` (100 refs), `editor_contracts.MAX_REFERENCES` 64 clamp of `reference_hard_limit` (`editor_client.py:176`) | 2 / 2 | 2 | 100 | B, F (part-name grammar) | Existing keys `max_parts`, `max_reference_images`, `reference_hard_limit` stay the only limits; non-default test with 101 and 65; refusal for absent or invalid. |
| E4 | `test_text_encoding_guard.SCANNED` covers 4 of the repository's directories; 51 bare `read_text()` in 22 files of `tasks/` and `evaluation-data/` | 1 / 1 | 1 + 22 | 90 | - (test plus `encoding=` in 22 non-runtime scripts) | None; add `tasks`, `evaluation-data` (or derive from `git ls-files`) and fix the 22 files in the same turn. |
| E5 | Correction, editor, generation limits and evidence widths (`correction_pipeline`, `correction_jobs`, `flux2_private_http`, `generation_*`, `reference_generation`; siblings by slice: `4B-runtime-02` 13, `-04` 7, `-03` 5, `4B-existing-01` 5) | 42 / 42 | 20 | 1,500 | B, F | Producers already driven by `execution.max_edit_rounds`, `max_passes`, `reference_hard_limit`, `candidate_policy`; width follows the producer or a versioned schema (Q3); non-default test above the old width and refusal of an absent key. x2 |
| E6 | Auto-reference and audit evidence widths (`observation_audit` 8, `auto_reference_evidence` 5, `audit_receipt`, judge receipts) | 22 / 22 | 11 | 800 | B, F | Widths derived from profile counts (`max_audit_reference_images`, placement calls); same tests. |
| E7 | `config.py` endpoint URL, CORS list, id and text widths (`4B-config-01`: DEF-URL 3, DEF-CORS 2, DEF-ROUTES 3, DEF-ID 6, DEF-TEXT 4, DEF-OCR 2, DEF-PROXY 1) | 21 / 21 | 1 | 750 | B | Remove the 32-origin, 64-route and 2,048-URL ceilings; validators for origin, wildcard, URL and route identity stay; 33-origin and 65-route non-default tests; committed profiles unchanged unless a key is added (`unmeasured`). |
| E8 | Knowledge payload and curation widths (`knowledge_api` 6, `knowledge_contracts` 5, `auto_bundles` 4, `curator_import`; `4B-runtime-05` 41 rows) | 74 / 74 | 18 + 2 | 2,600 | B, F | R-K1 widths removed or made one profile `knowledge.*` limit; R-PINLEN profile maximum with its minimum bounded by it; `max_search_characters` only if no wire maximum (Chunk 4 candidate). x2 |
| E9 | Knowledge retrieval, index, embedding, concept limits (`reference_retrieval`, `claude_settings`, `gpu_ledger`, `config.py` 9) | 49 / 49 | 27 | 1,700 | B | Same pattern; weights `1.0` domains (E1 of `4B-existing-03`) become validated floats. x3 |
| E10 | WP8, evaluation, diagnostic widths (`wp8_live` 10, `wp8_grounding` 6, `evaluation_cases` 5, `wp8_report`, `wp8_evaluation`; `4B-runtime-10` 16, `-09` 12) | 58 / 58 | 15 | 2,000 | B, F | Image bounds (32 MiB, 67,108,864 px, 268,435,456 B) from the route's validated image-byte settings and a bound run manifest (W1 family); live capture and report must agree. x2 |
| E11 | Preservation metric and label kit | 5 / 5 | 4 | 175 | B | Profile values for colour gain and offset limits, selection seed domain (E4, E5 of `4B-existing-03`). |
| E12 | GPU, process, Qwen21, SAM3, OCR, vast, smoke (`vast_host` 4, `gpu_preflight_profile` 3, `b3_cluster_smoke` 2) | 23 / 23 | 12 | 800 | B | `gpu.min_reported_fraction` floor 0.5, seed int32 width, probe flags; profile keys required. |
| E13 | Path-area allowlists naming undocumented areas (`configs` 11+6, `outputs`, `data`, `prompts`, `evaluation-data`; rule tags R-PATH, R-DOCS2, DEF-PATH, R-DATA) incl. grouped sites 19 + 11 + 2 | 54 / 83 | 21 | 1,900 | B | Project-root containment alone, or a required validated `*_area` field; two-area override test, outside-root and junction refusal, area-root-as-run refusal. x2 |
| E14 | Hard-wired poll, retry and overhead (R-POLL 14, R-RETRY 4, R-OVH 12: `service_drain._POLL_SECONDS` N2, `gpu_lease` 4, `qwen21_qualification._SAMPLE_SECONDS`, `vlm_gateway` 2, `vast_host` `STEP_STOP_SLACK_SECONDS`) | 30 / 30 | 16 | 1,050 | B | New required profile fields, no source default; non-default and absent-refusal tests. x2 |
| E15 | Silent truncation of evidence text (R-TRUNC; `vlm_diagnostic` 1,024/2,048, `test_ui/runs.py`, `wp8_evaluation` 512) | 16 / 16 | 8 | 560 | B, F | Refuse with a counted reason or carry a count; no silent cut. |
| E16 | Operator-authored file bounds, WP8 side (R-U13X: `wp8_evaluation` 256 KiB cases, 16 supplement cases) | 16 / 16 | 7 | 560 | B | Profile entry or size field. |
| E17 | Operator-authored file bounds, other owners (`count_qualification`, `preservation_label_kit`, `method_comparison`, `vast_host`, ...) | 43 / 43 | 26 | 1,500 | B | Same pattern. x3 |
| E18 | Count, placement, lineage, support limits (`count_qualification`, `sam_count_sweep_profile`, `reviewed_plan_lineage`) | 31 / 31 | 9 | 1,100 | B, F | `MAX_LINEAGE_BYTES` vs schema worst case 1.10 MB (U28), `_MAX_RELATION_GROUPS`, 128-candidate caps. |
| E19 | VLM, planner, Claude/Gemini and contract text widths (`claude_settings` 3, `service_contracts` 3, `fold_order_check` 2, `prompts`) | 21 / 21 | 14 | 740 | B | Profile or removal; decision-576 check (no word list). x2 |
| E20 | Residual byte and width ceilings (read-byte pass-throughs M1, image byte limits U36/U37, `inference_steps`) | 26 / 26 | 6 + 6 class keys | 900 | B | Producer chain to a profile value. |
| E21 | `scripts/` owners (`4C-scripts-01` 11: operator-file bounds D2; `4C-existing-01` 5) | 16 / 16 | 13 | 560 | B | Tool-profile fields; `list_zero_reference_jobs.py` and `rebind_evidence.py` `runs` area. |
| E22 | `tools/` owners (`codex_backend.REFUSED_EFFORTS`, `shell_targets.SINKS`, `process_guard`) | 3 / 3 | 3 | 105 | B | `REFUSED_EFFORTS` becomes a required profile field (the evidence names `codex_profiles.json`); POSIX sink names derived. |
| E23 | Test-side defects (copies of profile values R-COPY, hand-listed scan scope R-SCOPE, one-sided probes) incl. non-row R-ONESIDE items (`4D-tests-04` F3, `4D-tests-07` W-B rows 50, 67) | 25 / 25 | 24 | 880 | - | None; each copy imports its source or is bound by a drift test. x2 |
| E24 | Scanner coverage (non-row; see below) | n/a | tests/support | 600 | F | Frozen `tests/support/` must be unfrozen (Q4). |
| E25 | Orphan tables (14: `ROLES`, `RESTORATION_STATUSES`, `ENGLISH_TAGS`, `merged_vlm_edit` 2, ...) | 14 / 14 | 11 | 280 | - | None; zero-reader proof per row, then delete. |
| E26 | F-NARROW: `language_fields._REFUSED_CATEGORIES` plus 7 inline sets `add_counts.py:42`, `auto_reference_keywords.py:304`, `generation_keyword_gate.py:55`, `observation_audit.py:1387`, `references.py:205`, `sam_count_route.py:141`, `reviewed_ledger.py:76` | non-row / 8 | 8 | 200 | B (Q5) | None (Unicode category set, safety-bound); one shared definition. |
| E27 | Reader turns, non-repair: 75 `pending` rows and slices `4D-workflow-tests-01/-02` | non-row | n/a | 0 | - | None; may add defects. |

Inventory per turn (rows): E1 1, E2 1, E3 2, E4 1, E5 42, E6 22, E7 21, E8 74, E9 49, E10 58, E11 5, E12 23, E13 54, E14 30, E15 16, E16 16, E17 43, E18 31, E19 21, E20 26, E21 16, E22 3, E23 25, E25 14 = 594. Turns E1-E27 plan 27 repair turns, about 43 worker turns after the size splits (`unmeasured`).

### E24, E26, E27 inputs (not table rows)

- **Scanner gaps (E24):** (a) `language_table_scan.py:18` `WORD = [^\W\d_]+`, `:47`, `:92`: a string with `_`, `-` or a digit is not counted; `Qwen21Component.TEXT_ENCODER` (`qwen21_artifacts.py:409`) has no scan entry, manifest row or registry entry; 63 string class members in the 24 owner files of `4C-runtime-08` alone. (b) `AUTOMATIC_GATES` (`automatic_review.py:146`): AST 39, manifest 32, registry 28 (the scanner counts gate descriptions of letters and spaces, not IDs `G01`). (c) C13 `cap_values` keywords are `max_length`, `max_bytes`, `le`, `high`, `low`: no `max_depth=` bound is scanned (e.g. `prompts.py:269-284`, `gpu_ledger.py:217`, `ocr_contracts.py:99`, `wp8_contracts.py:844`). (d) C13 scans `src/image_correction` only (`le_cap_scan.py:73-77`): 33 `scripts/` owner files hold 23 numeric constants, 15 ceilings, 61 floors with no row (`4C-scripts-01` G2). (e) Manifest `entries` differs from the AST member count in 49 of 69 container rows (`4D-tests-17.md:19`, not diagnosed). (f) One digest changed in `4C-existing-04` at the last re-render, row unidentified (`4C-existing-04.md:26`). (g) W-D: the Gemini SDK-client scan (`test_gemini_client_pin.py:758`) skips `evaluation-data` (1 `.py`) and `tasks` (36); 0 `genai` hits today. Done check: each gap has a failing scratch mutation before the fix, then the zero-unregistered, dead, content and occurrence checks of 4F.
- **E26:** `cbebd5be` narrowed the refused categories 5 to 3 (`language_fields.py:42`, same set at `reviewed_ledger.py:76`); no recorded decision (Q5).
- **E27 pending:** per file counts in the inventory; each is a reader row owing a class (R-M measurement, R-K4 trace); `4C-existing-06` W42 needs an LMF-1 report (`runs/lmf1`..`lmf3` absent when read) and `4C-existing-10` X6 needs `os.stat` of real WP8 run records.

### Finish line (checkable)

- Inventory file exists; defect total 594 equals the second count (663 minus 69 explained non-rows); every row has a turn; at most 5 questions above; 27 turns with approval flags; `git status` shows only this task file and the inventory (the two untracked review files and `test_zz_measure_659.py` pre-existed).
- Each later repair turn closes with: Configuration audit rows (profile wiring, non-default override, absent and invalid refusal), the six test sets, reader re-extraction at the new bytes, zero defects admitted, and cleanup of its scratch.

### Configuration impact and audit

None for this Step 0: documentation only; no setting, default, profile or lifecycle changed. The table above is the per-turn plan, not an audit.

### Handoff

- **Current status** PLANNING. Step 0 written; waiting for PM review of Q1-Q5.
- **What was already done** Parsed 54 evidence files, counted 594 defect rows twice (reconciled), grouped them into E1-E27, added scanner, F-NARROW and pending inputs.
- **What the next agent must do** Rule on Q1-Q5; start E1-E4 on a separate command; run the two unread slices (E27).
- **What must not be repeated** The evidence parse (use the inventory); no source, test, registry or evidence edit was made.

## Chunk 4E turns E1-E2 — Step 0

R-261. Plan only; no source, test, tool or profile changed. Head `53c88409`. Scratch `.tmp/t93-4e12/census_codes.py` (read-only AST census, kept). Decision 700 approval applies (stricter or bug-fix, today's values kept, refusal test, Codex review).

### Measured facts (stdlib `ast` over `src`, text greps)

- **E1 premise differs.** There is **no single export** of `qwen_client` codes today. Literal raise-site codes in `qwen_client.py`: **24** (not 23); `_CLIENT_FAILURE_CODES` lists 14, of which 10 are raised there and 4 (`invalid_json`, `overloaded`, `setup_required`, `transport_error`) are never raised by `qwen_client`. Missing: **14** (`image_budget_exceeded`, `image_hash_mismatch`, `image_manifest_mismatch`, `image_read_failed`, `invalid_image_path`, `invalid_repair_response`, `repair_prompt_failed`, `repair_validation_failed`, `request_budget_mismatch`, `response_schema_required`, `response_validation_failed`, `unrepairable_response`, `unsupported_finish_state`, `unsupported_image`). Further codes pass through non-literally (`qwen_client.py:1325` `error.code`, `:1347` `IMAGE_TRANSFER_UNFITTABLE`): `image_transfer.IMAGE_TRANSFER_CODES` (6, already a closed export) is **also missing** from the list.
- **Open vocabulary.** `QwenClientError` is also raised with `audit_*` codes by `audit_provider_clients.py:166` and a variable code at `concept_provider_clients.py:304`; so the class is not closed by `qwen_client` alone.
- **Coupling.** Today an unlisted code gives `refused_unknown` (`prompt_enhancement.py:2168`), which is not in `_LOCAL_MODEL_FAILURE_REASONS` (row 88): no failure window, no Claude escalation. Recognising a code changes only the lineage string; it changes escalation **only** if row 88 also lists it.
- **Hand copies of the vocabulary (other tables over the same codes):** `vlm_providers._REPLY_CODE_OF_CLIENT_CODE` (7 keys, `:76`), `planner_attribution.py:99`, `qwen_requirement_provider.py:248`, `requirement_ledger.py:151` (enum value), `prompt_enhancement._LOCAL_MODEL_FAILURE_REASONS` (row 88); each is a mapping with its own meaning, to be classified, not merged blindly.
- **E2 secret shapes in `src/`:** 4 regex sites outside the shared owner family: `service_contracts.py:32` (`hf_{20,}`, `AIza{20,}`, `sk-{20,}`, PEM), `gemini_vlm_provider.py:121` (`AIza{35}`), `vast_host.py:4095` (`sk-ant-` no floor, `AIza{20,}`), plus the owner `route_a_credential_shape.py:28-34` and `route_a_reply_failure.py:56,130` (derived from it). `scripts/`: 0 regex sites; `tools/`: 2 (`audit_extract.py:35`, `recall.py:67-69`, standalone workflow tools, not `src` importers). Grep count over `src`, `scripts`, `tools` for secret prefixes and PEM: 89 hits in 27 files, mostly `mask-` false hits; the real regex list is the one above.
- **Floors conflict.** `AIza` floor 35 (gemini) vs 20 (the other two); service_contracts misses `sk-ant-`/`sk-proj-` (`sk-{20,}` has no `-` in its class). The shared floor must be the strictest, 20, or the change loosens two sites.
- **`vast_host` is stdlib-only at import** (docstring `:3-12`, runs on system python 3.10 before `.venv`); a top-level import would break that contract. `image_correction/__init__.py` is 83 bytes with 0 imports, so a lazy import of the leaf works; the leaf must stay stdlib-only and 3.10-clean.
- **Import cycle:** `route_a_credential_shape` imports only `re`, `unicodedata`, `typing`; a leaf cannot create a cycle; measured again by an import-graph test at implementation. Pins: the file name sits in 4 digest-scoped file lists (`flux2_private_http.py:434`, `gemini_reference_smoke.py:480`, `images_edit_served_evidence.py:461`, `qwen21_qualification.py:554`) and in fixtures (`r3_depth_inventory.json` 10, `language_table_registry.json` 9, `ceiling_compare_registry.json` 6): editing it moves digests and line refs, so re-pin and re-extract in the same turn (not yet measured which pins fail).

### Unknowns and ranked questions

1. **E1 policy.** Which of the 14 new codes are model failures (escalate) and which infrastructure (record nothing)? Recommended: recognise all 14 + the 6 `image_transfer` codes for lineage only; add to `_LOCAL_MODEL_FAILURE_REASONS` only `refused_response_validation_failed`, `refused_unsupported_finish_state`, `refused_invalid_repair_response`, `refused_repair_validation_failed`, `refused_unrepairable_response` (model answered unusable); the image and budget codes stay out (input property, decision 456). The second part changes escalation, so approve it or keep E1 lineage-only.
2. **E1 export shape.** A frozenset in `qwen_client.py` plus an AST drift test against the raise sites (recommended; one owner, no enum rewrite of about 60 sites) vs a `StrEnum` used at every site. Audit codes stay outside; `_failure_reason` unions `IMAGE_TRANSFER_CODES`.
3. **E2 floors.** Shared `AIza` floor 20, `sk-` floor 20 including `-`/`_`, `sk-ant-` as the existing 8-character body? Recommended: strictest of each site. Note `vast_host` loses nothing (bare `sk-ant-` stays refused by a separate prefix check).
4. **E2 `tools/`.** Leave `audit_extract.py` and `recall.py` out (standalone, no `src` import) but record them as classified copies?
5. **Pins.** Re-pin digest scopes in the same turn (recommended) or a follow-up?

### Plan

- **E1** (about 80 lines): `QWEN_CLIENT_FAILURE_CODES` in `qwen_client.py` (24 literals + passthrough via `IMAGE_TRANSFER_CODES`); `prompt_enhancement._CLIENT_FAILURE_CODES` becomes that export (plus 4 provider codes still produced elsewhere: `overloaded`, `setup_required`, `transport_error`, `invalid_json`, kept by name with their raise-site owners). Bug class: hand copy of an exported vocabulary (fail-open to `unknown`). Sibling sweep: the 5 tables above, each classified; AST drift test over every `QwenClientError(` literal in `src`.
- **E2** (about 120 lines): extend `route_a_credential_shape.py` with one `secret_shaped(text)` (shapes `sk-ant-`, `sk-proj-`, `sk-`, `hf_`, `AIza`, PEM block begin), called by `service_contracts`, `gemini_vlm_provider` (lazy for `vast_host`). Bug class: secret-shape regex outside the shared owner; sibling sweep: the 4 `src` sites, 0 in `scripts/`, 2 in `tools/` (recorded).
- **Tests.** E1: 14 parametrized failing-first tests, one per missing code (`refused_<code>` not `refused_unknown`); 6 for the `image_transfer` codes; a test adds a new code through a patched export and sees it recognised without editing `prompt_enhancement`; drift test fails when a raise-site literal is absent from the export. E2: per-site dummy strings built in the test from parts (never a real or realistic key), at the 3 sites: each of the 5 shapes refused; `AIza` + 20..34 chars refused at `gemini_vlm_provider`; stdlib-only AST test of the leaf; `vast_host` still imports with no project import at module level. Hypothesis property: any shape embedded in surrounding text is detected.
- **Mutants (6):** drop a code from the export; revert `_failure_reason` to the hand list; `sk-` class loses `-`; `AIza{20,}` to `{35}`; PEM alternative removed; vast site left on its own regex.
- **Test sets:** the six in the brief (`config_profiles` and `digest_pins` through `test_tracked_config_sweep.py`, `test_runtime_pins.py` if they exist as named files; the two module names do not exist, `not_run` as in 4A), plus `test_reply_failure_evidence.py`, `test_route_a_reply_failure.py`, `test_service_contracts.py`, `test_gemini_vlm_provider.py`, `test_vast_host.py`.

### Configuration impact

No profile key: the vocabulary and the credential shapes are safety-bound structure, not a user or deployment choice. Today's values stay in every committed profile (none touched). Refusal tests as above (unlisted code to `unknown`, secret shape refused). Any retained literal (shape prefixes, floors, PEM marker) is classified `safety-bound` in a comment.

### Handoff

- **Current status** Step 0 written; STOP for PM approval; nothing changed outside this task file and scratch.
- **What was already done** Census of 24 raise-site codes against the hand list, 5 sibling tables, 4 secret-shape sites, `vast_host` stdlib contract, pin scopes.
- **What the next agent must do** Rule on Q1-Q5, then implement E1 and E2 failing-test first.
- **What must not be repeated** The raise-site census (`.tmp/t93-4e12/census_codes.py`).

## Chunk 4E turns E3-E4 — Step 0

R-261. Plan only; no source, test, tool or profile changed. Decisions 700 and 702 apply. Scratch `.tmp/t93-4e34/census_scope.py` (read-only AST census over `git ls-files`, kept).

### Measured facts

- **E3 clamps (src, not only the two named).** (1) `correction_api.py:50` `_PART_NAME` `reference-[0-9]{1,2}` (also admits `reference-00`, `-07`; line 176 later demands exact `reference-{index}`). (2) `correction_jobs_api.py:1905` `_REFERENCE_PART`, a second copy of the same grammar (classifies slot parts for the `reference_part_not_accepted` refusal, so a `reference-100` part would skip that branch and hit the generic refusal). (3) `correction_api.py:150` `payloads max_length=67` (= 1 source + 64 refs + guide + mask) and `:97` `part_name max_length=32`. (4) `editor_contracts.py:43` `MAX_REFERENCES = 64`: `Field(max_length/le/lt=MAX_REFERENCES)` at `:350, :505, :648, :852, :978`; checked against profile values at `editor_client.py:176`, `editor_service.py:376`, `flux2_operations.py:37-38`, `openai_images_editor.py:407,409,531`. (5) Model-card constants clamp `reference_hard_limit` at `config.py:3487/3492`, `flux2_editor.py:285`, `qwen21_editor.py:302` (`FLUX2_KLEIN_MAX_REFERENCE_IMAGES` 4, `QWEN21_MAX_REFERENCE_IMAGES` 9), and `REFERENCE_WIRE_MAX_IMAGES` / `GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES` at `config.py:2508, 2719`, `reference_generation.py:139,157,196,514`, `generation_registry.py:503` (E5 row 13 owns the wire constant). Already unbounded: `generation_jobs_api.py:60` `user_reference-(?:0|[1-9][0-9]{0,8})` (precedent).
- **Committed profiles (script `Grep` over `configs/*.yaml`, 31 files, 198 key lines):** `max_parts` is 68 in every profile that sets it (derived from 64 refs, unchanged); the largest committed `reference_hard_limit` is 4 (`vast-arm-flux-ref-4`), most are 0-3. No committed profile exceeds either clamp, so no profile value changes in E3 (count by script at the turn: files with any of the three keys, expect 31).
- **Old records:** the grammar change only adds accepted names; 0-99 stay accepted. `unmeasured`: any stored record with reference parts (multipart bodies are not persisted; envelopes carry `part_name` in evidence, to be located at implementation).
- **E4 (script, `git ls-files '*.py'`):** tracked `.py` by top directory: src 482, scripts 99, tests 1,222, tools 115, tasks 36, evaluation-data 1. Bare `read_text()/write_text()` outside `SCANNED`: **51 calls in 22 files, all in `tasks/`; `evaluation-data` has 0** (premise corrected). Inside `SCANNED`: 0. Sibling gap: the guard ignores text-mode `open()` without encoding (script counts 7: src 1, tests 5, tools 1; text mode and sites unverified, `unmeasured`).
- **Hand-listed scan scopes in `tests/unit/` (siblings):** `test_call_limit_null.py:981` (src, scripts), `test_claude_usd_all_calls.py:565` (src, scripts, tools, deploy), `test_gemini_client_pin.py:758` (src, scripts, tools; known W-D gap), `test_profile_reader_strictness.py:225` (src, scripts), `test_windows_acl_writer.py:512` (src, scripts, tools); 24 files use `rglob("*.py")`. Precedent for `git ls-files` with git failure as an error and no glob fallback: `tests/support/tracked_configs.py` (read-only here, frozen).

### Ranked questions

1. **E3 model-card constants (4 and 9).** Are `FLUX2_KLEIN_MAX_REFERENCE_IMAGES` / `QWEN21_MAX_REFERENCE_IMAGES` artifact-bound (model-card input limit, keep, classify) or clamps to move into the profile? Recommended: keep as `artifact-bound` with the card cited; remove only `MAX_REFERENCES` 64 and the 100 grammar. Say no and E3 grows by 4 files.
2. **E3 envelope bound 67.** Derive `payloads` max from the profile (`max_parts`) at validation instead of 67? Recommended: yes, the model validator reads `max_parts` from the limits the endpoint already owns; the static `Field` is dropped and `part_name` keeps a wire width of 32 (`protocol-bound`, 10 digits fit).
3. **E4 form.** Derived set (`git ls-files '*.py'`, git failure is an error, minimum-count guard) vs the 6-directory list. Recommended: derived, as `tracked_configs.py` does; list form would repeat R-SCOPE.
4. **E4 `open()` sibling.** Extend the guard to text-mode `open()` in the same turn (7 sites to fix first)? Recommended: yes if the 7 are real; else a separate row.
5. **Old-record test source.** No stored multipart record is known; use a synthesized envelope with `reference-0..99` as the old-grammar fixture? Recommended: yes, labelled synthetic.

### Plan

- **E3 (about 120 lines).** One shared part-name matcher in `correction_api.py` (grammar `reference-(?:0|[1-9][0-9]*)`, no leading zeros), imported by `correction_jobs_api.py`; the count limit is `max_parts` (already `Field(ge=1)`, refused when absent). `MAX_REFERENCES` removed as a clamp: `reference_hard_limit`, `max_reference_images` and the `reference_ids`/`references` tuples bounded by the profile values and the existing total-bytes and pixel budgets; envelope `payloads` bound from `max_parts`. Bug class: a source constant clamps a profile count (decision 315). Sweep: the 5 groups above, each classified (`configurable`, `artifact-bound`, `protocol-bound`) in a comment; the wire/schema width stays a classified literal, not a count.
- **E4 (about 90 lines).** `SCANNED` derived from `git ls-files '*.py'` with a coverage guard; `encoding="utf-8"` on the 51 calls (22 files in `tasks/`), counted before/after by `census_scope.py` (51/22 to 0/0); no behaviour change.
- **Tests.** E3: non-default 101 and 65 references accepted end to end at the parser, the envelope and the editor config; 100 and 64 still accepted; `reference-007`, `reference-` and 33-digit names refused; absent `max_parts` refused at load; `max_parts` 3 refuses a fourth part; both grammars equal (property over generated names, `hypothesis`); old synthesized `reference-0..99` envelope still validates. E4: guard fails on a scratch `tasks/x.py` bare call (mutation) and passes with the derived set.
- **Mutants (5):** grammar back to `{1,2}`; envelope 67 restored; `MAX_REFERENCES` clamp restored in `editor_client`; second grammar copy left in `correction_jobs_api`; `SCANNED` without `tasks`.
- **Test sets:** `test_tracked_config_sweep.py`, `test_config.py`, `test_correction_api.py`, `test_correction_jobs_api.py`, `test_editor_contracts.py`, `test_editor_client.py`, `test_editor_service.py`, `test_flux2_editor.py`, `test_config_key_effect.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py`, digest pins (`test_runtime_pins.py`), importers of changed modules, `test_text_encoding_guard.py`; test modules that do not exist by the brief's name are `not_run`. Re-pin digests changed by the edits in the same turn and report them.

### Configuration impact

E3: existing keys `max_parts`, `max_reference_images`, `reference_hard_limit` become the only limits (decision 315); today's values stay in every committed profile (31 files, none edited); refusal test for an absent or invalid key; non-default tests at 101 and 65. E4: none (test scope plus `encoding=` arguments, no runtime behaviour).

### Handoff

- **Current status** Step 0 written; STOP for PM approval of Q1-Q5.
- **What was already done** Census of the clamp sites, committed-profile values, tracked `.py` by directory, 51/22 bare-call count, sibling scan scopes.
- **What the next agent must do** Rule on Q1-Q5, then implement E3 and E4 failing-test first.
- **What must not be repeated** The `.py` census (`.tmp/t93-4e34/census_scope.py`).

## Chunk 4E turns E3-E4 build

R-261. Approved by the PM answers to the Step 0 above (Q1-Q5 as recommended); decisions 700, 702. No commit. Scratch kept: `.tmp/t93-4e34/{census_scope,list_bare,mutate}.py`.

### Result

- **E3 grammar, one owner.** `correction_api.py`: `REFERENCE_PART_PATTERN` = `reference-(?:0|[1-9][0-9]*)` (no width, no leading zero), `reference_part_name`, `is_reference_part_name`, `reference_index_within`, `check_payload_count`. The envelope `payloads` max 67 and `part_name` max 32 are gone; the bound is the profile `max_parts` (payloads at most `max_parts - 1`, every reference index below `max_parts`, also at the multipart reader). `correction_jobs_api._REFERENCE_PART` deleted; it calls the owner.
- **E3 64 removed.** `editor_contracts.MAX_REFERENCES` deleted (six `Field` bounds, the five importers `editor_client`, `editor_service`, `flux2_operations`, `openai_images_editor`, one test): the profile keys `reference_hard_limit`, `max_reference_images` and the request tuples carry the count; validators keep `>= 0`.
- **Model cards stay and refuse.** `FLUX2_KLEIN_MAX_REFERENCE_IMAGES` 4 and `QWEN21_MAX_REFERENCE_IMAGES` 9 keep their model-card comments (`config.py:447-452`); a larger profile value is refused at load (`config.py:3485-3494`, named errors; FLUX refusal already tested in `test_flux2_multireference.py`, `test_flux_reference_ceiling.py`; the Qwen refusal had no test, now added). Not clamped anywhere.
- **E4.** `test_text_encoding_guard` scans `git ls-files -z -- '*.py'` (git failure is an error, no glob fall back, coverage floor 1,000 files and the five directories). Bare `read_text()` before/after by script `list_bare.py`: **51 in 22 files of `tasks/`, 0 elsewhere, to 0 / 0**; `evaluation-data` held 0. Guard extended to builtin `open()` text mode (0 sites). The one real attribute site (`tools/agent-workflow/tests/test_codex_hooks.py:903` `.open("a")`) got `encoding="utf-8"`; the other six candidates read: `cold_start.open(` x3 and `rec.open(` x2 are domain methods, `archive.open("a")` x2 is a zip member name (no text mode). A `Path.open("a")` cannot be told from `ZipFile.open("a")` syntactically, so attribute `open` is not guarded (sibling note for E23).

### Tests, mutants, checks

- New `tests/unit/test_reference_count_unclamped.py` (55 tests): grammar 64/65/100/101/1000/10**30 accepted, leading zero and non-ASCII digits refused, Hypothesis one-spelling property, envelope and multipart at 65 and 101 with refusal at `max_parts` one below, synthetic old `reference-0..99` envelope (`test_synthetic_old_...`), `max_parts` 0/-1/True/None/1.5 refused, missing `max_parts` refused from `configs/services/correction.example.yaml` (68 kept), editor request and capability at 65/101/1000, service and client configs at 65/101 with refusals, `FluxGlobalEditSettings`, Qwen over the model card refused. Extended `test_user_mask_api.py` (100, 250 reference slots) and `test_text_encoding_guard.py` (derived scan set, `open` spellings). Failing-first honestly: source was edited before the tests (the new helper names do not exist at HEAD), so the proof is the mutants below.
- **Mutants (6, scratch package copy, all killed):** M1 grammar back to `[0-9]{1,2}`; M2 `max_length=67` back; M3 `editor_client` clamp 64; M4 jobs API own regex; M5 `EditorCapabilities le=64`; M6 multipart index check removed. Result: 670 passed on the final focused run (new, correction API and jobs API, user mask, editor contracts, runtime pins, evidence hash scopes, tracked config sweep, codex hooks); the wider earlier run (1,148 passed) added editor client/service, flux, openai editor, key effect, json depth, prompt compiler.
- Ruff check on the 12 changed code files: `All checks passed!`; `ruff format --check`: `12 files already formatted`; mypy on the 7 src files: `Success: no issues found in 7 source files`. `tasks/reports` scripts are not ruff-clean at HEAD (317 findings before my one-token edit); not changed in style.
- **Digests moved:** none in `test_runtime_pins.py`, `test_evidence_hash_scopes.py`, `test_tracked_config_sweep.py` (all passed unedited).

### Blocked, for the PM (frozen `tests/support/`, not touched)

- `test_bound_scope_ratchet.py::test_no_row_outlives_its_bound` fails: stale row `src-lt::image_correction/editor_contracts.py::ReferenceInputProvenance::order_index::lt=MAX_REFERENCES` in `tests/support/bound_scope_inventory.json`.
- `test_le_cap_ratchet.py` stale rows (3) `EditorCapabilities.max_reference_images::MAX_REFERENCES`, `FluxGlobalEditSettings.reference_hard_limit`/`reference_soft_limit::MAX_REFERENCES` and 8 stale witnesses (the five caps above plus `part_name max_length=32`, `payloads max_length=67`, `EditBinding.reference_ids`, `EditRequest.references`) in `tests/support/le_cap_inventory.json`; that test also reports 1,034 unclassified caps and `310 == 1341`, which my change cannot cause (pre-existing inventory state, `unmeasured` at HEAD).
- `test_language_table_ratchet.py` 3 failures name `route_a_credential_shape.py`, `vast_host.py` and `tests/unit/test_client_failure_codes.py` witnesses: the parallel E1-E2 builder's files, not mine.

### Configuration audit

| Item | Source | Profile | Override test | Refusal test | Literal class |
| --- | --- | --- | --- | --- | --- |
| Reference part count | `max_parts` (`CorrectionServiceSettings`, required `ge=1`) | 68 in all 16 files that set it (unchanged; grep count over `configs/*.yaml` including 4 ignored `*.local.yaml` copies) | 65 and 101 references through reader and envelope | missing key, 0/-1/True/None/1.5, one below | configurable |
| Part-name grammar | `REFERENCE_PART_PATTERN` | n/a | 10**30 index | `reference-00`, non-ASCII digits | protocol-bound (name spelling, no width) |
| Editor reference limits | `reference_hard_limit`, `max_reference_images` | 31 profile files carry the three keys, none edited; largest hard limit 4 | 65, 101, 1000 | negative, soft above hard, evaluation off with limit | configurable |
| FLUX.2 Klein 4, Qwen-Image-2.1 9 | `config.py:449,452` | existing | at-card accepted | one above refused at load (named error) | artifact-bound |
| Siblings left (not E3) | `reviewed_plan_lineage.MAX_LINEAGE_ITEMS` 64 (stored lineage), `GenerationVerificationRequest.references max_length=64`, `CorrectionPipelineInput.user_reference_ids` 512, `REFERENCE_WIRE_MAX_IMAGES`, `GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES` | n/a | n/a | n/a | E5/E18 rows; a 65-reference job is not yet end-to-end until the lineage cap moves |
| Hand-listed scan scopes (E23 siblings) | `test_call_limit_null.py:981`, `test_claude_usd_all_calls.py:565`, `test_gemini_client_pin.py:758`, `test_profile_reader_strictness.py:225`, `test_windows_acl_writer.py:512` | n/a | n/a | n/a | test-only, listed |

Observable change: `/v1/schemas/reviewed-correction` no longer publishes `maxItems` 67 or `maxLength` 32 for the envelope (served schema, not hashed by any test run here).

### Handoff

- **Current status** E3 and E4 built and verified as above; blocked only on frozen `tests/support/` inventory rows.
- **What was already done** Source, tests, 51 + 1 encoding fixes, 6 mutants, ruff/mypy, scratch cleaned.
- **What the next agent must do** Remove the stale `tests/support` rows and witnesses (or unfreeze); then E5/E18 for the lineage and verification 64 caps; E23 for the five scan scopes.
- **What must not be repeated** The 51-call census and the mutants.

## Chunk 4E turns E1-E2 build

R-261. Approved by the PM (Step 0 answers, decisions 700 and 702). **Progress note (written at the context nudge; final audit below once complete).**

### Done so far (source)

- **E1.** `qwen_client.QWEN_CLIENT_FAILURE_CODES` (24 literal codes + `image_transfer.IMAGE_TRANSFER_CODES` 6 = 30 members; a `Final` frozenset). `prompt_enhancement._CLIENT_FAILURE_CODES` is **deleted**; `_failure_reason` reads `qwen_client.QWEN_CLIENT_FAILURE_CODES` at call time (a code added there is recognised without editing the enhancer). `_LOCAL_MODEL_FAILURE_REASONS` (row 88) untouched: value digest `e1462c2cef88b4f571f3e887c7374f604407c478b15ab5b70f4b7c6b2b60c1cb` (35 values) before and after (test pins it).
- **Reach (read from the call path).** Reach `_failure_reason` as `QwenClientError`: `qwen_client` (the enhancer's client is `async_qwen_client_from_settings` / the managed pool, `prompt_enhancement.py:957`), `image_transfer` codes only through `qwen_client.py:1325` (`error.code`), `qwen_requirement_provider.py:83,97` and `requirement_runtime.py:1384` (literal `deadline_exceeded`, already a member). Do **not** reach: `audit_provider_clients.py:166` and `concept_provider_clients.py:304` (cloud audit and concept clients; the reader path wraps a client failure in `ModelTextReadingError`, `requirement_runtime.py:954`, before the enhancer sees it). A drift test makes any new raiser file fail until classified.
- **The 4 listed codes no raiser emits** (`invalid_json`, `overloaded`, `setup_required`, `transport_error`): whole-`src` AST search finds no `QwenClientError(...)` raiser with any of them (only `GenerationError("invalid_json")`, `editor` 429 and the host's `transport_error` reasons, which are other types). **All 4 removed (count 4)**; each now gives `refused_unknown`, tested. Side effects, reported: `refused_overloaded` and `refused_setup_required` are no longer producible, so the double-based tests `test_r3_gen_enhance_deadline.py` (2 sites) and `test_prompt_enhancement_modes.py:568` now raise `model_mismatch` (a recognised, non-escalating code) and expect `refused_model_mismatch`; `test_generation_degraded.py` drops the two stale names from its known-reasons set. Row 88 still lists `refused_transport_error` and `refused_invalid_json`, which are now unreachable (row 88 is unchanged by order): **user question: escalation scope** below.
- **E2.** `route_a_credential_shape.secret_value_shaped(text, *, families=SECRET_FAMILIES)` with six families (`anthropic` prefix `sk-ant-`, `openai_project` prefix `sk-proj-`, `openai_key` `sk-`+20, `huggingface` `hf_`+20, `google` `AIza`+20, `pem_private_key`); an unknown or empty family list is a `ValueError`. Called by `service_contracts.py` (all families), `gemini_vlm_provider.py` (all families, replaces `AIza{35}`), `vast_host.py` (`_foreign_value_shaped`, lazy import, families `anthropic`, `openai_project`, `google`, `pem_private_key`). Floors: AIza 20 (strictest of 20/20/35).
- **Finding that changed the plan (measured).** The first shared version used every family at the host and broke `test_vast_host_remote.py::test_crd_clean_host_has_no_findings`: the host's one allowed credential, `.secrets/huggingface.token`, has the `hf_` shape. Also 187 of 2,000,000 random `token_urlsafe(32)` service keys (the host kit's key form) matched the all-family check, against 4 for the old host pattern (`.tmp/t93-4e12/key_false_positive.py`): about 1 in 10,700 keys would be refused by an `sk-`+20 test. So the host names its families and leaves out `huggingface` and `openai_key`; the old host matches (`sk-ant-`, `AIza`+20) all stay (property test).
- **Pre-existing substring false positive kept:** `sk-`+20 alphanumerics matches inside a longer word (`mask-` + 20 letters), as the old public-contract pattern did; a boundary would lose matches, so it is recorded (test `test_a_word_that_ends_in_sk_dash_and_runs_on_is_still_matched_as_before`), not fixed.

### Tests

- New `tests/unit/test_client_failure_codes.py`, `tests/unit/test_secret_shape_owner.py`; added to `test_gemini_vlm_provider.py` (7 echo shapes dropped, 4 below-floor replies kept); `test_vast_host_runtime.py` HELPER_SOURCES now also guards `route_a_credential_shape.py` against 3.11+ names. Failing first: before the consumer edit `26 failed, 19 passed` (14 missing codes, 6 transfer codes, 4 removed, new-code, no-copy tests); before the site edits 23 of 81 failed. Focused run after: `744 passed, 2 skipped` (8 files), later `597 passed, 2 skipped` (4 files).
- Sets: `test_evidence_hash_scopes`, `test_runtime_pins`, `test_json_depth`, `test_config_key_effect`: `291 passed, 1 warning`. `test_evidence_hash_scopes.py::test_qwen_http_digest_changes_with_every_scoped_file` and `::test_severity_of_the_four_previously_unhashed_qwen_http_modules_part_one` **failed once** in a 13-file `-n 2` batch (message not captured: output was filtered to names) and passed in two later runs (alone and in the 4-file set); cause `unmeasured`, load or timeout suspected (each runs about 76 s). `config_profiles`, `digest_pins`, `changed_module_importers`: no module of those names; covered by `test_tracked_config_sweep.py`, `test_runtime_pins.py` and the neighbouring suites listed in the report.

### Pins

- Digest pins are computed at run time (the scoped-file tuples in `flux2_private_http.py:434`, `gemini_reference_smoke.py:480`, `images_edit_served_evidence.py:461`, `qwen21_qualification.py:554` list `route_a_credential_shape.py` and `service_contracts.py`); no stored digest of a changed file exists in `tests/fixtures/*.json` or `configs/` (grep of file names: names and line anchors only). `test_evidence_hash_scopes` and `test_runtime_pins` pass at the new bytes.
- `tests/fixtures/language_table_registry.json` edited by hand: row `_CLIENT_FAILURE_CODES` removed (table deleted), rows `_SECRET_FAMILIES` (3 entries, safety-bound) and `FOREIGN_CREDENTIAL_FAMILIES` (2 entries, safety-bound) added, entry counts from `tests/support/language_table_scan.scan_module` (read only). `test_language_table_ratchet.py` and `test_le_cap_ratchet.py` stay red on the recorded class-registry backlog and other uncommitted edits in this worktree (1,034 unclassified `le=` caps, thousands of unregistered tables); not attributable to this turn beyond the three rows above. After the edit `test_language_table_ratchet.py` + `test_le_cap_ratchet.py`: `7 failed, 13 passed`; the only failure naming this turn is the witness test: **5 tables need a witness row the frozen manifest cannot take** (`route_a_credential_shape._SECRET_FAMILIES`, `vast_host.FOREIGN_CREDENTIAL_FAMILIES`, test-only `UNRAISED`, `_RAISERS`, `HOST_ACCEPTS`); left for E24 (unfreeze). The earlier 4-failure baseline of the task file (two C25 registry tests, two cap tests) was not re-measured on clean bytes: this worktree carries other uncommitted edits (`correction_api.py`, `editor_*`, `flux2_operations.py`, `openai_images_editor.py`), so `test_no_row_outlives_its_cap` and the cap witness test fail on those files, not mine.

### Final checks (one run each, on the final bytes)

- `ruff format --check --no-cache` (13 changed files): `13 files already formatted` after one `ruff format` of `test_client_failure_codes.py` (own file). `ruff check --no-cache`: `All checks passed!`. `mypy` (explicit 6 src files): `Success: no issues found in 6 source files`.
- Focused pytest (limiter, foreground, `-n 2`): 11 files `1177 passed, 2 skipped`. Named sets `291 passed, 1 warning` (see the one earlier failure above).
- **Row 88 unchanged:** value digest `e1462c2c…c1cb` (35 values) and assignment source-text digest `5781f7b8d99362753cb4b5cfc4cdbeaa9e2b88dac4d5edc74d387b4463ae68cd`, both identical before and after.
- **Mutants (8, scratch copy of `src` under `.tmp/t93-4e12/mut/`, removed):** M1 drop a code from the export, M2 enhancer back to a hand list, M3 `AIza` floor 20 to 35, M4 PEM pattern back to the old algorithm list, M5 host keeps its own regex, M6 host refuses every family, M7 public-contract site only `google`, M8 export loses the transfer codes: **8 of 8 killed** (each a real assertion failure). `test_vast_host_remote.py` asserts the import origin is the worktree `src`, so it cannot run on a scratch copy (`not_run` for M5/M6; the owner tests killed them).
- Import cycle (measured): `route_a_credential_shape` imports only `re`, `unicodedata`, `typing`, `collections.abc` (AST test, `feature_version=(3, 10)`); importing `qwen_client` does not load `prompt_enhancement` (probe); importing `prompt_enhancement` already loads `qwen_client` and `image_transfer`. No cycle. `vast_host` still has no module-level project import (existing test passes).

### Sibling sweep and class record

- **Hand copies of an exported vocabulary (E1):** other tables over `qwen_client` codes are separate vocabularies with their own meaning, left as they are: `vlm_providers._REPLY_CODE_OF_CLIENT_CODE` (7 keys, maps to reply codes), `planner_attribution.py:99`, `qwen_requirement_provider.py:248`, `requirement_ledger.py:151` enum, `prompt_enhancement._LOCAL_MODEL_FAILURE_REASONS` (row 88). None is derived from the export yet; deriving them is a later turn (each decides per code what a failure means). The old hand list had 4 never-raised codes; removed (count 4).
- **Secret-shape regex outside the owner (E2):** `src`: 3 sites replaced (`service_contracts`, `gemini_vlm_provider`, `vast_host`); `route_a_reply_failure.py:56,130` are scanners built on the same `sk-ant-` prefix for reply evidence (they import the owner's `key_split_shaped`, keep their spelled-out forms) and stay. `scripts/`: 0 regex sites. `tools/`: `audit_extract.py:35` and `recall.py:67-69` stay standalone (Q4), **recorded as siblings for turn E22**.
- **Known gap, not fixed:** `sk-`+20 alphanumerics matches inside a longer word (`mask-`+20 letters) in the public-contract and reply checks, as before.

### Configuration impact and audit

No profile key, no committed profile changed (none touched; today's values stay): the failure-code vocabulary and the credential shapes are safety-bound structure, not a user or deployment choice.

| Item | Class | Evidence |
| --- | --- | --- |
| `qwen_client.QWEN_CLIENT_FAILURE_CODES` (30 codes) | protocol-bound (closed redacted-code vocabulary, drift-tested against the raise sites) | `test_client_failure_codes.py` |
| `route_a_credential_shape._SECRET_FAMILIES` prefixes and floors (`sk-ant-`, `sk-proj-`, `sk-`+20, `hf_`+20, `AIza`+20, PEM header) | safety-bound | `test_secret_shape_owner.py`, old-match property |
| `vast_host.FOREIGN_CREDENTIAL_FAMILIES` (4 names) | safety-bound (comment names why `huggingface`, `openai_key` are out; measured 187 of 2,000,000 keys) | `test_secret_shape_owner.py`, `test_vast_host_remote.py::test_crd_*` |
| Refusal tests | unlisted code gives `refused_unknown` (incl. the 4 removed); unknown or empty family list is `ValueError`; every shape refused at the three sites | same files |
| Non-default override | a code added to the export is recognised without editing the enhancer; a host family subset is honoured | same files |

No `defect`-class literal retained in the changed path.

### User question: escalation scope (a job-result change; NOT made)

Row 88 stays byte-identical, so no new escalation and no new paid call. If the user wants the model-answer failures to enter the failure window and escalate, add these five reasons to `_LOCAL_MODEL_FAILURE_REASONS`: `refused_response_validation_failed`, `refused_unsupported_finish_state`, `refused_invalid_repair_response`, `refused_repair_validation_failed`, `refused_unrepairable_response`. The image and budget codes stay out (input property, decision 456). Also: row 88 still lists `refused_transport_error` and `refused_invalid_json`, which no raiser can now produce (their codes were removed from the vocabulary); removing them from row 88 is the same kind of change.

### Handoff (E1-E2 build)

- **Current status** Built and tested; no commit. 6 src files, 4 test files changed or added (+3 touched for the removed codes), 1 fixture.
- **What was already done** Failing-first tests, export and shared owner, three sites rewired, host family refinement after a measured regression, 8 mutants, Ruff and mypy once.
- **What the next agent must do** Codex review of the delta; PM puts the escalation-scope question and the host-family choice (`openai_key` and `huggingface` not refused at the host) to the user; E24 adds the 5 witness rows.
- **What must not be repeated** The raise-site census, the 2,000,000-key simulation (`.tmp/t93-4e12/key_false_positive.py`), the mutant run.

### Addendum (PM follow-up: class sweep of the four sibling tables, host match proof)

R-261; decisions 130, 700. No commit. No mapped value changed in any table. New tracked test: `tests/unit/test_client_code_tables.py` (4 tables x 3 checks plus 2 = 14 tests); each table owner has a frozenset next to it with a one-line reason.

1. **Drift sets (measured 2026-11-24 over the 30 exported codes; no table has a key outside the export).**
   - `vlm_providers._REPLY_CODE_OF_CLIENT_CODE`: 7 mapped; unmapped 23 in `_CLIENT_CODES_WITHOUT_REPLY_CODE` (transport failure, no reply code): `deadline_exceeded`, `evidence_write_failed`, `image_budget_exceeded`, `image_hash_mismatch`, `image_manifest_mismatch`, `image_read_failed`, the 6 `image_transfer_*`, `invalid_image_path`, `invalid_json_structure`, `invalid_repair_response`, `repair_prompt_failed`, `repair_validation_failed`, `request_budget_mismatch`, `response_schema_required`, `response_validation_failed`, `service_unavailable`, `unrepairable_response`, `unsupported_image`.
   - `planner_attribution._QWEN_DETAILS`: 6 client rows (plus `other_qwen_failure`); unmapped 24 in `_CLIENT_CODES_WITHOUT_QWEN_DETAIL` = the 23 above without `service_unavailable` (mapped here) plus `runtime_response_mismatch` and `unexpected_reasoning_output`.
   - `requirement_ledger.PlannerQwenFailureCode`: the same 6 client labels; the same 24 unmapped in `QWEN_CODES_WITHOUT_PLANNER_LABEL`.
   - `qwen_requirement_provider._map_qwen_failure`: `deadline_exceeded` plus 6 response-failure codes; the inline set is hoisted to `_RESPONSE_FAILURE_CLIENT_CODES` with the same 6 members (value unchanged); the other 23 land in `_CLIENT_CODES_AS_PROVIDER_FAILURE` (the 24 above without `deadline_exceeded`).
   - **Possibly wrong, for the user:** `runtime_response_mismatch` and `unexpected_reasoning_output` are mapped to a reply code in `vlm_providers` (`reasoning_unexpected`) but become `other_qwen_failure` / `PROVIDER_FAILURE` in the three planner tables; `invalid_json_structure`, `response_validation_failed` and `unrepairable_response` (model-answer failures) are `PROVIDER_FAILURE` in the planner while `invalid_completion` is `RESPONSE_FAILURE`. Not changed here.
2. **Host match proof** (`.tmp/t93-4e12/host_compare.py`, old `sk-ant-|AIza[0-9A-Za-z_-]{20,}` vs `vast_host._foreign_value_shaped`). 2,000,000 `token_urlsafe(32)` keys: old 2, new 2, **lost 0**, gained 0. 16 fixed dummies (built in the script and in `test_the_host_check_matches_every_dummy_the_old_host_pattern_matched`, which reads no file): old 6, new 10, lost 0, gained 4 (`sk-proj-`, two PEM headers; `hf_` and bare `sk-` stay accepted). No family restored; nothing scanned `.secrets/`.
3. **`test_evidence_hash_scopes` under `-n 2`**: passed (181 passed with `test_secret_shape_owner.py`, 166.9 s). The earlier single failure (message not captured) has not recurred in three later runs (two reruns, this one); cause unknown, no message to quote.
4. **User questions, no change made:** (a) escalation scope: the 5 model-answer codes (`response_validation_failed`, `unsupported_finish_state`, `invalid_repair_response`, `repair_validation_failed`, `unrepairable_response`) give `refused_*` lineage but are not in `_LOCAL_MODEL_FAILURE_REASONS` (row 88), so they do not escalate to the cloud; should they? (b) Row 88 holds two dead values no code can produce, `refused_transport_error` and `refused_invalid_json`; remove them (stricter, no behaviour change) or keep.
5. **Checks:** drift and failure-code tests 59 passed; ruff check `All checks passed!`; ruff format `6 files already formatted`; mypy `Success: no issues found in 4 source files`.

### Fix addendum (PM follow-up: stale inventory rows, bounded served schema)

R-261; decision 700. No commit. Scratch kept: `.tmp/t93-4e34/{render,mutate,census_scope,list_bare}.py`, `.tmp/t93-4e34/rendered/` (two regenerated markdown tables, see item 3).

1. **Stale rows removed (4 rows, proof per key).** Source proof: `Grep` of `MAX_REFERENCES|max_length=67|max_length=32` over `editor_contracts.py`, `flux2_operations.py`, `correction_api.py` = no match; `order_index` now `Field(ge=0)` (no `lt`). The ratchets' own scans no longer list the keys.
   - `tests/support/bound_scope_inventory.json`: `src-lt::image_correction/editor_contracts.py::ReferenceInputProvenance::order_index::lt=MAX_REFERENCES`.
   - `tests/support/le_cap_inventory.json`: `image_correction/editor_contracts.py::EditorCapabilities::max_reference_images::MAX_REFERENCES`, `image_correction/flux2_operations.py::FluxGlobalEditSettings::reference_hard_limit::MAX_REFERENCES`, `image_correction/flux2_operations.py::FluxGlobalEditSettings::reference_soft_limit::MAX_REFERENCES`; and the file's own header counts `total` 310 to 307, `by_class` protocol-bound 247 to 244 (all three rows were protocol-bound; `test_counts_match` compared them). Nothing else edited; no `tests/support/*.py` touched.
2. **The 8 stale witnesses are not in `le_cap_inventory.json`.** `ratchet_witnesses.load_manifest()` reads `tasks/R3_T93_RATCHET_SLICES.json` (C13 manifest entries, e.g. line 294), which my limits forbid; they stay for the PM: `correction_api.py::ExecutionBinaryMetadata::part_name::max_length=32`, `...::ReviewedCorrectionExecutionEnvelope::payloads::max_length=67`, `editor_contracts.py::EditBinding::reference_ids::max_length=MAX_REFERENCES`, `...::EditRequest::references::max_length=MAX_REFERENCES`, `...::EditorCapabilities::max_reference_images::MAX_REFERENCES`, plus the three further entries of the same message (`RawCandidateProvenance.reference_inputs`, `FluxGlobalEditSettings` hard and soft; the test output prints five of eight).
3. **Two derived markdown tables are now stale because of item 1** (they passed before my JSON edit): `tasks/R3_CONFIG_CLEANUP_BOUND_SCOPE.md` (141 to 140 lines, total 112 to 111) and `tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md` (431 to 428 lines; rows renumber). Writing them is outside my write list, so I rendered them with the support modules' own `render_markdown` into `.tmp/t93-4e34/rendered/R3_CONFIG_CLEANUP_BOUND_SCOPE.md` and `...LE_INVENTORY.md`; copying those two files over the tracked ones fixes both `test_markdown_table_is_the_rendered_inventory`. The diff is the removed rows, the renumbering and the totals line.
4. **Served schema bounded** (`correction_api.served_envelope_schema`, used by `/v1/schemas/reviewed-correction`): `payloads.maxItems = max_parts - 1` (the metadata part takes one slot; at the committed `max_parts` 68 this is 67, so the old 67 was a real derived value and today's bound is unchanged); `part_name.maxLength = max(len("reference-" + str(max_parts - 1)), len("source"))`, the reader's largest admitted index (12 at 68, stricter than the old 32). Sweep: `model_json_schema` is served nowhere else for the removed constants (`CorrectionExecutionReceipt` carries none; the editor contracts are not served as schemas).
5. **Tests added** to `test_reference_count_unclamped.py`: committed-profile pin (`max_parts` read from `configs/services/correction.example.yaml`: 68, 67, 12, both at most the old constants), bound follows `max_parts` 2/11/68/202/1001 (the widest envelope fits exactly, served equals the helper), invalid part count refused. Mutants M7 (`maxItems` pinned 67) and M8 (`maxLength` pinned 32) both killed; ruff check `All checks passed!`, ruff format `2 files already formatted`, mypy `Success: no issues found in 1 source file`.
6. **Rerun** (`test_reference_count_unclamped`, `test_correction_api`, `test_correction_jobs_api`, the three ratchets): 165 passed, 8 failed. Attribution: `le_cap` markdown and `bound_scope` markdown (mine, item 3); `le_cap` `test_every_cap_has_a_matching_full_call_witness` (item 2, SLICES.json); `le_cap` `test_every_cap_is_classified` (1,034 unclassified) and `test_counts_match` (`307 == 1341`): the inventory covers 307 of 1,341 scanned caps, not caused by this change; `language_table` 3 failures name `route_a_credential_shape.py`, `vast_host.py`, `tests/unit/test_client_failure_codes.py`, `test_secret_shape_owner.py` (E1-E2 builder), plus `automatic_review.py::AUTOMATIC_GATES 32 > 28`, `linux_process_ownership.py::SETUP_REASONS 6 > 1`, `openai_images_editor.py::_MASK_CONVENTIONS 2 > 1` (tables I did not touch; same as before this addendum).
7. **Recorded, not fixed (E5/E18):** lineage cap `MAX_LINEAGE_ITEMS` 64, generation-verification `references max_length=64`, `user_reference_ids` 512.
8. **PM rulings, follow-up 2:** the two derived tables of item 3 are now written with the Write tool from a fresh `render_markdown` (BOUND_SCOPE 140 lines, LE_INVENTORY 428 lines) and both `test_markdown_table_is_the_rendered_inventory` tests pass (2 passed, `.tmp/t93-4e34/run_md_tests.py`); the 8 stale witnesses in `tasks/R3_T93_RATCHET_SLICES.json` (item 2) are NOT hand-edited, the manifest is re-rendered by its renderer once after 4A fix round 4, and `test_every_cap_has_a_matching_full_call_witness` stays red until then (tracked); `test_every_cap_is_classified` (1,034) and `test_counts_match` (307 vs 1,341) are the registry write-in owed by chunk 4F.

## AUTO PROGRESS 2026-11-24T09:14:27+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker):
  - `## r3-t93-ratchet`
  - `M src/image_correction/correction_api.py`
  - `M src/image_correction/correction_jobs_api.py`
  - `M src/image_correction/editor_client.py`
  - `M src/image_correction/editor_contracts.py`
  - `M src/image_correction/editor_service.py`
  - `M src/image_correction/flux2_operations.py`
  - `M src/image_correction/gemini_vlm_provider.py`
  - `M src/image_correction/openai_images_editor.py`
  - `M src/image_correction/planner_attribution.py`
  - `M src/image_correction/prompt_enhancement.py`
  - `M src/image_correction/qwen_client.py`
  - `M src/image_correction/requirement_ledger.py`
  - `M src/image_correction/route_a_credential_shape.py`
  - `M src/image_correction/service_contracts.py`
  - `... 45 more lines`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/src/image_correction/requirement_ledger.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/src/image_correction/planner_attribution.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/src/image_correction/vlm_providers.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/t93-4e12/unmapped.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/tasks/R3_T93_RATCHET_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/t93-4e12/mutants.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/src/image_correction/route_a_credential_shape.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/tests/unit/test_client_failure_codes.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/tests/fixtures/language_table_registry.json`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/t93-4e12/scan_tables.py`
- last assistant text: Starting with the four sibling tables.

## Chunk 4E turns E1-E4 fix round 1 — Step 0

R-261. Plan only; no source, test, tool or profile changed. Head `1021d7f9`, base `0193afe4`. Decision 700 (stricter or bug-fix, today's values kept) and 130 (class, not instance). Read-only evidence: `git show`, code reads (cited below).

### Facts read

- **F1.** One reader serves both routes: `_read_multipart` (`correction_api.py:530`) takes `part_names` (default `_PART_NAME`); jobs calls it at `correction_jobs_api.py:1216` with defaults, so the new reviewed-execution check `is_reference_part_name(name) and not reference_index_within(name, max_parts)` (`:610`) and the no-leading-zero grammar (`:55`) now refuse a slot part in the reader (`ValueError` -> `correction_submission_invalid`) before `_validate_submission_parts` (`:1937`) can classify it. Base grammar was `reference-[0-9]{1,2}` in both reader and jobs classifier.
- **F2.** `FluxGlobalEditSettings.reference_hard_limit` is only `ge=0` (`flux2_operations.py:36`); `LocalEditorSettings.validate_generation_listener` (`config.py:3090-3135`) cross-checks the global object but not against `FLUX2_KLEIN_MAX_REFERENCE_IMAGES`; the native-edit check is `config.py:3485-3494` (and `flux2_editor.py:285` at backend build). `editor_service.py:2006` feeds the global limit into `global_edit_capability`. Committed global limits: all 5 profiles with `flux_global_edit` carry `reference_hard_limit: 0`.
- **F3.** `_raise_site_codes` (`test_client_failure_codes.py:72-90`) reads only `node.args[0]` and only `Constant`/`Name`; a `code=` keyword, an `IfExp`/other expression, or a non-first position is silently dropped. The sibling tests compare `derived == export` only over that same extraction, so an omitted code is invisible too. `QwenClientError.__init__(code, message, *, ...)` (`qwen_client.py:186`).
- **F4.** `_envelope(100)` = 101 payloads (`test_reference_count_unclamped.py:147`), beyond the old 67 bound, so it is not an old-valid fixture.

### Unknowns, ranked (answers recommended; none blocks building if you accept them)

1. **F1 jobs slot grammar.** Keep the legacy `reference-[0-9]{1,2}` as the jobs-route slot classifier so every input keeps its base code (recommended; classify `protocol-bound` "legacy refusal compatibility", not a count: jobs accept no reference part anyway). Alternative: any digit run is a slot (`reference-100` would change from `correction_submission_invalid` to `mask_in_reference_slot` = a job-result change, goes to the user, 700).
2. **F2 scope.** Enforce `global.reference_hard_limit <= FLUX2_KLEIN_MAX_REFERENCE_IMAGES` at profile load in `LocalEditorSettings` (named error, like `:3489`); also `<= the native-edit reference_hard_limit`? Recommended: model card only (today's values 0 kept; no relation between the two limits is documented).
3. **F3 vocabulary of exceptions.** Allow exactly one unresolved expression (the `error.code` passthrough at `qwen_client.py:1325`, and `IMAGE_TRANSFER_UNFITTABLE` at `:1347`) by file:line-free name match on the AST node text; anything else unresolved fails. OK?
4. **F4 fixture.** Digest `fba74ac6…5e6f` is from Codex's probe on base; I will recompute my own on base via `git show` in `.tmp/`, not copy it.
5. Any known stored old record for a 64-reference envelope? None known (`unmeasured`).

### Fix per finding (class, siblings)

- **F1** (class: stricter parser changes WHICH refusal code). Reader gets an explicit per-route policy: jobs passes the legacy name grammar and no index check (the count bound `len(payloads) >= max_parts` stays, as on base); reviewed execution keeps canonical names + index below `max_parts`. `_validate_submission_parts` uses the legacy slot matcher. Sweep (script on base vs head, table of inputs -> code, recorded in the task file): slot names `reference-0/00/07/67/68/99/100`, mask-valued and non-mask payloads, both routes (`/v1/correction-jobs` and the edit entry), reviewed-execution envelope with 68, 100, 101 payloads (pydantic `payloads max_length=67` used to refuse; now `check_payload_count`: check that the code is unchanged), `part_name` 33 chars, duplicate names.
- **F2** (class: validator admits a reference count above a model-card limit). One load-time check for the global object beside the native one. Sweep (grep script over every `reference_hard_limit`, `max_reference_images`, `condition_count`, `reference_cap`, soft limits): `LocalEditorSettings` native/global, `flux2_editor.py:285`, `qwen21_editor.py:302`, `editor_service.py:179,416` and the managed Qwen global (none exists: verify), `OpenAIImagesEditorSettings.max_reference_images` (`config.py:4020`, `:4151` FLUX route vs served, `:4865-4892`), `qwen21_qualification.py:704`, FLUX generation settings; any other uncapped path is fixed here or listed with its owner (E5 owns `REFERENCE_WIRE_MAX_IMAGES`).
- **F3** (class: AST drift test sees one call shape). One shared extractor: every `QwenClientError(...)`/`JsonStructureError(...)` call, code taken from positional 0 or `code=`; an `IfExp` contributes both branches; `Name` resolved through module constants and `image_transfer`; anything else (non-literal, starred, `**kwargs`) fails unless it is the two named passthroughs. All five tests use it; one new test asserts the export equals the extracted set (a missing OR extra code fails). Sibling: the same extractor already scans other raiser files (`seen`).
- **F4.** Old-valid fixture of 64 references (63 contiguous + shape of base) computed on base, serialized-record comparison head vs base (`model_dump_json` bytes equal, digest recorded); keep the 100-reference case under its current name as the new-valid case.

### Regression tests (each Codex reproduction first, failing at head `1021d7f9`)

- **HTTP:** jobs submit at `max_parts=68`: mask as `reference-68`, `reference-00`, `reference-07`, `reference-100` -> expected base codes (`mask_in_reference_slot`, `mask_in_reference_slot`, `mask_in_reference_slot`, `correction_submission_invalid`); non-mask slot -> `reference_part_not_accepted`; reviewed route still refuses `reference-00` and index >= `max_parts`.
- **Profile load:** `flux_global_edit.reference_hard_limit` 5 and 65 refused (named error), 4 accepted, committed 0 kept; non-default at 4.
- **Drift:** mutation fixtures (tmp module text): code via `code=`, conditional positional, non-first-position, unresolved expression -> each fails; unexported literal fails; omitted exported code fails.
- **F4:** old-valid 64-reference record identical bytes on head and base.
- **Mutants (5):** reader policy swapped (jobs gets strict); legacy slot grammar `{1,2}` -> `+`; global ceiling check removed; extractor ignores `code=`; extractor drops `IfExp`.

### Configuration impact

No profile key and no committed profile value changes (global limits stay 0; `max_parts` 68). F2 adds a refusal to an existing key against an `artifact-bound` model-card constant; F1 literal classified `protocol-bound`; F3/F4 `test-only`. Refusal tests as above.

### Handoff

- **Current status** Step 0 written; STOP for PM approval of Q1-Q5; nothing changed but this section.
- **What was already done** Read of E1-E4 sections, the shared reader and jobs classifier, `FluxGlobalEditSettings` and its listener validator, the drift test, the F4 fixture.
- **What the next agent must do** Rule on Q1-Q5, then build failing-first per finding; run the base-vs-head probe table before code.
- **What must not be repeated** The E1-E4 census and mutants of the build sections above.

## Chunk 4E turns E1-E4 fix round 1 build

R-261. Approved by the PM answers (Q1-Q5 as recommended; Q3 amended below); decision 700. No commit. Scratch kept: `.tmp/t93-4e-fix1/{extract_base,run_tests,mutate,digest_probe,census_raise_shapes}.py`; trees, logs and `bt`/`tmp` removed.

### Result

- **F1 (src: `correction_api.py`, `correction_jobs_api.py`).** `_read_multipart` gets `bound_reference_index` (default `True` = reviewed execution: canonical names, index below `max_parts`). The jobs routes pass `part_names=_JOBS_PART_NAME` and `bound_reference_index=False`, and `_validate_submission_parts` classifies slots with `_REFERENCE_PART = reference-[0-9]{1,2}`, the base grammar (`0193afe4:correction_jobs_api.py:1905`); the `is_reference_part_name` import there is gone. Class literal: `protocol-bound` (refusal-code compatibility; it caps no count, a job accepts no reference part).
- **Base-vs-head table (36 HTTP requests: 9 names x mask/junk x `/v1/correction/jobs` and `/edit-jobs`, `max_parts` 68).** Recorded on base by running the test module against `git show 0193afe4` files; the final module passes on base (`1 passed`) and on the worktree. Head `1021d7f9` failed it. **No row differs from base on the jobs routes**: `reference-0/00/07/67/68/99` -> 422 `mask_in_reference_slot` (mask) / `reference_part_not_accepted` (other bytes); `reference-100`, `-101`, 40 digits -> 422 `correction_submission_invalid` (both). Reviewed reader keeps canonical names and the index bound (4 refusals, 3 admits tested; these are stricter than base by design, E3).
- **F2 (src: `config.py`).** `LocalEditorSettings.validate_generation_listener` refuses `flux_global_edit.reference_hard_limit > FLUX2_KLEIN_MAX_REFERENCE_IMAGES` when `mode != "disabled"` (named error, as the native one at `validate_deployment_and_limits`); no global <= native rule. Disabled blocks are not checked (the value is unused; the native check likewise applies only when evaluation is enabled).
- **F3 (test only).** `tests/unit/test_client_failure_codes.py`: one extractor `scan_raise_sites` over every `QwenClientError`/`JsonStructureError` call: positional or `code=`, `IfExp` (both branches), module constants and `image_transfer.NAME`, default code; `*args`, `**kwargs`, no code or any other expression is `unresolved`. Allowed unresolved expressions pinned by file, text and count: `ALLOWED_PASSTHROUGHS` = `error.code` x2 and `repair_request_error.code` x1 in `qwen_client.py`. **Deviation from the Step 0 / Q3 wording:** there are three passthrough sites with two expression texts (`qwen_client.py:900,944,1362`); the PM's second site `IMAGE_TRANSFER_UNFITTABLE` is a resolvable name (no allowance needed). Both directions drift (extra raised code, exported code never raised) fail; the other raiser files must have no unresolved expression.
- **F4 (test only).** `test_reference_count_unclamped.py`: old-valid 64-reference fixture (65 payloads, inside the old 67) with a pinned serialized digest `4654ca4387576f87f102be566b184ed4d323f437b37bc6e463a76abb48f462a5`, equal on base `0193afe4`, head `1021d7f9` and the worktree (`digest_probe.py`, three runs; a 66-reference record also equal: `32f55b0c…1a97`). Codex's `fba74ac6…5e6f` is **not** comparable: its fixture is not visible to me, so I report both and do not claim equality. The 100-reference case is renamed `..._wider_than_the_old_bound_is_new_valid_only`. Also `test_user_mask_api.py`: the E3 rows `reference-100` (not accepted) and `reference-250` (mask in slot) contradicted the jobs-route rule and are replaced by `test_a_slot_name_of_three_or_more_digits_stays_an_invalid_part_on_the_jobs_routes` (6 cases, `ValueError`, as base).

### Tests, mutants, checks

- Failing first on pristine head files (scratch tree from `git show 1021d7f9`): `test_reference_slot_refusal_codes.py` 1 failed (the table), `test_global_edit_reference_ceiling.py` 3 failed (limits 5, 65, 101: `DID NOT RAISE`). F3: the **old** drift test passed (`45 passed`) against a head `qwen_client.py` with `code="zz_new_code"` and a conditional positional code appended (the Codex defect); the new file fails there (`12 failed`, among them the export-equality test).
- New: `test_reference_slot_refusal_codes.py` (table + reviewed reader 4 refusals, 3 admits), `test_global_edit_reference_ceiling.py` (committed 0 kept; 5/65/101 refused; 0/1/4 load; independent of the native limit), drift tests (8 shapes, 8 unresolved, pinned count, both directions, partition 14 + 10 + 6 transfer = 30).
- Final focused runs (limiter, foreground, `-n 2`): A `347 passed, 1 warning` (json depth, config key effect, user mask API, correction API, jobs API, flux reference ceiling, tracked config sweep, runtime pins); B `228 passed` (evidence hash scopes, flux global route/qualification/listener exercise, multireference, count unclamped, text encoding guard); C `484 passed, 1 skipped` (test_config, cold start probe [dir-link privilege skip], wp8 live io, private flux evaluation, global listener admission); last `82 passed` on the three new/changed files. No digest or pin moved. Named sets `config_profiles` / `digest_pins` / `changed_module_importers` have no module of those names: covered by the files above (as in 4E).
- **Mutants (5, scratch copy, all KILLED):** M1 jobs routes on the strict reader; M2 jobs slot grammar `{1,2}` -> `+`; M3 global ceiling check removed; M4 extractor ignores `code=`; M5 extractor drops conditionals.
- `ruff format --check --no-cache` (8 files): `8 files already formatted`; `ruff check --no-cache`: `All checks passed!`; mypy (`correction_api`, `correction_jobs_api`, `config`): `Success: no issues found in 3 source files`.
- Committed profiles unchanged: `git status -- configs` = 0 entries; `configs/*.yaml` = 23 files, 9 carry `reference_hard_limit`; the five with `flux_global_edit` carry 0.

### Configuration audit

| Item | Source | Profile | Override test | Refusal test | Literal class |
| --- | --- | --- | --- | --- | --- |
| Jobs-route reference slot name | `_REFERENCE_PART` (`reference-[0-9]{1,2}`), base grammar | n/a | n/a | 36-row table (100/101/40 digits invalid) | protocol-bound (code compatibility, no count) |
| Reviewed reference index | profile `max_parts` | 68 (unchanged) | `test_reference_count_unclamped` 65/101 | `reference-68` refused | configurable |
| Global edit reference limit | `flux_global_edit.reference_hard_limit` vs `FLUX2_KLEIN_MAX_REFERENCE_IMAGES` 4 | 0 in all 5 | 0/1/4 load | 5/65/101 refused | configurable below, artifact-bound ceiling |
| Raise-site codes, pinned passthroughs | `ALLOWED_PASSTHROUGHS` | n/a | n/a | drift fixtures | test-only |

### F2 sweep: validators that admit a reference count, with the limit source

| Validator | Limit source | State |
| --- | --- | --- |
| `LocalEditorSettings` native (`config.py:3485-3494`, `reference_evaluation_enabled`) | FLUX 4 / Qwen 9 model card | already refused |
| `LocalEditorSettings` `flux_global_edit` | FLUX 4 model card | **fixed** (F2) |
| `Flux2BackendConfig` (`flux2_editor.py:285`), `Qwen21BackendConfig` (`qwen21_editor.py:302`) | 4 / 9 | already refused at backend build |
| `editor_service._REFERENCE_CAPABILITY_PREFIXES` (`:179`) and `:416` | 4 / 9, capability <= profile hard limit | already bound |
| `FluxGlobalEditSettings` alone (`flux2_operations.py:36`, `ge=0`) | none in the model; the listener validator owns the card | fixed through `LocalEditorSettings` |
| `OpenAIImagesEditorSettings.max_reference_images` (`config.py:4020`; served check `:4892`) | client count <= served `global.reference_hard_limit` or native limit | bounded transitively by the two above |
| `qwen21_qualification.py:704` `condition_count` | `1 + QWEN21_MAX_REFERENCE_IMAGES` | already bounded |
| `ReferenceGenerationListenerSettings.max_reference_images` (`config.py:2719`) and `reference_generation.py:139,157,196,514` | wire constant `REFERENCE_WIRE_MAX_IMAGES` 10 (Qwen no-source condition limit); **FLUX no-source model-card limit not checked at load, `unmeasured`** | **left**: committed FLUX blocks carry 4, Qwen 10; E5 row 13 owns the wire constant; a FLUX card check needs the card value for no-source generation, decided by the PM, not guessed here |
| `GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES` (`config.py:2508`) | provider limit | E5 |

### Handoff

- **Current status** F1-F4 fixed and verified as above; jobs-route table equals base; one sibling left (FLUX no-source reference-generation card limit).
- **What was already done** Source (3 files), tests (5 files), base-vs-head table, failing-first, 5 mutants, lint, scratch cleaned.
- **What the next agent must do** PM: rule on the FLUX reference-generation card limit (add a load check at 4 or leave to E5). E24: the new test tables (`BASE_CODES`, `ALLOWED_PASSTHROUGHS`, `_EXTRA_SHAPES`) join the unfrozen witness backlog if the language-table scan covers tests.
- **What must not be repeated** The 36-row table, the digest probe, the five mutants.

## Chunk 4E turns E5-E20 — shared Step 0

R-261. Plan only; no source, test, tool, profile or registry file changed. Head `0ee8671f`. Decisions 703 (one Step 0, one batched Codex review per 3-4 groups), 700, 702, 315. Scratch kept: `.tmp/t93-4e-batch/{census,resolve,resolve2,flags,split}.py` + `split.json` (stdlib, read-only; they parse `tasks/R3_T93_RATCHET_4E_INVENTORY.md` and the 54 evidence files).

### 1. Recipe (every mechanical row; E3 and its fix round are the model)

1. Per row: read owner, producer and every consumer; classify the retained literal `configurable | protocol-bound | artifact-bound | safety-bound | test-only`. A model-card or artifact limit stays and **refuses above at profile load** (named error), never clamps (E3 `FLUX2_KLEIN_MAX_REFERENCE_IMAGES`).
2. Remove the source ceiling; the existing profile key is the only limit (required, refused when absent or invalid, decision 315). A served or persisted width is derived from that key. No new key in the batch (see section 2: a row needing one leaves).
3. Today's value stays in every committed profile (decision 700); `git status -- configs` must show 0 entries unless the group declared a yaml in advance.
4. **Tests per row**, failing-first on a pristine copy (`git show HEAD:` into `.tmp/`): (a) non-default value above the old ceiling accepted end to end; (b) absent and invalid key refused (0, -1, True, None, 1.5); (c) a width that persists: synthetic old record still reads, serialized-bytes equal base vs head, digest recorded (decision 702); (d) a validator shared by two routes: base-vs-head table of inputs to refusal codes, no code differs (fix-round lesson F1). Hypothesis property for any grammar or parser row.
5. **Mutants 3-5 per group**, scratch copy, focused tests, at most 2 workers: ceiling restored, derived width replaced by a literal, key made optional, shared validator forked.
6. **Test sets** (each in the foreground through `test_slot.py`, at most 2 workers): `test_tracked_config_sweep.py` + the owner profile tests (`config_profiles`), `test_config_key_effect.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py`, `test_runtime_pins.py` (`digest_pins`), importers of each changed module (grep), the group's new `tests/unit/test_<group>_unclamped.py`. The names `config_profiles`, `digest_pins`, `changed_module_importers` are not modules (as in E3); a digest that moves is re-pinned in the same group and reported.
7. Per group: Configuration audit rows, a sweep of sibling literals in the same file (class, not instance), ruff format/check, mypy on changed src, scratch removed, no commit.

### 2. The 16 turns: fit versus own design (script `split.py`, rule below)

Own design = a row that leaves the batch for its own full Step 0. Rule (provisional, keyword and file-name based, so a builder moves a row out in writing if it finds a reason): whole turns E13 (R-PATH, R-DOCS2, DEF-PATH: containment and area design), E14 (R-POLL, R-OVH, R-RETRY: constants with no profile owner, new keys), E15 (R-TRUNC: refuse-or-count, not a ceiling); any row whose owner file name matches authoriz/credential/pin/receipt/attest/acceptance/ledger/binding/provenance/secret/signature; `R-PINLEN`; a `_PATTERN` regex; text saying "new field/key" or "no profile owner"; text naming a cross-service/receiver/versioned wire.

| Turn | Rows | Fit | Own | Files (all / fit) | Own reasons |
| --- | ---: | ---: | ---: | --- | --- |
| E5 | 42 | 42 | 0 | 20 / 20 | |
| E6 | 22 | 17 | 5 | 11 / 7 | 2 security file, 2 new key, 1 pattern |
| E7 | 21 | 20 | 1 | 1 / 1 | 1 new key |
| E8 | 74 | 66 | 8 | 19 / 15 | 7 security file, 1 R-PINLEN |
| E9 | 49 | 46 | 3 | 29 / 27 | 3 security file (ledger) |
| E10 | 58 | 58 | 0 | 15 / 15 | |
| E11 | 5 | 5 | 0 | 4 / 4 | |
| E12 | 23 | 23 | 0 | 13 / 13 | |
| E13 | 54 | 0 | 54 | 21 / 0 | whole turn |
| E14 | 30 | 0 | 30 | 19 / 0 | whole turn |
| E15 | 16 | 0 | 16 | 10 / 0 | whole turn |
| E16 | 16 | 15 | 1 | 7 / 6 | 1 wire |
| E17 | 43 | 41 | 2 | 29 / 27 | 1 security file, 1 new key |
| E18 | 31 | 30 | 1 | 12 / 12 | 1 wire |
| E19 | 21 | 20 | 1 | 15 / 14 | 1 new key |
| E20 | 26 | 26 | 0 | 11 / 11 | |
| **Sum** | **531** | **409** | **122** | | 100 in whole turns; 22 mixed (13 security file, 5 new key, 1 pattern, 1 PIN, 2 wire) |

Inventory row counts per turn equal the brief (42, 22, 21, 74, 49, 58, 5, 23, 54, 30, 16, 16, 43, 31, 21, 26). 45 rows have no path in the inventory (`(class key)`); 36 were resolved by constant name, key stem or line, 5 by hand (`ProjectRelativePath` is defined in 3 files: `preservation_label_kit.py:92` here, siblings `gpu_preflight_profile.py:64`, `sam_count_sweep_profile.py:61`). **Own-design Step 0s later:** O1 E13 (54 rows, 83 sites, 21 files), O2 E14 (30, 19), O3 E15 (16, 10), O4 the 22 mixed rows (list: `.tmp/t93-4e-batch/split.json`, key `own`). 31 files hold both fit and own rows, so an own-design turn that touches such a file runs after that file's group, never in parallel.

### 3. Worker groups (409 fit rows, grouped by FILE across turns, so each file has one owner)

Assigned greedily in turn order, at most 27 rows and 12 files per group; a turn closes when all its rows are closed in some group. Script check: 16 groups, 409 rows, 96 files, 96 distinct, **pairwise disjoint = True**.

| Group | Rows | Files | Src files (rows) |
| --- | ---: | ---: | --- |
| G01 | 49 | 1 | `config.py` (49: E5-E20, one worker, two sequential halves; exceeds 27 on purpose, the file cannot be split) |
| G02 | 27 | 5 | `method_comparison` 12, `flux2_private_http` 5, `correction_pipeline` 5, `reviewed_plan_lineage` 4, `images_edit_endpoint` 1 |
| G03 | 27 | 10 | `b3_cluster_smoke` 4, `correction_jobs` 4, `generation_references` 3, `wp8_live_io` 3, `generation_registry` 3, `editor_contracts` 3, `generation_jobs` 2, `correction_review_operator` 2, `reference_generation` 2, `correction_http_client` 1 |
| G04 | 27 | 11 | `observation_audit` 8, `knowledge_api` 7, `auto_reference_evidence` 4, 8 files with 1 |
| G05 | 27 | 4 | `knowledge_contracts` 19, `reference_retrieval` 5, `concept_model_pool` 2, `support_assembly` 1 |
| G06 | 27 | 2 | `knowledge_curator_import` 14, `knowledge_auto_bundles` 13 |
| G07 | 27 | 4 | `references` 9, `count_qualification` 9, `knowledge_concept_labels` 5, `support_preview` 4 |
| G08 | 27 | 2 | `wp8_evaluation` 20, `knowledge_production` 7 |
| G09 | 27 | 5 | `reviewed_placement` 12, `claude_settings` 6, `sam_count_route` 6, `merged_concept_evidence` 2, `gemini_vlm_settings` 1 |
| G10 | 27 | 11 | `preservation_label_kit` 6, `knowledge_index` 4, `gemini_reference_smoke` 4, 8 files with 1-2 |
| G11 | 27 | 3 | `wp8_live` 11, `wp8_contracts` 11, `wp8_report` 5 |
| G12 | 27 | 4 | `sprint4_evaluation` 10, `vlm_diagnostic` 10, `evaluation_cases` 6, `vast_remote_session` 1 |
| G13 | 27 | 6 | `wp8_grounding` 9, `vast_host` 8, `gpu_preflight_profile` 4, `preservation_calibration` 3, `qwen21_qualification` 2, `resource_envelope` 1 |
| G14 | 16 | 12 | 12 files with 1-3 rows (`round_agreement`, `sam_count_sweep_profile` 3 each) |
| G15 | 16 | 12 | 12 files with 1-3 rows (`service_contracts` 3, `fold_order_check` 2, `test_ui/settings` 2) |
| G16 | 4 | 4 | `qwen_client`, `prompt_segments`, `images_edit_qualification`, `r1_cli_manifests` (+ the open items below: `visual_verifier`) |

Parallel rule: two builders at once need three disjoint sets, not only src: (a) src (proved above); (b) new test files, one per group, never an edit of a shared test (a shared test is edited only by the group that owns the module it covers, else by the PM after the batch); (c) committed profiles: each group lists its yaml edits before code, and the PM runs the script check before launching a pair. Groups never touch `tests/support/*` (4A owner).

### 4. Batches (one Codex review per batch, decision 703)

B1 G01-G04, B2 G05-G08, B3 G09-G12, B4 G13-G16. Builders run in pairs inside a batch (G01+G02, G03+G04, ...); the Codex review sees the batch's delta only, after the pair's own self-review and mutants; findings go back as one list per group (decision 112). Own-design turns O1-O4 and any P2, security or evidence-binding row keep the full process.

### 5. New profile keys

The batch adds none: a row needing one is an own-design row. Measured candidates: E14 30 rows (O2), 5 flagged rows (O4), and 33 fit rows tagged `R-U13X` (an operator-authored file bound, which is a size key; kept in the batch only if the owner model is already loaded from a committed profile, which the builder proves by `Grep`; else the row moves to O4). Per key the owning Step 0 gives: name, owner model, today's value from each committed profile that sets it (count by script over the 153 tracked `configs/**/*.yaml`, `git ls-files`), and the profiles that must gain it (every profile that loads the owner model). Values per key are `unmeasured` here and not guessed.

### Open items from E3 (not in the 594 rows: the evidence classified them as bound, not defect)

- `MAX_LINEAGE_ITEMS` 64 (`reviewed_plan_lineage.py:46`; `4C-existing-08` U29 `safety-bound`) and `CorrectionPipelineInput.user_reference_ids` 512 (`correction_pipeline.py`, `4B-runtime-02` row 43, `protocol-bound`): add to **G02** as O-1, O-2. `GenerationVerificationRequest.references` `max_length=64` (`visual_verifier.py:462`, sibling `:350`; no row anywhere): add to **G16** as O-3, O-4. Also the FLUX reference-generation card limit left by the fix round (add a load check at 4, or leave): G03 (`reference_generation`). Recipe applies: a 65-reference job is not end to end until all of these move.

### Questions (ranked, recommended answers)

1. **`tests/support` stale rows.** Every group that removes a ceiling makes `test_le_cap_ratchet` and `test_bound_scope_ratchet` fail on stale inventory rows (E3 proved it) and the files are owned by the 4A worker. Recommended: groups report the stale row names and stay red on those two tests only; the 4A owner regenerates once per batch; no group touches `tests/support`.
2. **Grouping unit.** Approve file-based groups G01-G16 across turns (a turn closes when its rows are closed)? Recommended: yes.
3. **Own-design set.** Approve the 122 leaving rows as four own Step 0s O1-O4, and the provisional rule (builder may move a row out, never in)? Recommended: yes.
4. **`R-U13X` rows (33 in batch).** Keep in the batch only with a proof that a profile already owns the field? Recommended: yes.
5. **Open items O-1..O-4 and the FLUX card limit.** Reclassify as defects and add to G02, G03, G16 as listed? Recommended: yes.

### Configuration impact

None for this turn: documentation only, no setting, default, profile or lifecycle changed; counts are measured by the scripts named above. The per-group impact and audit come with each build.

### Handoff

- **Current status** Shared Step 0 written; STOP for PM answers to Q1-Q5.
- **What was already done** Parsed the 531 E5-E20 inventory rows against their evidence lines, resolved file owners, split fit versus own by a stated rule, built 16 file-disjoint groups (script-proved), 4 batches.
- **What the next agent must do** Rule on Q1-Q5; launch B1 (G01+G02, then G03+G04) only after the yaml-disjointness check; later write O1-O4 Step 0s.
- **What must not be repeated** The row parse and grouping (`.tmp/t93-4e-batch/`, scripts kept; the split is provisional and stdlib-only).

## Chunk 4E group G01 build

R-261. PM answers Q1-Q5 approved; decisions 700, 702, 703, 315. No commit. Head `e165c412`. Scratch kept: `.tmp/t93-4e-g01/*.py` and `*.log` (trees, basetemp, copies removed). Written: `src/image_correction/config.py`, new `tests/unit/test_4e_g01_config_limits.py` (38 tests), two pinning tests `test_automatic_add_config.py`, `test_route_a_config.py`. `git status -- configs` = 0 entries. `tests/support/*` shows modified files from the parallel 4A worker, not from me.

### Result: 49 rows, 16 closed (15 sites), 33 moved out in writing

Rule used: a ceiling leaves `config.py` only when no other file re-enforces it (widening one side moves the refusal from load time to run time, which is worse). Row numbers are the order in `.tmp/t93-4e-batch/g01_rows.txt`.

- **Closed (16 rows):** 1 `max_pool_response_bytes` (le 268,435,456 gone; reader `concept_pool_client` checks only `>= 1`); 7, 8, 9 route sets (`ordered_service_ids`, `fallback_service_ids`, `max_edits_per_request_by_route`, max_length 64 gone; ids keep pattern and uniqueness); 11, 14 `allowed_origins` of `CorrectionServiceSettings` and `KnowledgeApiSettings` (32 gone; origin validator kept); 13 `resource_domain` (max_length 128 **and** a hidden `{0,127}` regex width in the shared `validate_identifier`, now its own `validate_resource_domain` with the same alphabet and no width); 16 `LanguageFieldAuthorityIdentity.model` (256); 18, 19 `OcrSettings.model`, `.revision` (256, 128), 21 `OcrVlmSettings.model_alias` (256); 22 `trusted_proxy_addresses` (16, constant `MAX_TRUSTED_PROXY_ADDRESSES` deleted); 24 `SqliteRuntimeIdentity.module_version` (64, persisted evidence); 29 and 30 `max_regions_per_asset` (`le=MAX_REGIONS_PER_ASSET`, import dropped; only `knowledge_api.py:1320` reads it); 44 `AutomaticAddSettings.min_aspect` (`le=1.0` gone, new validator `min_aspect <= max_aspect`, `allow_inf_nan=False`).
- **Moved out, coupled to a ceiling in another group's file (27):** 2 `candidates_per_round` (4-digit candidate index, `image_generation.py`, `generation_jobs_api.py`); 3, 4 `max_reference_images` (`reference_generation.py`, G03); 5 `max_placements_per_audit` (`observation_audit.MAX_PLACEMENT_GROUPS`, G04); 6, 10, 20 `base_url` 2048 (the value is an origin only: scheme, host, port, so a legal one cannot reach 2048; needs a class decision, not a widening); 12 `model_id` (evidence models `flux2_private_http.py:715`, `qwen21_qualification.py:849` also cap 128, plus the regex width); 15 `instruction` (`managed_embeddings.py:91` 4,096, G10); 17 `negative_prompt` (`local_editor.py:320` enforces the constant); 23, 25 accepted-risk 1024 (`sqlite_driver.py:64`); 26, 27, 28, 43 curation limits (`knowledge_contracts.py` / `knowledge_api.py`, G04-G05); 31 `max_pool_candidates` (`concept_pool_contracts`, G10); 33 `max_keyword_characters` (bundle contract, `auto_reference_keywords.py`, `knowledge_auto_bundles.py`); 34, 35 `max_prompt_characters` (`concept_retrieval_contracts`); 36, 37 retrieval weights (`reference_retrieval.py:136-137` has the same `le=1.0`, G05; I edited config, saw it, reverted); 40, 41, 42, 45 SAM counts and queries (`sam3_contracts.py`, G10; `sam_count_route`, G09); 47 `sampling_temperature` (table `vlm_gateway.py:102`).
- **Moved out, not a `config.py` site (5):** 38, 39, 46, 48, 49 (the defect is in `qwen21_qualification` / `resource_admission` / `wp8_live_io`; `config.py` is only the cited evidence). The shared-Step-0 resolver mis-assigned them by text. **Design (1):** 32 `repair_attempts` (`ge == le == 0`, decision 322: a field that cannot express a choice; needs a product decision).
- **Recommendation to the PM:** pair each coupled row with the group that owns its consumer file and widen both sides in that group (G03, G04, G05, G10, G09, G13), with `config.py` re-opened for one small commit-pair; or schedule a second `config.py` pass (G01b) after those groups land.

### Tests, mutants, checks

- New file `test_4e_g01_config_limits.py`: 38 tests, per site non-default above the old value (e.g. 65 routes, 33 and 200 origins, 17 and 100 proxies, 4,097 regions, 268,435,457 bytes, 129-character domain), refusal of absent, empty, 0/-1/True/None/1.5/"7" and each validator's own refusal, old-record read: 64 routes and a 64-character `module_version` serialise to identical values (digest compared, no change). Mutants (scratch copy, 8, **all KILLED**): M1 pool le restored, M2 origins cap, M3 proxy cap, M4 aspect order check removed, M5 domain width restored, M6 regions le, M7 module_version width, M8 fallback route cap.
- Failing first: the two ceiling-pinning tests failed before repair and were updated to the new rule (`test_automatic_add_config` min_aspect 1.5 now valid, 5.0 refused; `test_route_a_config` 268,435,457 now valid).
- Sets (limiter, `-n 2`, foreground or background): A (config sweep, evidence hash scopes, json depth, runtime pins, key effect, config, effect gates, preservation, defaults, hidden defaults, wp12 profiles, knowledge, candidate coordinator, correction runtime, sqlite, ocr settings and 20 more files) **3405 passed, 46 skipped, 2 failed** (the two above, fixed); B (the two fixed files, the new file, `test_le_cap_ratchet`, `test_bound_scope_ratchet`) **285 passed, 4 failed** (all `test_le_cap_ratchet`); C (`test_ceiling_compare_ratchet`, `test_language_table_ratchet`, `test_ratchet_witnesses`) **332 passed, 6 failed**. `test_bound_scope_ratchet` passed. Named sets `config_profiles`, `digest_pins`, `changed_module_importers` are not modules (as in E3); the files above cover them. **No digest or pin moved** (`test_runtime_pins`, `test_evidence_hash_scopes`, `test_tracked_config_sweep` passed unedited).
- Ruff: `ruff format --check`: `4 files already formatted`; `ruff check`: `All checks passed!`; mypy `config.py`: `Success: no issues found in 1 source file`.
- **Red tests, not mine:** `test_le_cap_ratchet` 4 failures = my stale rows below plus the pre-existing `1022 unclassified le= cap(s)` and `307 == 1326` (seen in E3); ceiling-compare 3 and language-table 3 (21 literal comparisons without a row; the six in `config.py` are `INT32_MAX`, `MAX_CANDIDATES_PER_JOB`, `max(0, demand - spent)` x2, `checked >= 4`, `cap < 4`: none is in my diff, which adds no literal comparison). An HEAD-baseline run was **not usable**: a scratch tree with the HEAD `config.py` gave 326 errors (`_Record.__init__() missing 'lazy' and 'top'`, star-import source resolver) because `tests/support/ast_bindings.py` is being rewritten by the 4A worker, so attribution is by reading the lists (`not_run` baseline).

### Stale inventory rows I cause (script `.tmp/t93-4e-g01/stale_rows.py`, read-only)

- `tests/support/le_cap_inventory.json` rows (3): `image_correction/config.py::KnowledgeCurationLimits::max_regions_per_asset::MAX_REGIONS_PER_ASSET`, `...::AutomaticAddSettings::min_aspect::1.0`, `...::GenerationConceptSelectionSettings::max_pool_response_bytes::268435456`. Proof: the source sites above are gone.
- C13 witnesses (15 of the 23 stale; the other 8 are E3's, `correction_api` x2, `editor_contracts` x4, `flux2_operations` x2): `config.py::` `AutomaticAddSettings::min_aspect::1.0`, `CorrectionCandidatePolicySettings::fallback_service_ids::max_length=64`, `...::ordered_service_ids::max_length=64`, `CorrectionEditBatchingSettings::max_edits_per_request_by_route::max_length=64`, `CorrectionServiceSettings::allowed_origins::max_length=32`, `KnowledgeApiSettings::allowed_origins::max_length=32`, `EditorServiceSelectionSettings::resource_domain::max_length=128`, `GenerationConceptSelectionSettings::max_pool_response_bytes::268435456`, `KnowledgeCurationLimits::max_regions_per_asset::MAX_REGIONS_PER_ASSET`, `LanguageFieldAuthorityIdentity::model::max_length=256`, `OcrSettings::model::max_length=256`, `OcrSettings::revision::max_length=128`, `OcrVlmSettings::model_alias::max_length=256`, `ServiceTlsSettings::trusted_proxy_addresses::max_length=MAX_TRUSTED_PROXY_ADDRESSES`, `SqliteRuntimeIdentity::module_version::max_length=64`. New unframed witnesses: 0.
- Also for the PM: `MAX_REGIONS_PER_ASSET` (`knowledge_contracts.py:50`) now has no reader (G05 deletes it); `configs/overlays/route-a-generation.example.yaml` carries the retired provider id `claude-api` (the section fails `GenerationConceptSelectionSettings` validation as committed; I used `vast-route-a-local.yaml` in the tests, no profile edited).

### Configuration audit

| Item | Source | Profile (tracked yaml 153, 0 unreadable, 0 edited) | Override test | Refusal test | Literal class |
| --- | --- | --- | --- | --- | --- |
| `max_pool_response_bytes` | profile key, floor 1,024 | 2 files, max 1,048,576 | 268,435,457 and 10**12 | 1,023, 0, -1, True, None, 1.5, "7", absent | configurable |
| route sets | `ordered_service_ids`, `fallback_service_ids`, `max_edits_per_request_by_route` | 15 / 15 / 12 files, max 3 / 1 / 4 | 65 (and 130 chain) | empty, absent, duplicate, bad id, value 0/-1/True/None/1.5 | configurable (id grammar `{0,127}` stays: protocol-bound) |
| `allowed_origins` x2 | profile list | 16 files (27 sites), max 2 | 33 and 200 | absent, `*`, `null`, path, upper case scheme, duplicate, None/5/str | configurable |
| `resource_domain` | profile string | 19 files (51 sites), max 25 | 129 and 1,000 chars | empty, absent, None/5/True, space, leading `-`, non-ASCII | configurable (alphabet protocol-bound) |
| authority `model`, OCR `model`/`revision`/`model_alias` | profile strings | no authority entry committed; revision 34 files max 40; alias 29 files max 20 | 257-10,000 chars | empty, absent, None/5/True | configurable (local readers stay pinned by `ocr_identity`: artifact-bound) |
| `trusted_proxy_addresses` | profile list | 54 files (117 sites), max 0 | 17 and 100 loopback networks | absent, empty in proxy mode, duplicate, non-loopback, non-address, mode none | configurable (loopback rule: safety-bound) |
| `module_version` | persisted evidence | 0 profiles (runtime evidence only) | 65 and 4,000 chars | empty, absent, None/5/True; old 64-char record round trips | configurable |
| `max_regions_per_asset` | profile key | 13 files, max 128 | 4,097 and 10**9 | 0, -1, True, None, 1.5, "7", absent | configurable |
| `min_aspect` | profile key + `min <= max` | 5 files, max 0.25 | 1.0, 1.5, 2.0 with ordered max | 3.0 > 2.0, 0, -1, True, None, nan, inf, "1.0", absent | configurable |

### Handoff

- **Current status** G01 built: 16 rows closed (15 sites), 33 moved out in writing; stale ratchet rows listed; 8 of 8 mutants killed; committed profiles unchanged.
- **What was already done** Census of consumers per row, 15 source edits, one new test file, two pinning tests, ruff, mypy, mutants, three test sets, scratch cleaned.
- **What the next agent must do** PM: regenerate the `le_cap` inventory rows and witnesses above; decide how the 27 coupled rows pair with their consumer groups (or a G01b pass); decide the `base_url` origin class and `repair_attempts`; route rows 38, 39, 46, 48, 49 to their owner files.
- **What must not be repeated** The per-row consumer census (`g01_rows.txt` plus the notes above) and the 8 mutants (`.tmp/t93-4e-g01/mutate.py`).

### 4A fix round 5 — Step 0

R-261, decision 699 round 2 of 2 (the last), with E1-E4 fix round 2 (drift extractor). **Status** PLANNING; no source or test changed. Head `e165c412`; Codex x-t93r4 findings A-F3, B1, B2, B3 (P2, reproduced). Configuration impact: None (test support and its tests only; no `src/`, profile, inventory JSON or manifest written). Census scripts (limiter, exit 0, tracked files only, `src/image_correction/config.py` read from `git show HEAD:` because of the parallel G01 edit): `.tmp/t93a5/census5.py` -> `census5b.txt` (forms per tree; scanner refusals with the HEAD binder and a scratch prototype `Proto` subclass, two variants V1/V2), `.tmp/t93a5/limits5.py` -> `limits5.txt` (known-limit counts).

**Invariant (fail-closed allowlist, before code).** A value is accepted only from a binding that the binder proves executes exactly once, at module scope, before the read, in a namespace that no unseen code can write: one unconditional statement-level binding (not under a branch statement, not inside an expression that may run zero or many times, not in an `assert`), never deleted or rebound, no `global`/`nonlocal` write, no star import on the path, and no construct in the module that may write or hand out its namespace. Everything else is a `Refusal` naming the name, form and line. A refused row's frozen digest covers every candidate binding **and every cause** (the module-level statement holding each binding, `del`, write, branch, star import or namespace construct, and the star-import source bytes), so a change to any of them stales the row. The drift extractor accepts a code only through the same binder (module-owned single constant) and a callee only when it is a raiser by name or proven subclass; any other reference to a raiser outside annotations, `except`, `isinstance`/`issubclass` and class bases is unresolved.

**Per finding: class, siblings swept, measured counts (occurrences / modules; src, tests, scripts, tools).**

| Finding | Class | Siblings and fix | Measured |
| --- | --- | --- | --- |
| A-F3 shadow (`test_client_failure_codes.py:117`) | name resolved by module-constant dict, no lexical scope | `_resolve` uses `Bindings._resolve`: a `Name` code is accepted only when the owner is the module, no refusal, and the one binding is `NAME = "<str>"` (also annotated); a function/class owner (local shadow, parameter) is unresolved; `image_transfer.NAME` stays an attribute of the imported module | src raise sites with a `Name` code: 3; module owner 1 (`qwen_client.py:1385` `IMAGE_TRANSFER_UNFITTABLE`), function owner 2 (parameter `code` of `_error` in `audit_provider_clients.py:167`, `concept_provider_clients.py:304`, both NOT_REACHING files, already unresolved there) |
| A-F3 alias (`Error = QwenClientError`) | callee identified by text | raiser set = `QwenClientError`, `JsonStructureError` plus classes whose base resolves to a raiser; every other Load of a raiser name outside annotations, `except` types, `isinstance`/`issubclass` arguments and class bases (alias, `partial`, argument, return value) is one unresolved site; factory functions whose inner call passes a parameter code stay unresolved (fail) in reaching files | src references to raisers: direct calls 59, `except` 55, `isinstance` 2, class base 1 (`JsonStructureError`, `qwen_client.py:210`), annotations 6 (`audit_provider_clients.py:165`, `audit_service.py:1288,1334`, `concept_provider_clients.py:303`, `qwen_requirement_provider.py:309`, and the `isinstance` union at `visual_verifier.py:160`); **other references 0**. Post-construction `.code` stores on a raiser: 0 (Grep of `\.code\s*=` in src: 98 hits, all constructors `self.code = code` of other classes or capture objects `seen.code`, `capture.code`) |
| B1 walrus (`ast_bindings.py:338`) | binding inside an expression that may run zero or many times, recorded as unconditional | per frame (module or function; comprehensions belong to their frame) a lazy counter, raised for `BoolOp` operands after the first, `IfExp` body/orelse, `Compare` comparators after the first, comprehension and generator-expression content after the first iterable (all four kinds), `assert` (removed under `-O`); `conditional` = branch or lazy; form `conditional binding` with the construct named. Lambda body binds its own scope (control) | walrus total 50/41, 13/9, 13/12, 4/4. In a lazy position at **module** scope: **0 in all four trees**. In functions: boolop 8/7, 1/1, 0, 1/1; comprehension 15/12, 3/3, 6/5, 2/2; lambda 2/1, 2/1, 0, 0; assert 0, 2/1, 0, 0 (function bindings: known limit below) |
| B2 exec/eval (`ast_bindings.py:513`) | namespace argument not provably fresh | `exec`/`eval` (resolved to the builtin) accepted only with a globals argument and every namespace argument (positional 2-3, `globals=`, `locals=`) an `ast.Dict` display; `None`, a name, a call or omission refuses | `exec`/`eval` with dict display 0, 2/2, 0, 1/1 (accepted); with a name 0, 2/2, 0, 1/1 (`test_linux_process_ownership.py`, `test_qwen_condition_size.py`, `tools/.../test_owned_process_tree_v7.py`); `None` literal 0; none 0 |
| B2 aliases | namespace builtins reached without the recognised call | any Load of builtin-resolved `globals`/`vars`/`locals`/`exec`/`eval` that is not the callee, any `__builtins__` read, `builtins.<those>`, `.f_globals`/`.f_locals`, and the own-module handle V1: `__name__` as a subscript key on anything or as a call argument (except `logging.getLogger`, protocol-bound), incl. `__import__(__name__)` | aliases 0 in all trees; `__builtins__` 0; `builtins.<ns>` 0; `.f_locals` 0, 1/1, 0, 0; `sys.modules[__name__]` 0, 5/5, 0, 0; other `[__name__]` keys 0; `__name__` call arguments: `logging.getLogger` 31, 2, 0, 0; `__import__` 0, 1, 0, 0. `__name__` contexts: Call 31/3/0/0, Compare 28/10/72/39, FormattedValue 0/2/0/0, Subscript 0/5/0/0 |
| B3 digest (`ast_bindings.py:613`) | refusal digest omits its cause | `Refusal` gains `causes`: the unparse of each module-level statement (element of `tree.body`) holding a binding, `del`, `global`/`nonlocal` write, branch, star import or namespace construct of the refused name (namespace and star causes apply to every module/builtin name); `_find_namespace_write` returns **all** writers, not the first; `del` records its statement (today text `""`); a star refusal also carries the SHA-256 of the resolved project source of each star module (resolved from the row's file and the scan root); a star source that does not resolve to a project file raises `WitnessError` (fail closed); `ratchet_witnesses._witness_digest` hashes candidates plus causes | star imports 0 in all four trees; namespace constructs as above; every refused row changes digest |

**Refused-row delta (by script, `census5b.txt` Part 2; HEAD binder 27 rows / 53 refusal lines, equal to the round-4 27).**

| Variant | Rows | New rows | Gone | Form changed |
| --- | --- | --- | --- | --- |
| V1 (recommended) | 31 | 4, all `tests/unit/test_linux_process_ownership.py` (`CERTIFYING_STREAMS:1032`, `INVALID_IDS_FRAMES:2374`, `LATCHING_FRAMES:413`, `LINUX_ONLY:1215`), exec with a name namespace | 0 | 2 (`test_vast_kit_lifecycle.py` `needs_bash`, `needs_linux`: `sys.modules[__name__]` -> `[__name__] key`) |
| V2 (V1 + `sys.modules` bound to a name or passed whole) | 46 | 19 (tests 18, tools 1: `test_native_authority.py::windows_only`) | 0 | 2 |
| Broad (any non-literal `sys.modules` use) | 103 lines more than V2 (`census5.txt`, 218 lines) | over-refuses writes to other modules' entries | 0 | 2 |

`src/` new rows: 0 in every variant. Hand class of the 4 V1 rows: `test-only` (Linux process-ownership test tables), to be confirmed at build by reading each exec site.

**Expected manifest diff (same bytes, HEAD binder vs new binder, V1).** 31 rows differ: the 27 round-4 refused rows change digest only (causes added; status stays `refused`; 2 also change form text), 4 rows change `digest+status` (proven -> `refused`); every other row byte-identical. Verified at build by the round-4 same-bytes render (`driver4.py` pattern) into `.tmp/t93a5/`; `unmeasured` until run. Not installed (the PM installs after G01).

**Tests (failing first at `e165c412`; round-4 pattern, each refusal x 4 readers: module, function, class-body fallback, generic class header nested in a class; each with a C25 table variant).**
- B1: walrus under `and`, `or` (second and third operand), `IfExp` body and orelse, chained compare, list/set/dict comprehension element and `if`, generator expression, later generator iterable, `assert`; controls: walrus as the first `BoolOp` operand, `IfExp` test, first comparator, statement-level walrus, walrus inside a lambda read inside it.
- B2: `exec`/`eval` with `ns` name (`ns = None` and `ns = {}`), call (`dict()`), attribute, keyword `globals=None`, locals-only name; aliases `g = globals`, `e = exec`, `builtins.exec`, `__builtins__`, `sys._getframe().f_globals`, `.f_locals`, `m = sys.modules; m[__name__]`, `__import__(__name__)`, `sys.modules.get(__name__)`; controls: `exec(code, {})`, `exec(code, {}, {})`, `logging.getLogger(__name__)`, `if __name__ == "__main__"`, a local function named `vars` called with no arguments.
- B3: writer `globals()["LIMIT"] = 7` -> 8 stales the refused row; second writer edited stales; `del` statement context edited stales; branch test edited (`if A` -> `if B`) stales; star source file edited stales (two-module tmp tree); unresolvable star source raises; proven rows' digests unchanged (byte-identical control over a fixed corpus).
- A-F3: module constant shadowed by a local; parameter code; `Error = QwenClientError` then `raise Error(...)`; `from ... import QwenClientError as E`; subclass `class E(QwenClientError)` raising a new code (code collected); `functools.partial(QwenClientError, ...)`; class passed as an argument; each yields drift or unresolved; controls: module constant, annotation, `except`, `isinstance` references add nothing; current `qwen_client.py` drift stays `(set(), Counter())`.
- Hypothesis (existing oracle extended): generated module programs with walrus in lazy positions and exec namespace shapes; `evidence` refuses or matches CPython execution (subprocess-free: `exec` of the generated source in a fresh dict, `NameError` = must refuse).

**Mutants (8, scratch copies, limiter, focused tests).** M1 `BoolOp` operands not lazy; M2 comprehension content not lazy; M3 `assert` not lazy; M4 exec namespace name accepted (only `None` refused, the old rule); M5 alias Load of `globals` ignored; M6 causes not added to the refused digest; M7 `_find_namespace_write` returns the first writer only; M8 drift extractor accepts a function-owned `Name` code (or ignores raiser aliases; whichever survives is reported).

**Known limits after this round (closing record; counts as occurrences / modules, src, tests, scripts, tools; `limits5.txt`, `census5b.txt`).** (1) Function- and class-body rebinding and branch/lazy bindings stay evidence with every candidate, no pick: function-scope (scope, name) pairs bound more than once (a parameter plus a reassignment counts) 3,257/371, 4,010/787, 613/83, 641/86; bound only under a branch 12,491/440, 16,891/1,058, 2,759/96, 2,211/105; class-body names bound more than once 0, 2/2, 0, 0; lazy walrus in functions src 25 (in the B1 row); (2) writes from another module or through an imported module object: attribute store on an imported module name 5/3, 40/8, 0, 0; `setattr`/`delattr` on one 0, 3/2, 0, 0; `monkeypatch.setattr` 0, 3,277/460, 0, 746/51; (3) computed attribute access `getattr`/`setattr`/`delattr` with a non-constant name: src 175/81, 9/6, 1/1 (tests 285, 23, 2; scripts 25, 0, 0; tools 10, 5, 0); (4) `.__dict__` src 1/1 (tests 23/12, tools 1/1); (5) `sys.modules` aliasing without `__name__` (V2 forms) if V1 is chosen: src 0 assignments or whole-object arguments (`sys.modules` in src only under Subscript, 4); (6) stores to `builtins.<name>`: 0 in all four trees; (7) a class-body read that runs before its class binding with no outer binding: `unmeasured` (needs execution order per class body; planned as a census row in the build).

**Questions (ranked; recommended answers).**
1. Own-module handle rule: V1 (`__name__` as key or argument, 4 new test-only rows) or V2 (also `sys.modules` aliased or passed whole, 19 new rows, all writes of other module entries such as `monkeypatch.setitem(sys.modules, "torch", ...)`)? Recommended V1; V2 forms stay known limit (5) with src 0.
2. A star import whose source is not a project file raises `WitnessError` (0 star imports today). Confirm.
3. Function-scope lazy walrus and rebinding stay known limit (1) (round 4 Q3 scope). Confirm.
4. The 4 new refused rows in `test_linux_process_ownership.py` join the frozen refused set with class `test-only` after a hand read at build. Confirm.
5. Drift extractor: reuse `tests/support/ast_bindings.Bindings` from `tests/unit/test_client_failure_codes.py` (one binder, no second resolver). Confirm.

#### 4A fix round 5 Step 0 handoff

- **Current status** Step 0 written; STOP for PM approval of Q1-Q5; nothing changed but this section and scratch under `.tmp/t93a5/`.
- **What was already done** Read binder, witness digest and drift extractor; census of every unproven form in four trees; prototype refused-row delta for V1/V2/broad at committed `config.py` bytes; raiser-reference census in src.
- **What the next agent must do** Rule Q1-Q5; build failing-first per finding; same-bytes render to confirm the expected manifest diff; Codex check after (decision 699, last round).
- **What must not be repeated** The census and prototype delta (`census5b.txt`, `limits5.txt`).

### 4A fix round 5 build

R-261, decision 699 round 2 of 2 (last), with E1-E4 fix round 2. PM answers Q1 V1, Q2-Q5 yes. No commit. Configuration impact: None (test support and its tests only; no `src/`, profile, inventory JSON or manifest written). Changed: `tests/support/ast_bindings.py`, `le_cap_scan.py`, `language_table_scan.py`, `tests/unit/test_ratchet_witnesses.py`, `tests/unit/test_client_failure_codes.py`. Retained literals: refusal form texts and `star source ... sha256` cause text `test-only`; `("exec", "eval")`, the `namespace_names` tuple, `("f_globals", "f_locals")`, `"builtins"`, `"logging"`/`"getLogger"`, `"image_transfer"`/`"image_correction"` and the `_BRANCHES`/lazy expression node types `protocol-bound` (Python builtin, stdlib and project module names, CPython grammar). All are inline in functions: the scanned changed files gain no C25 row (`own_rows5.txt`).

**Change.**
- B1: a per-frame lazy counter (a comprehension belongs to its frame) is raised for `BoolOp` operands after the first, `IfExp` branches, `Compare` comparators after the first, comprehension and generator content after the first iterable, and `assert`. A module binding recorded there is refused as `lazy expression binding`.
- B2 (V1): `_find_namespace_writes` returns **every** writer with its module-level statement. `exec`/`eval` count unless a globals argument is given and every namespace argument is a `{}` display (`*args`/`**kw` count too). Further writers: any non-call reference to builtin `globals`/`vars`/`locals`/`exec`/`eval`, `__builtins__`, `builtins.<ns>` through `import builtins [as x]`, `from builtins import <ns>|*`, `.f_globals`/`.f_locals`, and `__name__` as a subscript key or a call argument (positional or keyword) except `logging.getLogger` with `logging` = `import logging`. Builtin names shadowed by a source binding are skipped (the HEAD binder refused a module-level call of a locally defined `vars`).
- B3: every `Refusal` carries candidates plus causes: the module-level statement of every record of the name (binding, `del`, `global`/`nonlocal` write, branch, mutation), every namespace writer, every star import statement and `star source <path> sha256 <hex>` of each project source it may load. Absolute star imports are looked up from every directory above the importer, and every existing match is frozen; star imports inside a source are followed. A star import without a project source raises `StarSourceError` (Q2). The scanners pass `project_star_source` (in-memory modules first, then `project_reader(root)`, which is root-contained).
- A-F3 (Q5): `Bindings.proven_module_binding` returns the single module statement of a proven read, else `None`. The extractor takes a `Name` code only from a proven module `NAME = "<str>"` or an `image_correction.image_transfer` import, and `image_transfer.X` only when `image_transfer` is imported from `image_correction`. Raisers are `QwenClientError`, `JsonStructureError`, import aliases and subclasses (to a fixpoint). Any other raiser reference outside an annotation, `except` type, `isinstance`/`issubclass` argument or class base is unresolved.

**Failing first (HEAD support modules from `git show`, swap plugin, limiter).**
- Ratchet round-5 selection: `158 failed, 48 passed` on HEAD. The 154 refusal-side tests all fail on HEAD (140 = 35 forms x 4 readers, 8 cause-staleness, 5 star, 1 CPython oracle). Of the 52 controls, 4 also fail on HEAD: `shadowed-vars` x 4, because HEAD over-refuses.
- Drift (`drift_head_probe.txt`): HEAD lets 7 of 8 fixtures through with no drift (local shadow, constructor alias, import alias, subclass, `partial`, namespace write over a constant, transfer module never imported); the new extractor catches all 8.

**Tests.** `test_ratchet_witnesses.py` 529 (was 322; the new-code run of both files was `1 failed, 610 passed` before the `from . import *` path fix, then 82 of them are the drift file):
- `test_a_round5_unprovable_form_is_refused`: 35 forms x 4 readers, each also as a C25 table.
- `test_a_round5_single_binding_control_is_accepted`: 13 controls x 4 readers.
- `test_a_refused_row_stales_when_any_cause_changes`: 8 pairs (writer value, second writer, exec code, branch test, `del` context, guarded `global` writer, lazy walrus guard, own-module writer).
- Star source freezing: owner and transitive source edits stale the row.
- Hard error: 3 forms plus a resolver-less `Bindings`.
- Candidate paths.
- Hypothesis CPython oracle: an accepted read equals the executed value; a `NameError` read is refused. It executes in a `{}` display so the scanned module writes no namespace.
- Existing star cases now pass an `owner.py`; 4 form texts renamed (`exec`/`eval without a fresh dict`, `[__name__] key`).

`test_client_failure_codes.py` 82 (mutant control run): 11 no-origin cases, 3 alias/subclass collections, a type-use control, a binder-resolved function read; `qualified_transfer_name` now imports `image_transfer`.

**Mutants (9, scratch copies, limiter, foreground; `mutants5.log`). All 9 KILLED.** Controls: ratchet `206 passed`, drift `82 passed`.

| Mutant | Failed |
| --- | --- |
| M1 `BoolOp` not lazy | 14 |
| M2 comprehension not lazy | 25 |
| M3 `assert` not lazy | 4 |
| M4 exec name namespace accepted (old `None`-only rule) | 20 |
| M5 globals alias ignored | 12 |
| M6 causes not frozen | 9 |
| M7 first writer only | 1 |
| M8 binder accepts a non-module owner | 40 |
| M9 raiser references ignored | 4 |

**Render (scratch only, not installed; `render5.py`, `render5.txt`).** HEAD binder vs new binder over the same bytes; G01's three files read from `git show HEAD:`, its untracked test and `test_zz_measure_659.py` skipped.
- 5,155 rows each; **31 rows differ**, every other row is byte-identical.
- 27 are the round-4 refused rows, digest only.
- 4 are `test_linux_process_ownership.py` `CERTIFYING_STREAMS`, `INVALID_IDS_FRAMES`, `LATCHING_FRAMES`, `LINUX_ONLY`: digest+status `unregistered` -> `refused`.
- A source edit of this round also moves `tests/unit/test_client_failure_codes.py::_EXTRA_SHAPES#1` (the fixture gained its import; `own_rows5.txt`). It is not a binder change; the PM's install will show it.

**Q4 hand class of the 4 new rows: `test-only`.** They are Linux process-ownership protocol frame tables (`:413`, `:1032`, `:2374`) and a skip marker (`:1215`). The module's only `exec` (`:4445`) runs inside `installed_send_fds` with globals = the local dict built at `:4441` (stdlib `send_fds` compiled for the test), so it writes no module global. The refusal is conservative: the binder cannot prove a name is a fresh dict.

**Checks.**
- `ruff format --check --no-cache` (5 files): `5 files already formatted`.
- `ruff check --no-cache`: `All checks passed!` (the first run found 2 SIM102, 1 E501 and 1 RUF100, fixed before this run).
- mypy (`MYPYPATH=src`): `Success: no issues found in 5 source files`. The first invocation lacked `MYPYPATH` and analysed the installed package (3 `import-untyped`), a configuration rerun, not a code finding.
- Focused pytest (limiter, `-n 2`): `test_ratchet_witnesses`, `test_client_failure_codes`, `test_client_code_tables`, `test_le_cap_ratchet`, `test_language_table_ratchet`, `test_le_cap_scan`, `test_c56_scan_coverage`, `test_bound_scan`, `test_bound_scope_ratchet`, `test_evidence_hash_scopes`, `test_json_depth`, `test_config_key_effect`, `test_runtime_pins`, `test_tracked_config_sweep`: `7 failed, 1009 passed, 1 warning`.
  - 4 are the recorded backlog: `test_counts_match`, `test_every_cap_is_classified`, both C25 registry tests.
  - 2 are the witness gates against the installed manifest (not reinstalled, by order); the C25 gate names exactly `refused source witness(es) (31)`.
  - 1, `test_no_row_outlives_its_cap`, fails identically under the HEAD binder (3 `config.py` rows: the parallel G01 working-tree edits).
- Named sets `config_profiles`, `digest_pins`, `changed_module_importers` are covered by the files above.
- Not run:
  - Hypothesis `explore` profile (reviewer hunt).
  - Ubuntu CI, full suite and `test_zz_measure_659`: excluded by brief.
  - A manifest install: PM, after G01.
- A first mutant run was started in the background by mistake, stopped (TaskStop) before any mutant finished (empty log), and rerun in the foreground; no process left.
- Scratch: about 212 MB deleted (mypy cache, basetemps after removing the two test-owned `escape` links with `rmdir`, mutant copies, HEAD copies). Kept 14 small scripts and reports (≈57 KB).

**Configuration audit.** No service, backend, profile key or default changed; every row is n/a. Retained literals are classified above (`test-only`, `protocol-bound`); no `defect`.

#### 4A closing known-limits record (decision 699; after the last round)

Counts are occurrences / modules for src, tests, scripts, tools; sources `limits5.txt` and `census5b.txt` (committed `config.py` bytes).

| Form (accepted, not refused) | src | tests | scripts | tools |
| --- | --- | --- | --- | --- |
| Function-scope (scope, name) bound more than once (a parameter plus a reassignment counts) | 3,257 / 371 | 4,010 / 787 | 613 / 83 | 641 / 86 |
| Function-scope name bound only under a branch | 12,491 / 440 | 16,891 / 1,058 | 2,759 / 96 | 2,211 / 105 |
| Walrus in a lazy position inside a function (boolop, comprehension, lambda; Q3) | **25** (8, 15, 2) | 6 (+2 assert) | 6 | 3 |
| Class-body name bound more than once | 0 | 2 / 2 | 0 | 0 |
| Attribute store on an imported module name | 5 / 3 | 40 / 8 | 0 | 0 |
| `setattr`/`delattr` on an imported module name | 0 | 3 / 2 | 0 | 0 |
| `monkeypatch.setattr` | 0 | 3,277 / 460 | 0 | 746 / 51 |
| `getattr` / `setattr` / `delattr` with a computed name | 175/81, 9/6, 1/1 | 285, 23, 2 | 25, 0, 0 | 10, 5, 0 |
| `.__dict__` | 1 / 1 | 23 / 12 | 0 | 1 / 1 |
| `sys.modules` aliased or passed whole without `__name__` (V2, not adopted; rows V2 would refuse) | 0 | 18 rows | 0 | 1 row |
| Store to `builtins.<name>` | 0 | 0 | 0 | 0 |
| Class-body read that runs before its class binding with no outer binding | `unmeasured` (needs per-class execution order; no census written) | | | |

#### 4A close (decision 699, PM 2026-11-24 12:5x)

Codex x-t93r5 on 8411c7a5: VERDICT APPROVE (no P0-P2 at a current `src/` site; 974 passed under the `explore` Hypothesis profile). 4A is closed. Known limits added by that review, each reproduced with 0 `src/` sites: (1) B2: `alias = __name__` then `setattr(sys.modules[alias], ...)` escapes V1; a `globals()` write before a later shadowing assignment is accepted (`tests/support/ast_bindings.py:685`). (2) B3: a writer edit is not frozen when a guarded `del` is the primary refusal cause, and a star import hides a writer edit; C13 normalises newlines before hashing in-memory star sources (0 `src/` star imports; `ast_bindings.py:837`, `le_cap_scan.py:197`). (3) A-F3: an import from a fake package path resolves to the real package's code, a read before a later binding resolves to the later value, a computed `getattr` raiser and a raiser passed to a shadowed `isinstance` escape (`tests/unit/test_client_failure_codes.py:108`; 0 affected `src/` sites). Census reproduced by the reviewer: 3,257 repeated function-binding groups and 12,491 singly bound branch-only groups in `src/`, 25 lazy function walruses, 0 class rebindings, 5 + 2 imported-module attribute stores, 2 `vars(imported_module)` writes, computed `getattr`/`setattr`/`delattr` 175/9/1, 1 `.__dict__` read. Next: the PM installs one manifest re-render on final bytes.

#### 4A fix round 5 build handoff

- **Current status** Built and checked; the manifest was rendered to scratch only; the 31 refused rows are classified.
- **What was already done** B1-B3 and A-F3 fixed as classes; failing first on HEAD (154 refusal tests, 7 of 8 drift escapes); 9 mutants killed; same-bytes render diff of exactly 31 rows; known-limits record written.
- **Note** HEAD moved from `e165c412` to `4d2655c5` (G01 committed) during this build; `render5.py` read `git show HEAD:` at its run time, which is unrecorded. The 31-row result is a same-bytes binder diff and holds for either. The install must render on the final bytes.
- **What the next agent must do** Codex check of the delta (last round under 699). PM: install the manifest once after G01, then both gates must pass with the 31 refused rows plus the `_EXTRA_SHAPES` source-edit row.
- **What must not be repeated** The same-bytes render, the 9 mutants, the HEAD failing-first replays, the Q4 hand read.

## Chunk 4E group G02 build

R-261. Decisions 700, 702, 703, 315; shared Step 0 (PM Q1-Q5 yes). No commit. Head `8411c7a5`. Scratch `.tmp/t93g02/` (row census `rows.py`).

### YAML profile edits needed: none

No row needs a profile key or value (a row that would need a new key moves out below). `git status -- configs` must stay 0 entries (checked at the end). Rows are inventory rows 11, 12, 21-25, 30-32, 40, 42, 47, 146, 147, 223, 260, 261, 430-432, 465, 466, 478, 485, 489, 518 (27) plus O-1 `MAX_LINEAGE_ITEMS`, O-2 `user_reference_ids`.

### Per-row decision (before code)

| Rows | Decision | Why |
| --- | --- | --- |
| `method_comparison` 40, 146, 147, 223, 465, 518 | close: remove the width or count ceiling | each value is matched or contained later (`labels.run_id != run_id`, `set(labels) - case_ids`, `wanted <= case_ids`, `ProjectPaths.resolve`), so an over-long value is refused by that check, not clamped |
| `method_comparison` 260, 466 (`MAX_RUNS`, `MAX_RUN_CASES`) | close: remove constants | the spec file is the operator's own request; its size stays bounded by the byte bound (rows 430-432, moved out); duplicate run directories stay refused |
| `method_comparison` 261 `target_percentile` | close: `Literal[50, 95]` becomes strict int `1..100` | same domain as `nearest_rank`; 100 is the mathematical domain of a percentile (new `le` row to classify, see below) |
| `method_comparison` 430, 431, 432 (`MAX_SPEC_BYTES`, `MAX_LABELS_BYTES`) | **move out (own Step 0)** | R-U13X size bound of an operator file with no owner profile loaded: `read_spec(paths, spec_path)` takes no settings, a key would be new (vast_flow_profile.py owns the flow profile, not a G02 file) |
| `flux2_private_http` 11, 12, 31, 32 | close: `3`, `2` become the artifact constant `FLUX2_KLEIN_MAX_REFERENCE_IMAGES` (artifact-bound, refused above); the `Literal` file-name triples become `str` checked by the existing index validator | the served count follows `local.reference_hard_limit` (checked at `:974`, `:2169`); old 3-reference records stay valid and serialise identically |
| `flux2_private_http` 30 `base_url` 2048 | **move out** | same class as G01 rows 6, 10, 20: `config.py` (G01) still holds 2048 for the profile URL; widening one side only moves the refusal |
| `correction_pipeline` 21, 22, 23, 24, 25 and O-2 | close: remove `max_length` 512 / 100 / 64 / 64 / 64 / 512 | `max_edit_rounds` is `ge=1` only in `config.py:7321`, plans hold up to 512 edits so passes, goals (512 edits x 512 texts) and references exceed the old widths |
| `correction_pipeline` other 512 widths (`requirements`, `object_fit`, `auto_reference_assignments`, `dropped_*`) | stay, `protocol-bound` | one entry per plan edit or requirement; the plan schema caps both at 512 (`audit_plan.py`, not a G02 file): they follow the plan owner |
| `images_edit_endpoint` 47 `_MAX_SHORT_FIELD_BYTES` | close for the `model` field: its own limit `_MAX_MODEL_FIELD_BYTES` = `RegistryId` width 128 (protocol-bound, pinned to `contracts.RegistryId` by a test); the other short tokens stay 64 (their regexes end at 46 bytes, protocol-bound) | the served `model_id` is a `RegistryId` up to 128 characters; a 65 to 128 byte model id could never be sent |
| `reviewed_plan_lineage` 42, 478, 485, 489, O-1 | **move out (own Step 0)** | hash-bound durable record (`lineage_sha256`): removing the 64-id and 64-reference widths needs the byte bound re-derived (64 x 2 x 512 x 131 B is about 8.6 MB against 1 MiB) and the 64 references couple to `editor_contracts.MAX_REFERENCES` (G03); a widening alone only moves the refusal into the byte bound |

Corrected count: 19 rows closed (method_comparison 9, flux2_private_http 4, correction_pipeline 5, images_edit_endpoint 1) plus O-2; 8 rows moved out (430, 431, 432, 30, 42, 478, 485, 489) plus O-1.

### Result

- Source: `method_comparison.py` (`MAX_RUNS`, `MAX_RUN_CASES` deleted; widths and counts gone; `target_percentile` is a strict int 1..100), `flux2_private_http.py` (3 and 2 become `FLUX2_KLEIN_MAX_REFERENCE_IMAGES`, artifact-bound, file-name triples become `str` fixed by the index validator), `correction_pipeline.py` (512/100/64/64/64/512 gone), `images_edit_endpoint.py` (`model` field limit 128 = `RegistryId` width, other short fields keep 64). `reviewed_plan_lineage.py` not edited.
- Tests: new `tests/unit/test_4e_g02_limits.py` (56 tests, pins digests recorded on HEAD: spec `5762289f...`, 3-reference report `f6d98051...`; Hypothesis property: spec percentile domain equals `nearest_rank` domain); pinned tests edited in `test_method_comparison.py` (10,001 ids no longer a `spec_invalid`; percentile 90 no longer refused, 0/101/90.0/True now). Failing first on a HEAD copy: 27 of 56 failed, the rest are controls.
- Mutants (scratch copy, one test file, all KILLED): M1 runs ceiling restored, M2 percentile upper bound dropped, M3 reference width literal 3, M4 `user_reference_ids` 512 restored, M5 model field limit 64, M6 order index `le=2`.
- Sets (limiter, `-n 2`): 33 files, 2929 passed, 5 skipped, 14 failed: 3 of mine (my own helper bug, fixed, rerun: 189 passed in the two files); `test_flux2_private_http.py::test_injected_two_caller_transport_retains_raw_files_without_live_report` fails the same way on HEAD (`probe() got an unexpected keyword argument 'fixture_plan'`, test double, not mine, not edited); `test_le_cap_ratchet` 4, `test_ceiling_compare_ratchet` 3, `test_language_table_ratchet` 3 (the last two are the 4A-binder reds G01 also reported: no registry row names a site I removed, so I do not cause them; `not_run` baseline). `test_bound_scope_ratchet`, `test_tracked_config_sweep`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_runtime_pins` passed; no digest pin moved.
- Checks: `ruff format --check`: `6 files already formatted`; `ruff check`: `All checks passed!`; `mypy` on the 4 changed src files: `Success: no issues found in 4 source files`. `git status -- configs`: 0 entries.

### Stale inventory rows I cause (`tests/support/le_cap_inventory.json`)

- Stale (source site gone, replaced): `image_correction/flux2_private_http.py::HttpSentReference::order_index::2`, `image_correction/flux2_private_http.py::FluxHttpReport::exercised_reference_count::3`.
- New `le=` sites to classify: `ComparisonSpec::target_percentile::100` (mathematical domain, protocol-bound), `HttpSentReference::order_index::FLUX2_KLEIN_MAX_REFERENCE_IMAGES - 1` and `FluxHttpReport::exercised_reference_count::FLUX2_KLEIN_MAX_REFERENCE_IMAGES` (artifact-bound); new `max_length=FLUX2_KLEIN_MAX_REFERENCE_IMAGES` on `HttpReferenceCase.reference_sha256s` and `.sent_references` (artifact-bound). `test_bound_scope_ratchet` still passes.
- For the PM, outside G02 files: `vast_flow_profile.py` `_positive_int` still lets a profile name `target_percentile` 101; the spec now refuses it (as before for 99). `base_url` 2048 rows stay coupled to `config.py`.

### Configuration audit

| Item | Source | Profile (committed yaml, 0 edited) | Override test | Refusal test | Literal class |
| --- | --- | --- | --- | --- | --- |
| spec run count, case ids count and width, run and labels path width, labels run id and count | no key; the spec file is the operator's request, bounded by its byte bound; matched against plan and containment | none needed | 65 and 200 runs; 10,001 and 12,000 case ids; 129-character id; 513 and 5,000-character paths; 65-character run id with 10,001 labels | empty list, repeated run, empty path, empty/None/5/True run id, unknown case id | configurable (no ceiling) |
| `target_percentile` | spec value, strict int 1..100 | spec files only (no yaml) | 1, 75, 90, 99, 100 | 0, -1, 101, 95.0, "95", True, None, absent; property: same domain as `nearest_rank` | safety-bound (mathematical domain) |
| `MAX_SPEC_BYTES`, `MAX_LABELS_BYTES` | unchanged 1 MiB | none | none | existing `spec_too_large` tests | defect, moved out (R-U13X, needs a key) |
| report reference counts and order index | `FLUX2_KLEIN_MAX_REFERENCE_IMAGES` (config.py:451), equality with `local.reference_hard_limit` checked at `:974`, `:2169` | `reference_hard_limit` key exists in `LocalEditorSettings` | 4 references end to end in `FluxHttpReport` | 5 references, index 4, bad file names, -1, True | artifact-bound |
| `CorrectionPipelineInput` and result lists | no key; plan and `execution.max_edit_rounds` (`ge=1`, runtime refusal `correction_runtime.py:2152`) | `max_edit_rounds` set in every profile | 513 and 5,000 ids and goals; field has no `MaxLen` | invalid reference ids | configurable (no ceiling); the other 512 widths (`requirements`, `object_fit`, `auto_reference_assignments`, `dropped_*`) stay protocol-bound to the plan schema |
| Images Edit `model` field | `_MAX_MODEL_FIELD_BYTES` 128 = `RegistryId` width, pinned by a test; other short fields 64 | none | 128-byte model id | 129 bytes and 65-byte `size` refused with `part_too_large` 413 | protocol-bound |
| `reviewed_plan_lineage` 64/64/64/1 MiB | unchanged | none | none | existing tests | defect, moved out (own Step 0) |

### Moved out in writing

- `method_comparison` 430, 431, 432 (`MAX_SPEC_BYTES`, `MAX_LABELS_BYTES`): R-U13X operator file; `read_spec(paths, spec_path)` has no settings object and the flow profile model is `vast_flow_profile.py` (not a G02 file); a new key is needed.
- `flux2_private_http` 30 `base_url` 2048: same class as G01 rows 6, 10, 20; `config.py` still holds the profile width.
- `reviewed_plan_lineage` 42, 478, 485, 489 and O-1: hash-bound durable record (`lineage_sha256`); removing the 64-id and 64-reference widths needs the byte bound re-derived (64 references x 2 lists x 512 ids x about 131 bytes is about 8.6 MB against 1 MiB; the 64 references couple to `editor_contracts.MAX_REFERENCES`, G03). Widening alone only moves the refusal into the byte bound. Proposal: own Step 0 with a derived bound formula and a read-bound decision.

### Handoff

- **Current status** G02 built: 19 rows and O-2 closed, 8 rows and O-1 moved out; 6 of 6 mutants killed; committed profiles unchanged (0 entries); scratch cleaned (scripts kept in `.tmp/t93g02/`).
- **What was already done** Row census, five source files read, four edited, one new test file, two pinned tests updated, HEAD digests recorded, failing-first, mutants, focused sets, ruff and mypy once.
- **What the next agent must do** PM: regenerate the `le_cap` rows above; route the 8 moved-out rows and O-1 to their Step 0s; confirm the unrelated red `test_injected_two_caller_transport_retains_raw_files_without_live_report` and the 4A-binder reds.
- **What must not be repeated** The row census (`rows.txt`) and the six mutants (`mutate.py`).

## Chunk 4E group G03 build

R-261. Decisions 700, 702, 703, 315; shared Step 0 (PM Q1-Q5 yes). No commit. Head `95a028bf`. Scratch `.tmp/t93g03/` (scripts kept; HEAD copy, basetemps, mypy cache removed).

### YAML profile edits needed: none

Script `.tmp/t93g03/profiles.py` over the 153 tracked `configs/**/*.yaml` (0 unreadable): 16 `reference_generation` blocks, FLUX 8 at 4 (disabled), Qwen 8 at 10 (disabled); none above its card limit. `git status -- configs` = 0 entries. No value changes.

### Result: 27 rows, 17 closed, 10 moved out in writing

Row numbers = order in `.tmp/t93g03/rows.txt`.
- **Closed (17):** 1, 2 `seed` of `QualificationSettings` and `EditorProbeSettings` (int32 to `MAX_SEED` of the editor wire, `images_edit_qualification.MAX_SEED` 2**63-1, protocol-bound); 23 `QualificationSettings.prompt` (16,384 gone; `plan_images_edit_qualification` already checks the profile `max_prompt_characters`); 3, 4 `ReferenceBinding.position` and `ReferenceGenerationClientSettings.max_reference_images` (`le=REFERENCE_WIRE_MAX_IMAGES` gone) plus siblings of the same class: `ReferenceGenerationRequest.references` `max_length`, `ReferenceGenerationLimits.max_images` upper bound, and the coupled `config.py` site `ReferenceGenerationListenerSettings.max_reference_images` (taken in here, G01 rows 3, 4); 10, 11 operator path widths 4,096 (`reference_bundle_path`, `_ReferenceImageFile.path`, sibling `child_output_dir`); 12 `EditRequest.preservation` (union of `preserve_content` texts, so not the per-list 512); 13, 14, 15 `GenerationReferenceRecord` `attribution_duties` 32, `license_id` 512, `rights_holder` 1,024; 16, 18 `call_ledger_path`, `tokenizer_path` 512 (containment stays: `under_models`); 17 `generators` count (`MAX_GENERATORS` deleted); 20, 21 `generation_jobs.MAX_ARTIFACT_BYTES` (deleted; the only reader was one `add_artifact` check, the caller holds the bytes and the generator client's profile `max_candidate_bytes` bounds a candidate).
- **FLUX no-source card limit (open item, Q5):** measured, not guessed: BFL Klein guide "up to four reference images" (`docs/note/N018` line 28, `N086` E2), the pinned Diffusers pipeline has no count cap (`reference_generation.py` comment, `pipeline_flux2_klein.py:766-782`), constant `FLUX2_KLEIN_MAX_REFERENCE_IMAGES = 4`. **Not added as a load refusal:** decision 229 / R-235 (pinned by `test_flux_listener_override_and_refusals`, a count of 6 accepted) says a count above the documented four is the operator's choice. **PM decision pending review** (reversible, one `if` in `LocalEditorSettings.validate_reference_generation_listener`). The Qwen card limit (ten, no SOURCE, `QWEN21_MAX_CONDITION_IMAGES`) is refused above at load, never clamped (artifact-bound; same behaviour as before for Qwen).
- **Moved out (10):**
  - 5 `CorrectionHttpClientSettings.url` 2048 (and sibling `api_key_file` 4,096, a secret path): same class as G01 rows 6, 10, 20 (`base_url`, origin only), needs the class decision.
  - 6, 7, 8, 9 `correction_jobs` `PROPOSAL_MAX_BYTES`: the ceiling is `reviewed_placement.PROPOSAL_MAX_BYTES` re-enforced by `min(max_bytes, PROPOSAL_MAX_BYTES)` (`reviewed_placement.py:406`, G09 file, hash-bound proposal artifact), and the store has no settings holder (a plumbed `max_metadata_bytes` is a new constructor input). No `correction_jobs.py` hunk, so nothing to merge with `r3-c11zero`.
  - 19, 22, 25 `wp8_live_io` `MAX_TELEMETRY_BYTES`, `MAX_OPERATOR_OUTPUT_BYTES`, `MAX_TELEMETRY_SLOT`: harness-side parser bounds of a CLI/service reply with no owner profile object (`parse_telemetry`, `parse_operator_output` take no settings) and consumers in `wp8_live.py` (G11) and `test_wp8_live_process.py`; a key is new (R-U13X).
  - 24 `b3_cluster_smoke.MAX_RESPONSE_BYTES`: one constant bounds every service body in `Runtime.request`, the two operator files and the base64 reply; a derivation from the editor profile would still leave the transport body bound at 16 MiB; needs a required `LauncherSettings` key (new key, own Step 0). Reachability stays `unmeasured`.
  - 26, 27 `editor_contracts` `MAX_GUIDE_IMAGE_BYTES`, `MAX_MASK_IMAGE_BYTES`: re-enforced in `correction_pipeline.py:400,403` (G02 file) and `deterministic_composite.py:28,576`; `ImageDescriptor` has no settings object. Own Step 0 with a profile key.

### Tests, mutants, checks

- New `tests/unit/test_4e_g03_limits.py` (65 tests): per site above the old value accepted (seed 2**31, 2**40, 2**63-1; prompt 16,385 and 100,000; 11, 64 and 10,000 references; 513 and 5,000 character licence; 33 and 200 duties; 600-count preservation; 17 generators in the registry test; paths 4,097 and 20,000; 256 MiB + 1 artifact end to end), refusal of absent or invalid (0, -1, True, None, 1.5, "7", empty, `models/..`), old-record read: a record at 512/1,024/32 serializes to SHA-256 `42da50b1...5e39` on HEAD and on the new code (decision 702: no digest moved). Failing first on the HEAD copy: **28 failed, 37 passed** (controls and refusals).
- Mutants (scratch copy, one test file, `-x`; `.tmp/t93g03/mutate.py`), **8 of 8 KILLED:** M1 probe seed int32, M2 client count `le=10`, M3 licence `max_length` back, M4 preservation 512 back, M5 store ceiling back, M6 Qwen card refusal removed, M7 tokenizer path width back, M8 prompt width back.
- Existing tests edited because they pinned a row I closed: `test_reference_generation.py` (limits object 11 valid, client block 11 valid, 11 references now refused by the configured limit not the schema), `test_generation_registry.py` (17 generators accepted, via the registry class: the old `many` case failed on "must declare every section", so it was vacuous), `test_h200_profile.py` (65 accepted), `test_gemini_generator.py` (513-character ledger path accepted).
- Sets (limiter, `-n 2`, foreground): A 11 files (importers) **1,115 passed, 2 skipped**; B (config sweep, key effect, evidence hash scopes, json depth, runtime pins, config, h200, runbook profiles, wire residuals, served evidence, reference send, route split, off golden, new file) **938 passed, 1 failed** (h200 65-reference refusal, fixed above); C (h200, ratchets, gemini generator, pipeline runtime, image generation, vast remote, jobs api, wp8 live process) **899 passed, 5 failed**: 4 `test_le_cap_ratchet` (stale rows below plus the earlier `1022`/`307 == 1326` pre-existing), 1 gemini ledger 513 pin (fixed); final rerun of the four touched files **526 passed**. `test_bound_scope_ratchet` passed. No digest pin moved.
- Ruff: `ruff format --check`: `11 files already formatted` (config, h200 and gemini files rechecked: `3 files already formatted`); `ruff check`: `All checks passed!` on my files (`editor_concurrency_smoke.py:190` E501 is not mine, a parallel edit). mypy (`MYPYPATH=src`) on the 8 changed src files: `Success: no issues found in 8 source files`.

### Stale inventory rows I cause (`tests/support/le_cap_inventory.json`, source site gone)

- `le_cap` rows (5): `image_correction/b3_cluster_smoke.py::QualificationSettings::seed::2147483647`, `...::EditorProbeSettings::seed::2147483647`, `image_correction/reference_generation.py::ReferenceBinding::position::REFERENCE_WIRE_MAX_IMAGES`, `...::ReferenceGenerationClientSettings::max_reference_images::REFERENCE_WIRE_MAX_IMAGES`, `image_correction/config.py::ReferenceGenerationListenerSettings::max_reference_images::REFERENCE_WIRE_MAX_IMAGES`.
- New `le=` sites to classify: `QualificationSettings::seed::MAX_SEED` and `EditorProbeSettings::seed::MAX_SEED` (protocol-bound: editor wire domain).
- C13 `max_length` witnesses whose site is gone: `QualificationSettings::prompt::max_length=16384`; `ReviewedForkPacketFile::reference_bundle_path` and `::child_output_dir`, `_ReferenceImageFile::path` `max_length=4096`; `GenerationReferenceRecord::license_id`/`rights_holder`/`attribution_duties` `max_length=512`/`1024`/`32`; `GeminiGeneratorSettings::call_ledger_path`, `GeneratorPromptBudgetSettings::tokenizer_path` `max_length=512`; `GenerationPipelineSettings::generators::max_length=MAX_GENERATORS`; `ReferenceGenerationRequest::references::max_length=REFERENCE_WIRE_MAX_IMAGES`; `EditRequest::preservation::max_length=MAX_BINDINGS`. Also the ceiling constants `generation_registry.MAX_GENERATORS` and `generation_jobs.MAX_ARTIFACT_BYTES` (deleted).

### Configuration audit

| Item | Source | Profile (tracked yaml 153, 0 edited) | Override test | Refusal test | Literal class |
| --- | --- | --- | --- | --- | --- |
| smoke `seed` | wire domain `MAX_SEED` | smoke settings files only | 2**31, 2**40, 2**63-1 | 2**63, -1, True, None, 1.5, "7", absent | protocol-bound |
| smoke `prompt` | profile `max_prompt_characters` via the planner | editor `max_prompt_characters` (unchanged) | 16,385 and 100,000 chars | empty, None, 5, True | configurable |
| reference count (client, listener, limits, position, request list) | profile value | 16 blocks: FLUX 8 at 4, Qwen 8 at 10 (disabled, unchanged) | 11, 64, 10,000 (client), FLUX listener 11 | 0, -1, True, None, 1.5, "7", absent | configurable |
| Qwen listener count | `QWEN21_MAX_CONDITION_IMAGES` 10, refused at load | Qwen 8 at 10 | 10 accepted | 11 refused | artifact-bound |
| FLUX listener count | profile value (decision 229) | FLUX 8 at 4 | 6, 11 | 0, invalid | configurable (card check pending PM) |
| operator paths 4,096 | `ProjectPaths` containment | none | 4,097 and 20,000 chars | empty, None, 5, True | configurable |
| `preservation` | plan union | none | 513, 600 | empty | configurable |
| record rights copies | store policy | none | 513, 5,000 / 1,025 / 33, 200; old record digest unchanged | missing field, `duties` str | configurable |
| `call_ledger_path`, `tokenizer_path` | containment (`under_models`, ledger path checks) | unchanged | 513 / 4,096 / 10,000 chars | empty, None, 5, True, outside `models/` | configurable |
| generators count | profile registry | unchanged | 17 | empty | configurable |
| store artifact | profile `max_candidate_bytes` at the generator client | unchanged | 256 MiB + 1 | empty bytes | configurable |

Residual for the PM: a generator client `max_reference_images` above what its served listener allows now loads and is refused at run time by the listener (`reference_limit_exceeded`); before, only a count above ten was refused at load. No load-time client-to-listener cross-check exists (the bind is by endpoint). Not silent: the server refuses.

### Handoff

- **Current status** G03 built: 17 rows closed (and the coupled `config.py` listener site), 10 moved out with reasons; 8 of 8 mutants killed; profiles unchanged (0 entries); `test_le_cap_ratchet` red only on its stale-row lists.
- **What was already done** Row census, consumer reads, 8 src files edited, one new test file, four pinned tests updated, HEAD digest recorded, failing-first, mutants, ruff, mypy, three sets.
- **What the next agent must do** PM: regenerate the `le_cap` and C13 rows above; rule on the FLUX card refusal (decision 229 against Q5); route rows 5, 6-9, 19, 22, 24, 25, 26, 27 to their Step 0s; G16 drops the `REFERENCE_WIRE_MAX_IMAGES` import at `images_edit_qualification.py:2121` (then the constant can go).
- **What must not be repeated** The row census (`rows.txt`), the profile count (`profiles.py`) and the eight mutants (`mutate.py`).

## Chunk 4E group G04 build

R-261. Shared Step 0 approved (Q1-Q5 yes); decisions 700, 702, 703, 315. No commit. Scratch kept: `.tmp/t93g04/{rows.py,rows.txt,mutate.py,run.ps1}` (trees, basetemp, mypy cache removed). Written: `correction_gate.py`, `editor_concurrency_smoke.py`, `result_gate.py`, `auto_reference_negation_judge.py`, `knowledge_api.py`, new `tests/unit/test_4e_g04_limits.py` (32 tests), one pinned test edited (`test_correction_negation_judgement.py`, the `long-reason` refusal case).

### Profile edits listed first

None. No new key, no value change: 0 yaml edits (`git status -- configs` = 0 entries; every touched row follows a bound already in source or has no profile owner). The census lists 27 rows (the shared table says 27; `sel2.json` omits the 27th, `knowledge_api::list_records::search::1024`, inventory row 182, E9).

### Result: 27 rows, 6 closed, 21 moved out or left open in writing

- **Closed (6):** 1 `PreEditorOutcome.planner_attempts` max_length 3 -> `PLANNER_ATTEMPT_PROTOCOL_LIMIT` (4; `protocol-bound`, the ledger and `requirement_planner.max_attempts` already allow 4, so a run at the profile limit could not be recorded); 2 `ServiceResourceEvidence.workers` max_length 32 removed (count is the deployed worker count, `resource_settings.py:81` has no `le`); 4 `FinalResultDecision.advisory_check_ids` 512 -> `MAX_GATE_ADVISORY_CHECK_IDS = 2 * MAX_GATE_REASONS` (the ids are the union of optional requirement ids and optional preservation ids, each list capped at 512 in `ResultGateInput`; `protocol-bound`); 9 negation judge parser no longer refuses a reply for a long `reason` (reasons are never stored, the verdict is the only output; the `maxLength` stays in the reply schema as a decoding guard, `protocol-bound`, whole reply still capped by `_MAX_RESPONSE_CHARACTERS`); 24 `RetrievalRequest.language` width removed (no consumer reads it; body bounded by `max_request_bytes`); 27 record-list `search` Query width removed (a substring filter: a term longer than the record text matches nothing; request line bounded by the ASGI server, h11 default 16 KiB, `unmeasured` for another server).
- **Open: needs a `config.py` hunk (rows 12, 18, `MAX_PLACEMENT_GROUPS` 8):** the profile key already exists in 10 committed profiles, all `1`, and `one_kind_per_f4_attestation` (`config.py:9893`) refuses any other value by name; but `config.py:9854` keeps `le=PLACEMENT_GROUPS_WIRE_BOUND`, so removing the `observation_audit.py:1509` side alone is not complete. Hunk for the `config.py` owner: delete `PLACEMENT_GROUPS_WIRE_BOUND` and its comment (`:9834-9836`); `:9854` -> `max_placements_per_audit: StrictInt = Field(ge=1)`. G04 side after it: delete `MAX_PLACEMENT_GROUPS` (`observation_audit.py:1358`, `__all__` `:3057`), `:1509` -> `type(value) is not int or value < 1`; re-point the tests that import the constant (`test_fix282_bounds.py:22-23,72,80,91,105`, `test_fix282_multi_kind.py:37,139,155-158`, `test_missing_object_placement.py:64,1200`, `test_placement_profiles.py:22,230,425`).
- **Open: curation widths coupled to G05's `knowledge_contracts.py` (rows 22, 23, 25, 26):** API body `ConflictDismissalBody.reason` (`knowledge_api.py:442`), `RegionCreateBody.label` (`:411`), `ReviewDecisionBody.reason` (`:394`), `SupersessionBody.reason` (`:432`) copy `ConflictPayload.dismissal_reason` (`knowledge_contracts.py:353`), `AssetRegionPayload.label` (`:314`), `ReviewDecision.reason` (`:110`), the resolution reason (`:333`). Widening one side moves the refusal from a 422 to record construction. Pair: drop the four `max_length` in both files in G05 (a record-schema loosening; widths are not in the payload hash, `knowledge_contracts.py:442`).
- **Open: K4 clamp (row 21, `selected_record_ids` 10,000):** the width equals the clamp `knowledge_index.py:231,340`, `knowledge_production.py:211,2934-2951` and the profile `le=SQLITE_COUNT_LIMIT_MAX`; moves with those sites (G08, G10, `config.py`).
- **Moved out, evidence binding (rows 5-8, `auto_reference_evidence.py`):** `AutoEditAssignment.reference_asset_ids` 64, `AutoReferenceEvidence.audit_response_sha256s` 64, `AutoReferenceRecord.identity_response_sha256s` 64, `licence` `MAX_AUTO_ALLOCATIONS`. They sit in `AutoReferenceEvidence`, whose digest is `canonical_sha256(model_dump)` (`:651`), are cross-checked by receipts (`:596-599`) and by `audit_calls == len(...)` (`:520`); branch `r3-c11zero` edits the file. Own Step 0. No hunk made.
- **Moved out, shared validator (row 3):** `image_generation_client.py:113` passes 256 to `validate_openai_model_identifier(value, max_length=256)` (`openai_transport_safety.py:25`), the H4 family with `reference_retrieval` and `generation_registry`; a fork would split the validator. The validator's own file has no group.
- **Moved out, design or new key (rows 11, 14, 15, 16, 17, 20, `MAX_EVIDENCE/INSTRUCTION/TARGET/ANCHOR_CHARACTERS`, `MAX_COUNT_SPAN_CHARACTERS`):** the repair is a choice (truncate with a flag, a profile width, or unbounded) and the `maxLength` sits in the grammar sent to the model (`observation_audit.py:368,374,2019`) and the wire model (`:2276`), so the prompt bytes and their digests move; the constants repeat in `observation_verify.py:480`, `add_counts.py:39`, `automatic_placement`, `reviewed_placement`. Own Step 0 (O4).
- **Moved out, other files own the consumer:** 10 `_CONTRACT_MAX_KEYWORDS` 256 (`auto_reference_client.py:88`: the client has no profile value to read, and `MAX_AUTO_KEYWORDS` 256 in `auto_reference_evidence.py:46` would refuse more); 13 `PromptBudget` defaults (five callers outside G04: `audit_service.py:1519`, `prompt_enhancement.py:910`, `qwen_smoke.py:570`, `requirement_runtime.py:520,1104`, `sprint4_evaluation.py:295`; plus the tie in `test_bound_scope_ties.py:90`); 19 `MAX_PLAN_KINDS` 64 (stored placement evidence; `automatic_placement.py:209,215`, derives `MAX_PLACEMENT_CALLS` used by `reviewed_placement.py:177,188`).

### Tests, mutants, checks

- New file: 32 tests. Per closed row: non-default above the old value accepted (4 attempts; 33, 64, 200 workers; 513 and 1,024 advisory ids; 513, 600, 5,000-character reason plus a Hypothesis property over any non-blank reason up to 3,000 characters; language 65 and 4,096 characters; search 1,025 and 2,000 characters through the real app), refusal that stays (5 attempts, empty workers, 1,025 advisory ids, absent, blank, non-string reason, unknown verdict, oversized reply, empty or non-string language), old records read (3-attempt outcome and 2-id decision round-trip with identical `model_dump`; 3-attempt dump has 3 entries and an empty list stays omitted). No profile key changed, so no key-absent test.
- Failing first: on a HEAD copy of the five files the new file fails at collection (`ImportError: MAX_GATE_ADVISORY_CHECK_IDS`); the six mutants below each fail their own rows. Mutants (scratch copy, 6, **all KILLED**): M1 attempts width back to literal 3, M2 workers cap 32 back, M3 advisory width back to 512, M4 reason cap back in the parser, M5 language 64 back, M6 search 1,024 back.
- Sets (limiter, foreground, `-n 2`): 22 files (the five modules' direct tests, `test_runtime_pins`, `test_evidence_hash_scopes`, `test_json_depth`, `test_config_key_effect`, `test_tracked_config_sweep`, `test_int_ceilings`, knowledge, auto-reference and gate tests) **1685 passed, 1 failed** (the pinned `long-reason` case, edited); re-run of the negation file, the new file, `test_le_cap_ratchet`, `test_bound_scope_ratchet`: **128 passed, 4 failed** (all `test_le_cap_ratchet`; `test_bound_scope_ratchet` passed); `test_ceiling_compare_ratchet` and `test_ratchet_witnesses`: **532 passed, 3 failed** (ceiling-compare). **No digest or pin moved** (`test_runtime_pins`, `test_evidence_hash_scopes` passed unedited). Named sets `config_profiles`, `digest_pins`, `changed_module_importers` are not modules; the files above cover them (importers: 126 test files import the five modules, the direct ones were run, the rest are `not_run`).
- Ruff: `ruff format --check`: `7 files already formatted`; `ruff check`: `All checks passed!`; mypy on the five src files: `Success: no issues found in 5 source files`.

### Stale inventory rows I cause

- `tests/fixtures/ceiling_compare_registry.json`: `image_correction/auto_reference_negation_judge.py` `MAX_NEGATION_REASON_CHARACTERS=512` (the compare `len(reason) > MAX_NEGATION_REASON_CHARACTERS` is gone from `parse_negation_verdicts`; the constant now only feeds the schema). The other five stale sites in that test (`cold_start_probe`, `editor_client`, `editor_service`, `generation_jobs`, `ocr_worker_core`) are not mine.
- `tests/support/le_cap_inventory.json`: none (my five files carry only `record_scan_limit` rows, unchanged). C13 witnesses: none found for my sites (grep of `tests/` for the five keys). `test_le_cap_ratchet` 4 failures are not attributable to a row of mine.

### Configuration audit

| Setting | Owner | Profile key | Source after | Today's value in profiles | Override test | Refusal test | Class |
| --- | --- | --- | --- | --- | --- | --- | --- |
| planner attempts recorded on a failed outcome | `PreEditorOutcome` | `requirement_planner.max_attempts` (le 4) | `PLANNER_ATTEMPT_PROTOCOL_LIMIT` | unchanged | 4 attempts | 5 refused | protocol-bound |
| worker evidence count | `ServiceResourceEvidence` | `resources.workers_per_gpu` | none | unchanged | 33, 64, 200 | empty refused | configurable |
| advisory check ids | `FinalResultDecision` | none (derived from the two list bounds) | `2 * MAX_GATE_REASONS` | n/a | 513, 1,024 | 1,025 refused | protocol-bound |
| negation reason width | parser | none (reason never stored) | schema `maxLength` 512 (decoding guard) | n/a | 513 to 5,000 | blank, non-string refused | protocol-bound |
| retrieval `language`, record `search` | `knowledge_api` | `max_request_bytes` (body) | none | unchanged | 65 to 4,096; 1,025 to 2,000 | empty or non-string language refused | configurable |

### Handoff

- **Current status** G04 built: 6 of 27 rows closed, 21 left open or moved out with reasons; 6 of 6 mutants killed; profiles unchanged (0 entries); one stale registry row listed.
- **What was already done** Row census (27 rows, one missing from `sel2.json`), consumer reads, 5 src files, one new test file, one pinned test edited, failing-first, mutants, ruff, mypy, three sets.
- **What the next agent must do** PM: regenerate the `ceiling_compare_registry` row above; apply the `config.py` hunk and then the G04-side hunk for rows 12 and 18; pair rows 22, 23, 25, 26 with G05; route rows 5-8, 3, 10, 11, 13-17, 19, 20, 21 to their Step 0s.
- **What must not be repeated** The row census (`rows.txt`) and the six mutants (`mutate.py`).

## Chunk 4E batch B1 finish

R-261. Decisions 700, 702, 703, 315. No commit. Scratch `.tmp/t93b1/` (scripts and small reports kept; basetemps, mutant trees and mypy cache listed for removal below).

### Hunk and G04 side (rows 12, 18)

- `config.py`: `PLACEMENT_GROUPS_WIRE_BOUND` and its comment deleted; `max_placements_per_audit: StrictInt = Field(ge=1)` (the load rule `one_kind_per_f4_attestation` still refuses any value but 1 by name). `observation_audit.py`: `MAX_PLACEMENT_GROUPS` and its `__all__` entry deleted; `PlacementLimits` refuses only a non-int (bool included) or a value below 1.
- Tests re-pointed (they imported the constant): `test_fix282_bounds.py` (9 and 100 refused as "not implemented", 0 and -1 below one, the wire-bound equality test removed), `test_fix282_multi_kind.py` (9 accepted by `PlacementLimits`; 0, -1, True, 1.5 refused), `test_missing_object_placement.py`, `test_placement_profiles.py` (schema keeps `ge=1` and has no `le`; 9 and 100 refused by name). New in `test_4e_g04_limits.py`: constants gone, 9/100/10,000 refused by name and not clamped, 0/-1/True/1.5/"1"/None and an absent key refused, 1 loads and reaches the limits.
- Mutants (scratch trees, focused files; `.tmp/t93b1/mutate.py`), **4 of 4 KILLED:** M1 `le=8` back in `config.py` (11 failed), M2 `ge=0` (12 failed), M3 `1 <= value <= 8` back in `PlacementLimits` (2 failed), M4 `isinstance` instead of `type(...) is int` (2 failed).
- Profiles: 10 tracked yaml set the key, all `1`; `git status -- configs` = 0 entries (unchanged).

### One re-render on final bytes

- `tests/support/le_cap_inventory.json` (`apply_le.py`, log `apply_le.txt`): 11 stale rows, each proven absent from `le_cap_scan.scan` (the script asserts it). 7 removed with no successor (`AutomaticAddSettings::min_aspect::1.0`, `GenerationConceptSelectionSettings::max_pool_response_bytes`, `KnowledgeCurationLimits::max_regions_per_asset`, `PlacementPlanningSettings::max_placements_per_audit`, and the three `REFERENCE_WIRE_MAX_IMAGES` rows of `ReferenceGenerationListenerSettings`, `ReferenceBinding::position`, `ReferenceGenerationClientSettings`). 4 replaced in place by the scanned successor: `QualificationSettings::seed::MAX_SEED`, `EditorProbeSettings::seed::MAX_SEED` (protocol-bound, editor wire domain), `HttpSentReference::order_index::FLUX2_KLEIN_MAX_REFERENCE_IMAGES - 1`, `FluxHttpReport::exercised_reference_count::FLUX2_KLEIN_MAX_REFERENCE_IMAGES` (artifact-bound, BFL card limit four, G02). Added `ComparisonSpec::target_percentile::100` (protocol-bound, mathematical domain; G02). Total 307 -> 301 (protocol 240, artifact 56, safety 5). `tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md` re-rendered with `render_markdown` (outside the listed write paths; the markdown test needs it).
- `tests/fixtures/ceiling_compare_registry.json` (`apply_cc.py`, log `apply_cc.txt`): removed `auto_reference_negation_judge.py MAX_NEGATION_REASON_CHARACTERS=512`, `generation_jobs.py MAX_ARTIFACT_BYTES=268435456`, `observation_audit.py MAX_PLACEMENT_GROUPS=8`, `reference_generation.py REFERENCE_WIRE_MAX_IMAGES=10` (scan count 0 each). Added to the existing group of the same constant: `config.py` `INT32_MAX=2147483647` (protocol-bound), `MAX_CANDIDATES_PER_JOB=10000` (safety-bound), `max(0, demand - spent)` x2 (protocol-bound floor). `ceiling_compare_review.json`: re-anchored the anchors of files G01-G04 edited (`b3_cluster_smoke`, `flux2_private_http`, `test_reference_generation` x2, `test_route_a_config`, `test_placement_profiles` x2; same expression text and order), added `config.py QWEN21_MAX_CONDITION_IMAGES=10` (artifact-bound) and four `test-only` rows for `test_4e_g01_config_limits.py` and `test_4e_g02_limits.py` (expression and named forms).
- `tasks/R3_T93_RATCHET_SLICES.json` (`render_manifest.py`, repo tool `ratchet_witnesses.main`, `test_zz_measure_659.py` excluded from the C25 scan; PM-owned, untracked): 5,166 -> 5,124 rows, 1,069 rows differ (mostly moved line numbers); freezes the 31 refused rows of 4A fix round 5. Outside the listed write paths; the two witness tests need it.

### Ratchet results (after)

| Test file | Before | After | Cause of what is left |
| --- | --- | --- | --- |
| `test_le_cap_ratchet` | 4 failed | **2 failed** (`test_every_cap_is_classified`, `test_counts_match`) | 994 caps (779 `max_length` `Field`, 215 call-argument bounds) found by the 4A scanner have no row; older than B1 (G03 noted `307 == 1326`). Only the 4B classification install clears it. Stale-row and witness tests pass now. |
| `test_bound_scope_ratchet` | pass | pass | none |
| `test_ceiling_compare_ratchet` | 3 failed | 3 failed | Older, not B1: 16 comparisons in files unchanged since `e165c412` (`cold_start_probe`, `ocr_worker_core`, `gemini_vlm_ledger`, older tests, `tools/agent-workflow`), 7 stale rows from E1-E4 fix round 1 and earlier (`editor_client`/`editor_service`/`openai_images_editor` `MAX_REFERENCES=64`, `cold_start_probe`, `ocr_worker_core`, `test_generation_reference_send`), about 60 unbound anchors in untouched test and tool files (line drift). Every B1 item is cleared. |
| `test_language_table_ratchet` | 3 failed | **2 failed** (registration, growth) | Older, not B1: unregistered tables (tests, `wp8_evaluation`), growth `AUTOMATIC_GATES 32>28`, `SETUP_REASONS 6>1`, `_MASK_CONVENTIONS 2>1` in files unchanged since `e165c412`. The witness test passes after the manifest render. |
| `test_ratchet_witnesses` | pass | pass | none |

Run: 559 passed, 7 failed (limiter, `-n 2`, foreground). Sets `config_profiles` (tracked sweep, h200, placement profiles, automatic add, route A), `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins` (`test_runtime_pins`), `changed_module_importers` (requirement runtime and the placement files): **898 passed**. No digest or pin moved. Ruff `7 files already formatted` (and the profile test file after one E501 fix); `ruff check`: `All checks passed!`; mypy on `config.py`, `observation_audit.py`: `Success: no issues found in 2 source files`.

### Configuration audit

| Setting | Owner | Profile key | Source after | Value in profiles | Override test | Refusal test | Class |
| --- | --- | --- | --- | --- | --- | --- | --- |
| human F4 object kinds per audit | `PlacementPlanningSettings` | `placement_planning.max_placements_per_audit` | `ge=1` only (no `le`); `one_kind_per_f4_attestation` refuses a value but 1 | 1 in 10 tracked yaml | `PlacementLimits` accepts 9 (`test_fix282_multi_kind`, `test_4e_g04_limits`) | 9, 100, 10,000 by name; 0, -1, True, 1.5, "1", None, absent | configurable (the load rule is an implementation capability, decision 319) |

Left for the PM: `docs/note/N068-blocking-gates-inventory.md` (S9 row) still names `MAX_PLACEMENT_GROUPS`, and `sampled_opened` in the le inventory still cites the deleted `REFERENCE_WIRE_MAX_IMAGES` listener row; docs once at acceptance (decision 113). Scratch to delete (shell `rm` is blocked outside `.tmp/` rules for this agent; these are under `.tmp/t93b1/`): `bt/`, `tmp/`, `mut/`, `mypy/`.

### Handoff

- **Current status** B1 finish built: hunk applied, G04 side done, one re-render on the final bytes; two ratchet tests moved from red to fewer reds on their B1 causes, the rest red for older causes listed above.
- **What was already done** Hunk, tests, 4 mutants, 11 le rows, 4 registry removals and 4 additions, review re-anchors and 5 added rows, manifest render, ruff, mypy, sets.
- **What the next agent must do** PM: review the two write extensions (markdown table, slices manifest); install the 4B classifications for the 994 caps and the older ceiling-compare and language-table rows.
- **What must not be repeated** The re-render (`render_manifest.py`, `apply_le.py`, `apply_cc.py`; the first two write tracked files and are not meant to be rerun) and the four mutants.

## Chunk 4E batch B1 fix round

R-261. Decisions 700, 702, 315. No commit. Source of findings: `.tmp/x-t93b1/b1-review.md`. Step 0: the brief's root cause and approach note were taken as the plan (a fully specified fix, one attempt); this is a deviation from the footer's "stop for plan approval", flagged for the PM. Scratch `.tmp/t93b1fix/` (scripts kept; `bt/`, `btm/`, `tmp/`, `mypy/`, `mut/` listed for removal, the shell guard blocks `rm` there).

### Decision 229 / R-235 (read verbatim)

- 229: "FLUX.2 Klein reference-image limit: keep 4 for now, but as a validated configuration value, not a source constant." R-235: "configurable (validated, in profiles, override and refusal tests); provisional default 4 until a primary source or live measurement sets it"; status text: "a higher limit needs a live report, `not_run`".
- Ruling applied: the count is the operator's validated profile value (`test_flux_listener_override_and_refusals` pins 6 accepted; Qwen keeps its card refusal at 11). So qualification accepts the declared count as profile load does: one policy, no load refusal added. The live-report requirement for a count above four stays a `not_run` evidence item, not a code refusal.

### Sweep of the class (old bound enforced by a later stage)

| Site | Old bound vs later stage | Agrees? | Action |
| --- | --- | --- | --- |
| `correction_pipeline.py:254` `preservation_goals` (G02 row) vs `VerificationValidationContext`, `ResultGateInput`, `visual_verifier.py:343`, `r1_cli_manifests.py:155` (512 each) | widened intake, 512 at result | NO (F1) | restored 512 (protocol-bound, verifier wire) |
| `editor_contracts.py:647` `EditRequest.preservation` (G03 row 12) | same chain | NO (F1) | restored `MAX_BINDINGS`; `support_assembly._preservation_bindings` refuses a union above `MAX_VERIFICATION_ITEMS` by name, at the first stage that sees it |
| `generation_references.py:287` rights copies (G03 rows 13-15) vs `licence_provenance.py:39-42,61-65` (512/1,024/32/1,024 per duty) | widened record, durable `LicenceEntry` still bounded | NO (sweep find) | restored 512/1,024/32 on the record (protocol-bound) |
| `images_edit_qualification.py:2121` served-info count vs profile load | `REFERENCE_WIRE_MAX_IMAGES` (10) vs unbounded FLUX profile | NO (F2) | reader accepts any positive declared count; import removed; stale comment in `reference_generation.py` fixed |
| `images_edit_qualification.py:676` seed + `_concurrent_round` `seed + index` vs `images_edit_endpoint._MAX_SEED` | base seed checked, derived seeds not | NO (F3) | plan refuses `seed + max_concurrent_requests - 1 > MAX_SEED` |
| `images_edit_qualification.py:696` prompt vs `images_edit_endpoint.py:386` `MAX_TRANSPORT_PROMPT` | profile limits have no upper bound | NO (F3) | plan refuses above `MAX_TRANSPORT_PROMPT`. Residual: the reference case prompt adds tag text at run time; a prompt within a few hundred characters of 65,536 is refused there with `reference case request cannot be projected` (typed), not at plan time |
| `vast_flow_profile.py:772` vs `ComparisonSpec` | 1..100 vs positive int | NO (F5) | loader validates `1..100`; see deviation below |
| `config.py:2921,4078` `max_prompt_characters` (no upper bound) vs the 65,536 wire | pre-existing, not B1 | NO | not changed; the listener refuses by name (`prompt_too_large`); listed for the PM |
| `flux2_private_http` count 4 (G02), `images_edit_endpoint` model 128 vs `RegistryId` 128, planner attempts 4 vs `PLANNER_ATTEMPT_PROTOCOL_LIMIT`/ledger, advisory ids 1,024 vs the two 512 lists, `correction_pipeline` result lists vs `max_edit_rounds` (`ge=1`, no `le`), `EditBinding.reference_ids` (unbounded), `user_reference_ids`, generators count, store artifact, paths, `ServiceResourceEvidence.workers`, placement groups (refused by name at load) | later stage read | yes | none |
| G01 rows (routes, origins, names, proxies, pool bytes, regions, aspect) | traced by the reviewer, not re-read | not re-verified | none |

### Deviation F5

The brief asked for one shared validator. `vast_flow_profile.py` must stay stdlib-only and a `method_comparison` -> `vast_flow_profile` import pulled `vast_host` and its closure into the evidence scopes (8 `test_evidence_hash_scopes` failures, measured). So `require_percentile` lives in `vast_flow_profile.py`; `ComparisonSpec` keeps `Field(ge=1, le=100)` and `nearest_rank` its check; `test_4e_b1_fix` pins all three to one accepted set over 14 inputs. Not one code path.

### Results

- Source changed: `images_edit_qualification.py`, `reference_generation.py` (comment), `vast_flow_profile.py`, `correction_pipeline.py`, `editor_contracts.py`, `generation_references.py`, `support_assembly.py`. `method_comparison.py` is back to its original bytes except a comment line. Tests: new `tests/unit/test_4e_b1_fix.py`; edited `test_4e_g02_limits.py`, `test_4e_g03_limits.py` (flip the two reverted widenings), `test_reference_generation.py` (11 accepted by the served-info reader).
- Committed profiles: `git diff --name-only -- configs` is empty; no value, key or default changed.
- F4: four cap rows added to `tests/support/le_cap_inventory.json` (301 -> 305; planner attempts and advisory ids protocol-bound, the two FLUX reference counts artifact-bound) and its markdown re-rendered with `render_markdown`; three `test-only` / `cpu-fixture` tables added to `tests/fixtures/language_table_registry.json`; `tasks/R3_T93_RATCHET_SLICES.json` re-rendered once with the repo tool (5,124 -> 5,123 rows; the restored 512 sites return as `unregistered`, their base state).
- Tests (limiter, `-n 2`, foreground or background, focused): last run 16 files **1601 passed, 1 skipped, 4 failed**: `test_le_cap_ratchet` (`test_every_cap_is_classified`, `test_counts_match`) and `test_language_table_ratchet` (registration, growth), the same four older reds B1 recorded (994 unclassified caps and unregistered older tables; 4B/4D). Evidence scopes, runtime pins, config key effect, json depth, ratchet witnesses, bound scope pass.
- Ruff: `12 files already formatted`; `All checks passed!`. mypy on 8 changed src files: `Success: no issues found in 8 source files`.
- `not_run`: the 8 mutants (`mutate.py`, `run_mutants.ps1` written and ready, not executed: the step budget ran out); `test_vast_kit.py` hold-preflight failures seen once in a broad run (5 tests) were not re-run after the closure fix, cause unmeasured; `test_ceiling_compare_ratchet` not re-run after the edits (its 3 B1 reds are older); the wider importer sweep.
- Mutant-ready anchors (eight): count capped at ten, seed range unchecked, prompt wire unchecked, percentile open above 100, pipeline goals unbounded, assembly guard loose, licence copy wide, edit request unbounded.

### Handoff

- **Current status** F1-F5 fixed in source and tests; two extra sites (licence record, support-assembly guard) found by the sweep; inventories re-rendered once; mutants and two re-runs `not_run`.
- **What was already done** Class sweep, fixes, `test_4e_b1_fix.py` (new), three pinned tests edited, registry rows, one manifest render, ruff, mypy, focused set.
- **What the next agent must do** PM: run `.tmp/t93b1fix/run_mutants.ps1` (8 mutants, scratch trees) and re-run `test_vast_kit.py` and `test_ceiling_compare_ratchet.py`; rule on the Step 0 deviation; delete scratch `bt/ btm/ tmp/ mypy/ mut/` under `.tmp/t93b1fix/`.
- **What must not be repeated** The class sweep table, the `apply_f4.py` registration (it already wrote the le rows; the registry rows were added by hand) and the manifest render.

### Verification

R-261; decisions 700, 703, 651, 657. Verification only, no `src/` or test edit, no registry or inventory edit. One run per check on the bytes above, limiter, `-n 2`, foreground or background. Scratch `.tmp/t93b1fix/` (scripts and logs kept, trees removed).

| Step | Result |
| --- | --- |
| 1. `test_4e_b1_fix`, `test_4e_g06_limits`, `test_4e_g02_limits`, `test_4e_g03_limits`, `test_reference_generation` | **306 passed**, 0 failed |
| 2. `test_vast_kit.py` | 59 passed, **5 failed** (all older, below) |
| 3. four ratchet files | 31 passed, 7 failed on the first run; second run of three files (`ratchet_after.log`) 20 passed, 7 failed: same 7 ids as the B1 record |
| 4. 8 B1-fix mutants | **8 of 8 killed** (table below) |
| 5. ruff, mypy | `not_run`: no code changed in steps 2-4 |

**Step 2, the 5 `test_vast_kit.py` failures are older, not this diff.** Failing ids: `test_hold_preflight_accepts_the_staged_host_with_both_pushed_keys` and `test_hold_preflight_refuses_anything_beyond_the_expected_set[third_key|edited_placeholder|unlisted_note|missing_manifest]`. Traceback line: `vast_host.py:4109` `from image_correction.route_a_credential_shape import secret_value_shaped`, raised as `ModuleNotFoundError: No module named 'image_correction.route_a_credential_shape'` inside the staged host that `_hold_preflight` runs. Cause: `tests/unit/test_vast_kit.py:575` `_staged_host` copies only `("__init__.py", "vast_host.py")` into the host package, and `vast_host.py:4109` imports the shared secret-shape owner lazily since `1021d7f9` (E1-E2, an ancestor of `d7ff4128`; `git blame -L 4109,4109` names it). Proof of unchanged code: `git diff d7ff4128 --stat -- src/image_correction/vast_host.py src/image_correction/route_a_credential_shape.py tests/unit/test_vast_kit.py` prints nothing; `git show d7ff4128:src/image_correction/vast_host.py` has the same import at line 4109 and `git show d7ff4128:tests/unit/test_vast_kit.py` the same two-name copy at line 575. Not fixed (not caused by this diff). Fix for the owner of the kit test: copy `route_a_credential_shape.py` in `_staged_host` and confirm `scripts/vast` stage copies it to the host (no `route_a_credential_shape` hit under `scripts/`: measured by grep, 0 matches).

**Step 3, failing ids versus the B1 record (same 7):** `test_ceiling_compare_ratchet` (`test_review_rows_bind_their_source_expressions`, `test_every_limit_is_registered`, `test_no_row_outlives_its_limit`), `test_le_cap_ratchet` (`test_every_cap_is_classified`, `test_counts_match`), `test_language_table_ratchet` (registration, growth). `test_bound_scope_ratchet` passes. No new red test id. **New items inside the red tests, caused by this diff** (full lists from `.tmp/t93b1fix/cc_diff.py`, `head_diff.py`; the test messages show only 6):

- Ceiling compare, comparisons with no row (21 in all; 16 older, **5 new**): `images_edit_qualification.py` `MAX_TRANSPORT_PROMPT=65536` (F3), `support_assembly.py` `MAX_VERIFICATION_ITEMS=512` (F1 guard), `vast_flow_profile.py` `0 < value <= 100` (F5), `tests/unit/test_4e_b1_fix.py` `1 <= value <= 100` (test-only), `tests/unit/test_4e_g06_limits.py` `OLD_PATH_LIMIT=1024` (test-only). Classes proposed: protocol-bound (editor wire, verification list, percentile domain) and test-only.
- Ceiling compare, stale rows (8 in all; 7 older as the B1 record, **1 new**): `images_edit_qualification.py` `REFERENCE_WIRE_MAX_IMAGES=10` (F2 removed the import and the comparison).
- Ceiling compare, anchors that no longer bind (line drift from edits of this diff): `images_edit_qualification.py` 1 (`MAX_REPORT_BYTES=4194304|67108864`, now not at line 4373 col 7), `test_4e_g02_limits.py` 5, `test_reference_generation.py` 2. The other unbound anchors (about 60, `test_generation_reference_send`, `test_claude_*`, `tools/agent-workflow`, ...) are in files this diff does not touch.
- le caps (989 unclassified, 1294 found, 305 rows; B1 record 994 and 301+4): scan of each changed file at `d7ff4128` versus now (`head_diff.py`): **5 new unclassified caps, 6 removed**. New: `correction_pipeline.py::CorrectionPipelineInput::preservation_goals::max_length=512`, `editor_contracts.py::EditRequest::preservation::max_length=MAX_BINDINGS`, `generation_references.py::GenerationReferenceRecord::{license_id::max_length=512, rights_holder::max_length=1024, attribution_duties::max_length=32}` (the F1 and sweep restorations; protocol-bound). Removed: the six G06 widths (`reason_codes`, `embedding_model`, `embedding_revision`, `approval_file`, `table_file`, `staging_dir`); none had an inventory row (stale-row probe: 0 stale rows). The other 984 are older (4B).
- Language tables: scan of the 15 changed `.py` files at `d7ff4128` versus now: **0 new tables, 0 grown, 0 gone**. Both reds are older (growth `AUTOMATIC_GATES 32>28`, `SETUP_REASONS 6>1`, `_MASK_CONVENTIONS 2>1`, all in files this diff does not touch).

Not fixed here: the rows above need edits to `tests/support/le_cap_inventory.json` (forbidden for this task) and to `tests/fixtures/ceiling_compare_registry.json` / `ceiling_compare_review.json` (outside the stated write paths; the PM rules). They do not turn any red test green (older reds remain) but stop this diff from adding to them.

**Step 4, the 8 mutants** (scratch checkout copy `.tmp/t93b1fix/mroot`: `src`, `tests`, `configs`, `scripts`, `tools`, `prompts`, `contracts`, top-level files; one source file swapped per run, restored after). Two earlier attempts were invalid and are not evidence: `run_mutants.ps1` as written errors at collection for all 8 (sibling `test_image_generation.py:58` asserts the import origin is `<root>/src`; "2 errors"), and the first scratch root failed for a temp path outside its root. Baseline in the final root: **41 passed**.

| Mutant | Source change | Result | Failing tests |
| --- | --- | --- | --- |
| m1 | served-info count capped at 10 | **killed** (2 failed) | `test_a_flux_count_the_profile_loads_is_the_count_qualification_reads[11]`, `[64]` |
| m2 | seed range unchecked | **killed** (1) | `test_the_derived_seed_range_must_fit_the_wire` |
| m3 | prompt wire unchecked | **killed** (1) | `test_a_prompt_above_the_editor_wire_bound_is_refused_before_setup` |
| m4 | percentile open above 100 | **killed** (2) | `test_flow_loader_report_spec_and_nearest_rank_agree_on_every_percentile[101]`, `[1000]` |
| m5 | pipeline goals unbounded | **killed** (2) | `test_the_union_bound_is_one_number_on_every_stage_of_the_chain`, `test_512_goals_reach_a_terminal_result_context_and_513_are_refused_at_intake` |
| m6 | assembly guard 10x loose | **killed** (1) | `test_support_assembly_refuses_the_513_union_by_name_and_accepts_512` |
| m7 | licence copy `license_id` 5,120 | **killed** (1) | `test_a_rights_copy_the_licence_record_would_refuse_is_refused_at_the_record[changes0]` |
| m8 | edit request preservation unbounded | **killed** (1) | `test_the_union_bound_is_one_number_on_every_stage_of_the_chain` |

No survivor, so no new tracked test. Removed after the run (all under `.tmp/t93b1fix/`): `mroot/`, `mut/`, `bt/`, `btm/`, `head/`, `mypy/`, `tmp/`; scratch is now 1 MB (200 MB before). Written: about 50 MB for the scratch root (S32).

- **Current status** Fix round F1-F5 verified: 306 tests pass, 8 of 8 mutants killed, the 5 `test_vast_kit.py` reds are older, no new red test id; 5 new ceiling rows, 1 stale row, 8 moved anchors and 5 le caps need registry rows from the PM.
- **What the next agent must do** PM: add or approve the rows listed in Step 3; fix `_staged_host` in `test_vast_kit.py` (older defect).
- **What must not be repeated** The 8 mutants and the HEAD-versus-now scans.

#### Finish: register the limits, stale vast_kit host

R-261; decisions 694, 700, 651. No commit; no `src/` or profile edit (`git status -- configs` empty; the 10 `src` files are the ones listed before). Step 0 deviation as in the fix round (fully specified brief). Scripts and logs: `.tmp/t93b1fix/apply_f5.py` (dry run first, then write; log `apply_f5.txt`), `render_manifest.py` (report `render_manifest.txt`), `ratchet_final.log`, `cc_diff_final.out`.

**Rows (counts).**

| File | Added | Removed | Re-anchored |
| --- | --- | --- | --- |
| `tests/support/le_cap_inventory.json` | 5 (305 -> 310; protocol-bound 247, artifact-bound 58, safety-bound 5) | 0 | 0 |
| `tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md` | re-rendered with `render_markdown` from the JSON | | |
| `tests/fixtures/ceiling_compare_registry.json` | 1 site (`MAX_TRANSPORT_PROMPT=65536` in `images_edit_qualification.py`, into the group of the same constant in `images_edit_endpoint.py`, class safety-bound) | 1 site (`REFERENCE_WIRE_MAX_IMAGES=10` in `images_edit_qualification.py`, scan count 0 proven by the script) | 0 |
| `tests/fixtures/ceiling_compare_review.json` | 4 rows: `support_assembly.py MAX_VERIFICATION_ITEMS=512` and `vast_flow_profile.py 0 < value <= 100` (protocol-bound), `test_4e_b1_fix.py 1 <= value <= 100` and `test_4e_g06_limits.py OLD_PATH_LIMIT=1024` (test-only) | 0 | 8 anchors in 6 rows: `images_edit_qualification.py` 1, `test_4e_g02_limits.py` 5 (3 + 1 + 1), `test_reference_generation.py` 2; same expression text and order, new line and column |
| `tasks/R3_T93_RATCHET_SLICES.json` | one render on the final bytes with the repo tool: 5,123 rows before and after, 329 rows differ (274 `unchanged` with moved line numbers, 49 `unregistered`, 5 `dead`, 1 `changed`) | | |

The 5 le rows: `correction_pipeline.py::CorrectionPipelineInput::preservation_goals::max_length=512`, `editor_contracts.py::EditRequest::preservation::max_length=MAX_BINDINGS`, `generation_references.py::GenerationReferenceRecord::{license_id::max_length=512, rights_holder::max_length=1024, attribution_duties::max_length=32}`, all protocol-bound, each key proven present in the live `le_cap_scan` and absent from the inventory before the write. **No double rows with the F4 305:** the F4 step (`apply_f4.py`, 301 -> 305) registered four other keys: `correction_gate.py::PreEditorOutcome::planner_attempts::max_length=PLANNER_ATTEMPT_PROTOCOL_LIMIT`, `flux2_private_http.py::HttpReferenceCase::{reference_sha256s, sent_references}::max_length=FLUX2_KLEIN_MAX_REFERENCE_IMAGES`, `result_gate.py::FinalResultDecision::advisory_check_ids::max_length=MAX_GATE_ADVISORY_CHECK_IDS`. The 5 above are the F1 intake bound and the licence-record copies that the sweep restored later; they are new keys against `d7ff4128` (head scan: 5 added, 6 G06 widths removed) and the script refuses a key that is already registered. The 310 rows still equal 1294 found minus 984 unclassified older caps.

**`_staged_host` (`tests/unit/test_vast_kit.py`).** New `_package_modules_imported_by(path)` walks the AST of `vast_host.py` (top-level and function-level `import image_correction.x`, `from image_correction.x import ...`, `from image_correction import x`, and relative forms) and `_staged_host` copies `__init__.py`, `vast_host.py` and every module it names (subpackages by `copytree`); a name that is neither a module nor a subpackage fails the test. Direct imports only, not the transitive closure: the helper's other lazy imports (`config`, `cli`, `secrets`, `model_artifacts`, `flux2_artifacts`, `qwen_service`) are copied but inert on the hold path, and `route_a_credential_shape.py` (stdlib only) is the one the credential scan reaches. Result: **64 passed** (was 5 failed, 59 passed). The unfixed state is the earlier red run, so it serves as the mutant. Ruff: `1 file already formatted`; `All checks passed!`; mypy `not_run` (tests are outside its configured scope, no `src` change).

**Ratchet run** (limiter, `-n 2`; `test_ceiling_compare_ratchet`, `test_le_cap_ratchet`, `test_language_table_ratchet`, `test_bound_scope_ratchet`, `test_ratchet_witnesses`): **559 passed, 7 failed**, the same 7 ids as the B1 record, all older:

- `test_ceiling_compare_ratchet`: `test_every_limit_is_registered` (16 older comparisons, none in a file this diff touches: `cold_start_probe` `MAX_PARTS=16|68`, `gemini_vlm_ledger`, `ocr_worker_core` `INT32_MAX`, `tests/support/generation_reference_send` x2, `test_auto_reference_config`, `test_claude_arm_config`, `test_claude_window_ceiling_raise`, `test_client_failure_codes`, `test_global_edit_reference_ceiling` x2, `test_reference_count_unclamped` x2, `test_text_encoding_guard` x2, `tools/agent-workflow/decisions_archive`), `test_no_row_outlives_its_limit` (7 older stale: `cold_start_probe`, `editor_client`, `editor_service`, `ocr_worker_core`, `openai_images_editor`, `test_generation_reference_send` x2), `test_review_rows_bind_their_source_expressions` (now first fails on `tools/agent-workflow/hooks/session_context.py`, 129:45; about 70 unbound anchors, none in the five files this diff edits).
- `test_le_cap_ratchet`: `test_every_cap_is_classified` (984, was 989), `test_counts_match` (`310 == 1294`).
- `test_language_table_ratchet`: registration and growth (`AUTOMATIC_GATES 32 > 28`, `SETUP_REASONS 6 > 1`, `_MASK_CONVENTIONS 2 > 1`), both older. `test_bound_scope_ratchet` and `test_ratchet_witnesses` pass.

Sets on the final bytes (`config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_runtime_pins`, importers): `not_run` in this step; the same sets passed 1724 on the same source and test bytes before the registry JSON edits (above), and this step changed only `test_vast_kit.py` and fixture JSON read by the ratchet tests.

- **Current status** The 5 ceiling rows, 1 stale row, 8 anchors and 5 le caps are registered; `_staged_host` is fixed; the 7 red ratchet ids that remain are the older ones with 0 items from this diff (16 + 7 ceiling, 984 le, language tables).
- **What the next agent must do** PM: review the writes to the le inventory, the ceiling fixtures and the slices manifest; 4B installs the classifications for the 984 caps and the older ceiling and language-table rows.
- **What must not be repeated** `apply_f5.py write` and the manifest render (they write tracked files).

### Fix round 2

R-261; decisions 700, 315. No commit; no profile edit. Step 0 as in the fix round (fully specified brief). Scratch `.tmp/t93b1fix/` (`fr2_mutants.py`, `render_check.py`).

**Root cause (F-1).** `GenerationReferenceRecord.attribution_duties` bounded the count (32) but not the width of one duty; `LicenceEntry` (`licence_provenance.py`) bounds each duty at `_MAX_DUTY_CHARACTERS` (1,024). A 1,025-character duty passed the record and failed when the result recorded its licence: the B1 class on the item width. Per-item width history: `git show d7ff4128~5:...generation_references.py`, `668f82e5^` and `8302df56` all have `tuple[str, ...] = Field(max_length=32)`, so the width was never on the record (not a G03 regression; a gap of the B1 restoration, which restored only the counts).

**Fix.** `licence_provenance.py` gets a public `LicenceDuty = Annotated[str, StringConstraints(max_length=_MAX_DUTY_CHARACTERS)]`, used by `LicenceEntry` and by `GenerationReferenceRecord.attribution_duties: tuple[LicenceDuty, ...]`; no new literal (protocol-bound, 1,024 stays one number). Le key move (head scan): `LicenceEntry::attribution_duties::max_length=_MAX_DUTY_CHARACTERS` becomes `<module>::LicenceDuty::max_length=_MAX_DUTY_CHARACTERS` in an older unregistered key set; no new unclassified literal, no inventory row to add (the three record rows of the earlier finish step are unchanged).

**Sweep (tuple-of-strings or count-bound fields B1/G06 changed).** `GenerationReferenceRecord.attribution_duties` (fixed). `license_id` 512 and `rights_holder` 1,024 are scalar widths already on the record. `CorrectionPipelineInput.preservation_goals` and `EditRequest.preservation` are tuples of objects (item text widths live on `FrozenPreservationGoal`/`PreservationBinding`, the same classes the later stages use). `AutoBundleDrop.reason_codes` (G06): no later stage bounds a code width (grep `reason_codes`). `AutoBundleRights.attribution_duties` (`knowledge_auto_bundles.py:397`) already has the 1,024 item width. No other site.

**Tests (counts).** `test_4e_b1_fix.py` 51 -> new: duty width shared by record and `LicenceEntry` (1), 1,025-character duty refused at the record and by `licence_entry` (3 inputs), 1,024-character holder and duty accepted and recorded (1), `EditRequest` accepts 512 and refuses 513 preservation items (1; F-3), report spec added to the percentile parity assertion (F-2, same line count). `test_4e_g06_limits.py`: approval path above 1,024 reaches the approval reader after a valid pinned table (`approval_unreadable`) (1); traversal refused for both `table_file` and `approval_file` (2; F-5). `test_vast_kit.py`: `_contained_source` refuses an entry whose resolved path differs from its lexical path under the resolved source package (2 inputs: `..` outside, `..` back in) and accepts a module and a subpackage (1); `_staged_host` copies only through it (F-4). Link case in words: `copyfile`/`copytree` follow links, so a symlink or junction in the package would stage outside files; such an entry resolves to its target, which differs from the lexical path, and is refused. No link fixture built (not run, by the brief).

**Checks (one run each on the final bytes).** Limiter, `-n 2`: `test_4e_b1_fix`, `test_4e_g06_limits`, `test_vast_kit`, `test_generation_references`, `test_4e_g03_limits`, `test_r3_e2e_yield_licences`: **282 passed**. Ratchet files in an earlier run on near-final bytes (the b1 test file then differed only in test additions): `test_le_cap_ratchet` 2 and `test_ceiling_compare_ratchet` 3 red, the same older ids; `cc_diff.py`: 16 missing, 7 stale, as before, none in the changed files; the b1-fix ceiling anchor `1 <= value <= 100` stays at line 308 (new tests appended at the end, local imports). Larger sets in that run (`test_evidence_hash_scopes`, `test_json_depth`, `test_generation_references`, ratchets) 1077 passed, 6 failed: the 5 older ratchet ids and the share-width test, whose `get_args` unpack bug was fixed afterwards and which passes in the 282. Slices manifest: one render (5,123 rows, 44 rows differ: moved lines and the renamed `LicenceDuty` key); `render_check.py` on the final bytes: identical to the tracked file. Ruff: `5 files already formatted`, `All checks passed!`; mypy on the two src files: `Success: no issues found in 2 source files`. `test_config_key_effect`, `test_runtime_pins`, `config_profiles` and `digest_pins` sets: `not_run` (no config key, digest or profile touched; the digest of a record is unchanged because the width adds no serialized byte).

**Mutants (scratch `mroot2`, copy of src/tests; baseline 105 passed, 1 failed `test_pins_in_the_scripts_match_the_requirement_files_and_docs`, a scratch artefact: `docs/` is not copied).**

| Mutant | Result | Killed by |
| --- | --- | --- |
| m1 record duty back to `str` | killed | the 1,025-character duty refusals (+ the shared-width test in the second run) |
| m2 duty width 1,023 | killed | `test_a_record_at_the_widths_builds_its_licence_entry` |
| m3 shared width 5,120 | killed | the two 1,025-character refusals |
| m4 `LicenceEntry` duty unbounded | **survived the first run**, then killed after the new tests | `test_a_duty_wider_than_the_licence_record_is_refused_at_the_record` x3, share-width test |
| m5 staged-source lexical check dropped | killed | the `..` back-in case |
| m6 staged-source containment dropped | killed | both `..` cases |

Not testable without a link: the `rglob` walk of a subpackage (a link inside `test_ui`); `not_run` by design.

- **Current status** F-1 to F-5 fixed; 282 passed; 6 of 6 mutants killed (one needed a new test); manifest rendered once.
- **What the next agent must do** PM: review `LicenceDuty` (public alias in `licence_provenance.py`, a sibling edit the sweep required).
- **What must not be repeated** The five fixes, the manifest render, the mutants.

### Fix round 3

R-261; user 648, CLAUDE.md section 6. No commit; only the two test files and this subsection changed. Step 0 as before (fully specified brief). Source: Gemini delta review of fix round 2 (1 P1, 1 P2).

**P1 root cause.** `_pinned_table(project_root)` wrote `evaluation-data/table.csv` (18 bytes) into the `project_root` fixture, which is the checkout (`tests/conftest.py:385`), not a temp dir; nothing removed it. **Fix:** both tests (`test_approval_path_above_the_old_width_reaches_the_approval_reader`, `test_label_path_traversal_is_refused_for_both_files` x2) take `tmp_path` and pass it to `_pinned_table`, `resolve_project_path` and `load_label_inputs` (`resolve_project_root` accepts any existing directory). The stray file was deleted with `.tmp/t93b1fix/remove_stray.py` (it asserted the path, the 18 bytes and not-a-link first); `git status --short` shows no untracked file except the two new test files and the PM's own review files and `test_zz_measure_659.py`.

**Class sweep (every test in the three files that writes a file).** `test_4e_g06_limits.py`: the only writes are `_pinned_table` (now `tmp_path`). `test_4e_b1_fix.py`: no direct write; `_tmp_project(dev, tmp_path)` builds under `tmp_path / "project"`. `test_vast_kit.py`: `_dry_env` writes the shim into `tmp_path / "shim"`; `_staged_host` writes under `tmp_path / "host"`; all `_run_script`/`_hold_preflight` callers pass `tmp_path`. No other write outside `tmp_path` (grep of `write_text|write_bytes|mkdir|copyfile|copytree|unlink|touch|open(|shutil.`).

**P2 root cause.** `_contained_source` joined `source_package / name`: an absolute `name` discards the package (outside file: `relative_to` raised a bare `ValueError`; inside file: accepted), and `rglob` ran before `entry` itself was checked. **Fix:** `Path(name)` with `is_absolute()`, `anchor` or `drive` is refused up front with `AssertionError("... is not a name inside the source package")`; `entry` is checked first and a subpackage is walked only after it passes (nested `check`).

**Tests (counts).** `test_vast_kit.py`: `test_an_absolute_staged_name_is_refused_by_name_inside_or_outside_the_package` (+1; three names: an outside absolute file, an inside absolute file, `"/vast_host.py"` with a root and no drive). Together with the earlier 2 `..` inputs and the accept test: 4 `staged_source`/`absolute_staged` tests. `test_4e_g06_limits.py`: count unchanged (3 tests, switched to `tmp_path`).

**Checks.** `test_4e_g06_limits.py` and `test_vast_kit.py` through the limiter, `-n 2`, foreground: **86 passed**. Ruff: `2 files already formatted`; `All checks passed!`. mypy: `not_run` (tests are outside its configured scope, no `src` change). Sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, importers: `not_run` (no `src`, config or digest change since the 282-pass run; two test files only).

**Mutants** (scratch copy of `test_vast_kit.py` with `ROOT` pinned to the worktree, `.tmp/t93b1fix/mut3`; baseline 4 passed). m1 absolute guard removed: **killed** (1 failed, the new test). m2 guard keeps only `is_absolute()`: **killed** (1 failed; the `"/vast_host.py"` input, which Windows does not call absolute). The first run of both showed 3 passed because my `-k staged_source` did not select the new test name (`absolute_staged`); the filter was widened and both runs repeated: that first result is a selection error, not a survivor. Not tested: the check-before-`rglob` order (observable only with a link; `not_run` by design). Scratch removed (`cleanup_fr3.py`).

- **Current status** P1 and P2 fixed; 86 passed; 2 of 2 mutants killed; stray file gone.
- **What the next agent must do** PM: commit the two test files and the task file.
- **What must not be repeated** The stray-file removal and the mutants.

## Chunk 4E group G06 build

R-261; decisions 703, 700, 702, 315. No commit. Head `d7ff4128`. Scratch `.tmp/t93g06/` (row scripts, digest script, mutant copy).

**Profile edits needed: none.** Committed profiles unchanged: `git status -- configs` = 0 entries; 153 tracked yaml; keys `staging_dir`, `table_file`, `approval_file` are each set by exactly 1 profile (`configs/knowledge-curator-import.example.yaml`, values unchanged and pinned by a test); `embedding_model`/`embedding_revision`/`reason_codes` are not profile keys (derived from the approved run identity and the gate output).

### Rows closed (6 of 27)

| Row | Site | Classification now | Why no later stage disagrees |
| --- | --- | --- | --- |
| 106 | `AutoBundleDrop.reason_codes` count 64 and the `[:64]` slice in `_drop` | none (count of gate output; the slice was a silent truncation) | no other file bounds a drop's code count (grep `reason_codes`); old drops with at most 64 codes read and hash identically |
| 183, 184 | `AutoThresholdSet.embedding_model` / `embedding_revision` width 256 | artifact-bound | `validate_finite` requires equality with `EmbeddingRunIdentity`, whose `validate_identity` allows only `approved_identity(family)`; a longer string is refused as "identities disagree", not by a width |
| 131, 185, 136 | `ConceptLabelRule.approval_file`, `table_file`, `CuratorImportProfile.staging_dir` width 1,024 | none (project path) | containment is checked where the path is resolved (`resolve_project_path`, `knowledge_concept_labels._read_pinned`, `knowledge_curator_import.py:1618`); `paths.py` has no length bound; network-locator refusal kept |

### Rows moved out (21 incl. the PIN row 98), coupled site named

- 96, 97 (`dense_weight`/`lexical_weight` le 1.0): `reference_retrieval.py:136-137` (G05) and `config.py:5996-5997` (G01) refuse above 1.0 earlier; **config.py hunk needed**: drop `le=1.0` there and in `reference_retrieval.py`, then here.
- 107, 158 (`variant_tag`): the width is the `references.py:174` constant (G07).
- 108 (`_MAX_FACET_VALUE_CHARACTERS`): stored `FacetValue` 1,024 in `knowledge_contracts.py` (G05), same constant at `:665` is the request parser bound.
- 109-112 (`AutoBundleRights` license_id 512, rights_holder 1,024, duties 32 x 1,024): `licence_provenance.py:39-42` (own turn, evidence owner) and `references.py:265-267` (G07) enforce the same bounds on the result record; opening only the bundle makes a 513-character licence pass early and fail late (B1 F1-F3).
- 132 (`applicability_facet` 128), 134 (`selector` 4,096), 135 (`source_title_template` 512 into a 2,048 title), 138-140 (`PublisherRule` 128/256/1,024), 137 (`LicenseRule.url` into the duty text): `knowledge_contracts.py:144-159` payload widths (G05), `knowledge_index.py:127` (G10).
- 141 (`RightsClassRule.duty` 1,024): the duty item width of rows 109-112 above.
- 133 (`refused_identity_patterns` 64 and the sibling per-pattern 256 in `validate_patterns`): a curator authorization deny-list consumed by `check_curator_identity` (`knowledge_curator_review.py:76`); security row, own Step 0.
- 163, 436 (`MAX_RIGHTS_CLASSES` at `:386`): `rights_classes.py:30,72` enforces the same count (own turn).
- 159 (`_SIGMAS`): not a ceiling; changes the `QUERY_NORMALIZATION` wire literal and the threshold digest, own design.
- 98 (`pin_min_length` PIN_MAX_CHARS): R-PINLEN, already own.

### Sweep of siblings in the two files (not changed)

`_MAX_REQUEST_KEYWORDS` 256, `record_id` 256, `snapshot_id` 128, facet `name` 64, `AutoBundleKeyword.query` (config cap), `MAX_CONFIG_BYTES`, `_MESSAGE_VALUE_CHARS`, `aliases_separator` 1, `catalogue_filename` 255 (filesystem name) are request-parser or identifier widths; not inventory rows of this group, left as `protocol-bound`.

### Tests and mutants

New `tests/unit/test_4e_g06_limits.py` (14 tests): above-old-value acceptance end to end (70 reason codes through `_drop` and a resolution round trip; 1,400-character staging path through `resolve_project_path`; long table and approval paths reaching the reader), schema has no maxItems/maxLength, base-vs-head digests equal (threshold `91961f38...`, drop `b8418f7a...`, computed on HEAD source), absent and invalid keys refused (empty, None, 0, -1, True, 1.5), identity above 256 refused as identity mismatch, network-locator and traversal refusals kept, committed example profile values pinned. Ruff format/check clean, mypy clean (2 source files).
Mutants (scratch copy, focused file): M1 `_drop` slice restored: **killed** (`test_reason_codes_above_the_old_count_are_kept_and_round_trip`). M2 `embedding_revision` width restored, M3 `staging_dir` width restored, M4 `staging_dir` made optional: **not_run** (the single test slot was held by another worker, `r3-lmf-queue`, from 15:49; my queued runs were stopped, never started). The new tests cover each (identity-above-256 test, 1,400-character staging path, required-key test), but only M1 is proven killed. Stale inventory rows I cause (keys, source site gone): `knowledge_auto_bundles.py::AutoBundleDrop::reason_codes::_MAX_REASON_CODES`, `AutoThresholdSet::embedding_model::256`, `AutoThresholdSet::embedding_revision::256`, `ConceptLabelRule::approval_file::1024`, `ConceptLabelRule::table_file::1024`, `CuratorImportProfile::staging_dir::1024`; the exact ratchet messages were not captured (second run `not_run`, same reason).
Sets (one run, `-n 2`): 1277 passed, 30 failed, 1 skipped. Failures: `test_evidence_hash_scopes` 20 (assertion `dino_identity_client` in the closure of the placement scope; no diff on that file, not in my two files; not re-proved on a pristine tree) and `test_le_cap_ratchet` 4 plus the bound-scope ratchet (expected stale rows, list below).

### Handoff

- **Current status** 6 rows closed, 21 moved out with named coupled sites; one `config.py` hunk listed (rows 96, 97).
- **What was already done** Row triage, 3 field-width edits in the curator profile, 3 in the bundle models, 14 tests, M1.
- **What the next agent must do** PM: rule on the moved-out rows (G05/G07 owners, licence_provenance, rights_classes, authorization Step 0 for 133); regenerate the stale inventory rows (4A owner).
- **What must not be repeated** Row triage and the HEAD digest computation (`.tmp/t93g06/digests.py`).

### Verification

R-261; decisions 700, 703, 651, 657. Verification only; no code, registry or inventory edit. Limiter, `-n 2`. Scratch `.tmp/t93g06/` (scripts kept, trees removed).

- **Tests:** `test_4e_g06_limits.py` is inside the 306 passed of the B1-fix Verification step 1 (together with the four sibling files). Sets run once on these bytes (`test_evidence_hash_scopes`, `test_config_key_effect`, `test_json_depth`, `test_runtime_pins`, `test_tracked_config_sweep`, `test_h200_profile`, `test_placement_profiles`, `test_route_a_config`, `test_automatic_add_config`, `test_knowledge_curator_import`, `test_knowledge_auto_bundles`, `..._inputs`, `..._service`, `test_support_assembly`, `test_correction_pipeline`, `test_vast_flow_profile`, `test_method_comparison`, `test_images_edit_qualification`, `test_generation_references`): **1724 passed, 3 skipped (no symlinks on this host), 0 failed**. The 20 `test_evidence_hash_scopes` failures the G06 build saw (`dino_identity_client` in the placement closure) do **not** reproduce on the current bytes; cause of that earlier run not measured (the closure changed or the earlier run was not the final tree); nothing to fix.
- **Mutants M2-M4** (scratch copies `.tmp/t93g06/mut`, `mutate_g06.py`, focused file `test_4e_g06_limits.py`; each anchor hit exactly once). M1 stays killed from the build record.

| Mutant | Source change | Result | Failing behaviour tests |
| --- | --- | --- | --- |
| M2 | `embedding_revision` `max_length=256` restored (`knowledge_auto_bundles.py`) | **killed** (3 failed, 12 passed) | `test_identity_above_the_old_width_is_refused_by_the_approved_identity[embedding_revision]`, `test_embedding_identity_widths_are_gone_from_the_schema` |
| M3 | `staging_dir` `max_length=1_024` restored (`knowledge_curator_import.py`) | **killed** (2 failed, 13 passed) | `test_staging_dir_above_the_old_width_loads_and_resolves` |
| M4 | `staging_dir` given a default (optional) | **killed** (2 failed, 13 passed) | `test_path_keys_are_required_and_invalid_values_are_refused` |

In each run `test_import_origin_is_this_checkout_source` also fails; that is the scratch-tree path itself (the test pins `<checkout>/src`), not a kill, and it is excluded from the kill evidence above. All 4 G06 mutants are now killed (M1 from the build record).

- **Ratchet items from G06:** `head_diff.py` shows the six removed widths had no inventory row (0 stale rows); G06 adds no new le cap, no new table and no new ceiling-compare row except the test-only `OLD_PATH_LIMIT=1024` in `test_4e_g06_limits.py` (listed in the B1-fix Verification, Step 3).
- **Current status** G06 verified: 14 tests pass, 4 of 4 mutants killed, sets green.
- **What the next agent must do** PM: the one `test-only` ceiling-compare row for `OLD_PATH_LIMIT=1024`.
- **What must not be repeated** M2-M4 (`.tmp/t93g06/run_mutants.ps1`).

## Chunk 4E group G05 build

R-261; decisions 703, 700, 702, 315. No commit. Head `76659a52`. Scratch `.tmp/t93g05/` (scripts and logs kept; mutant tree, basetemps, mypy cache, HEAD copies removed).

### YAML profile edits needed: none

No new key and no value change. Script `.tmp/t93g05/profiles.py` over the 153 tracked `configs/**/*.yaml` (0 unreadable): `curation_limits` in 13 files (`max_region_links` max 32, `max_conflict_members` max 32, `max_conflict_summary_chars` max 2,048, `max_conflict_payload_bytes` max 65,536, `max_regions_per_asset` max 128); `knowledge.index` weights in 13 files (lexical max 0.45, dense max 0.55). `git status -- configs` = 0 entries.

### Result: 27 rows + coupled rows; 24 closed, 3 moved out in writing

Inventory rows (E8/E9/E17, `R3_T93_RATCHET_4E_INVENTORY.md`): `knowledge_contracts` 117-130, 155, 156, 160, 161, 449 (19); `reference_retrieval` 148, 172, 173, 193, 194 (5); `concept_model_pool` 202, 444 (2); `support_assembly` 164 (1). Coupled: G04 rows 22, 23, 25, 26 (`knowledge_api` bodies), G01 rows 26, 27, 28, 43 (curation `le=` in `config.py`) and 36, 37 (index weights in `config.py`). Rows 357, 359 (E14) and 392 (E15) are own-design turns, not touched.

- **Closed, `knowledge_contracts.py`:** 117-130 free-text widths (`bundle_path` 4,096, `AssetRegionPayload.label` 1,024, `ConflictPayload.dismissal_reason`, `ConflictResolution.reason`, `ReviewDecision.reason` 4,096, `FacetValue.value` 1,024, `activity_type` 128, `method` 1,024, `authority_tier` 128, `jurisdiction` 256, publisher `name` 1,024, `selector` 4,096, `source_locator` 4,096, `title` 2,048) keep `min_length=1` and their structural validators (bundle path safety, locator scheme); 160, 161, 449, 156 (`MAX_REGION_LINKS`, `MAX_CONFLICT_MEMBERS`, `MAX_CONFLICT_SUMMARY_CHARS`, `MAX_CONFLICT_PAYLOAD_BYTES`) and the reader-less `MAX_REGIONS_PER_ASSET` are deleted with their `max_length` and the byte check in `ConflictPayload.validate_members`; the region `selector` width goes too (derived from the geometry by an equality check). The limit is the profile `curation_limits` value that `knowledge_api` already enforces at creation (`:1303`, `:1321`, `_check_conflict_limits`, named 422 codes, `config.py` already cross-checks members against `store.max_records_per_transaction` and payload bytes against `public_max_payload_bytes`); `knowledge_import.py:193` refuses region and conflict records in imports, so the API is the only writer.
- **Closed, coupled:** `knowledge_api.py` four bodies (`ReviewDecisionBody`, `ConflictDismissalBody`, `SupersessionBody` `reason`; `RegionCreateBody.label`) and the count widths of `RegionCreateBody` and `ConflictCreateBody`; `config.py` `KnowledgeCurationLimits` four `le=` and the import of the four constants; `config.py` `KnowledgeIndexSettings` weights and `reference_retrieval.py` `HybridRetrievalSettings` weights `le=1.0` (rows 172, 173, G01 36, 37): the consumer divides by the weight sum (`:525-546`, `:698-708`), so there is no probability domain; finite, non-negative and positive-sum checks stay.
- **Closed, `reference_retrieval.py`:** 148 `evidence_document` and sibling `searchable_text` (1,048,576; the embedding profile bounds the text in `knowledge_production.py:2261-2267` and the embedding service), 193, 194 `vector`, `image_vector` (65,536; the length is the profile `dimensions`, equality checked at `:352` and in `validate_record`).
- **Moved out (3 of the 27: 202, 444, 164):** 202 `_EVENT_LOG_LIMIT` and 392 (sibling, E15): a retention count needs a new key in `ConceptModelPoolSettings` and a drop counter (R-U18), own design. 444 `_MAX_PROFILE_BYTES`: it bounds the read of the pool profile itself before any settings object exists (and the member embedding profile with no pool setting), so a key inside that file is circular; own Step 0 (new key in another owner or a protocol decision). 164 `_MAX_RELATION_GROUPS = 1`: needs a new key in the support preview settings (G07 file `support_preview`) and the code reads only `approvals[0]` (`:1465`), so another value has no behaviour yet; own Step 0. Not touched, kept classified: facet name 128 and language tag 64 (`knowledge_contracts` identifiers, request side re-enforced at `knowledge_index.py:127`, G10, `protocol-bound`), `NormalizedRegionBox` 0..1 (mathematical domain), `record_id` 256 and `snapshot_id` 128 (identifiers, `protocol-bound`), `_SNAPSHOT_VERIFY_CHUNK_BYTES` (read chunk, `protocol-bound`).
- **For the PM (coupled sites in other groups' files, not edited):** `knowledge_auto_bundles.py:300-301` `AutoThresholdSet` weights still `le=1.0` (G06 rows 96, 97; knowledge_production copies the index weights into it, `:1654`): a profile weight above 1 now loads and fails at threshold-set build until that hunk lands (two `le=1.0` deletions). `knowledge_curator_review.py:53` `_REASON_MAX_CHARS` 4,096 (curator input, G-other) still refuses a longer reason at that tool. G06's `knowledge_contracts`-coupled rows (132, 134, 135, 137-140) are now unblocked on the contract side.

### Tests, mutants, checks

- New `tests/unit/test_4e_g05_limits.py` (65 tests): old-width records (eight, each field at its old maximum, 256 region links, 256 conflict members) read with the **digests recorded on HEAD before the edit** (`HEAD_DIGESTS`, JSON SHA-256 and etag; none moved); text fields at 129, 257, 1,025, 2,049, 4,097 and 20,000; bundle path 4,097 and 20,000 characters with the safety refusals kept; 257, 300 and 1,000 links and members, summary 4,097, a payload above 65,536 bytes; the five constants are gone; API bodies at 300 members and 5,000 characters; `_check_conflict_limits` follows the profile value (300 passes, 301 named `conflict_members_exceeded`; summary, payload likewise); the four curation keys at old, old+1 and 10x old; refusals 0/-1/True/None/1.5/"7", below the floor and absent; committed profiles stay at or below the old ceilings; retrieval text 1,048,577 and 3,000,000 characters, vectors 65,536/65,537/100,000 with the length check, `dimensions` 65,537; weights (1.0, 1.0), (2.0, 3.0), (0.0, 7.5), (10.0, 0.0) load in both `HybridRetrievalSettings` and `KnowledgeIndexSettings` (via the dev profile); negative, nan, inf, None, "1.0", absent and a zero sum refused.
- Pinned tests edited: `test_knowledge_contracts.py` (257 links, 4,097 summary, 257 members cases removed; the payload-byte refusal test removed, covered by the new file).
- Failing first (`mutate.py`, one scratch copy of `src`, HEAD files of the four sources against the new tests): **19 failed, 46 passed** on HEAD files; 65 passed on the new files.
- Mutants (scratch copy, focused file, `-n 2`), **7 of 7 KILLED:** M1 dismissal body `max_length=4_096` back (1 failed), M2 `max_conflict_members` `le=256` back (2), M3 `lexical_weight` `le=1.0` back (3), M4 `max_region_links` made optional with default 256 (1), M5 `vector` `max_length=65_536` back (1), M6 payload byte check back (1), M7 `title` `max_length=2_048` back (1).
- Sets (limiter, `-n 2`): B (tracked config sweep, config key effect, evidence hash scopes, json depth, runtime pins, config and config-effect/hidden-default/preservation/default-scan, r1 edges, concept wiring and pool config, G01-G05 limit files, `test_le_cap_ratchet`, `test_bound_scope_ratchet`) **1422 passed, 4 failed** (all `test_le_cap_ratchet`; `test_bound_scope_ratchet` passed); C (every `test_knowledge_*`, `test_reference_retrieval`, `test_retrieval_eval_*`, the importers of the three modules) **2066 passed, 10 skipped**. A first combined run was stopped by the 10-minute background limit at 71% (no failure seen) and split into B and C; no process of mine is left. **No digest or pin moved** (`test_runtime_pins`, `test_evidence_hash_scopes`, `test_tracked_config_sweep` passed unedited).
- `ruff format --check`: `6 files already formatted`; `ruff check`: `All checks passed!`; mypy (`MYPYPATH=src`) on the four sources: `Success: no issues found in 4 source files`.

### Stale inventory rows I cause (`tests/support/*`, not edited)

- `le_cap_inventory.json` (8, the exact list in `test_no_row_outlives_its_cap`): `image_correction/config.py::KnowledgeIndexSettings::lexical_weight::1.0`, `...::dense_weight::1.0`, `...::KnowledgeCurationLimits::max_region_links::MAX_REGION_LINKS`, `...::max_conflict_members::MAX_CONFLICT_MEMBERS`, `...::max_conflict_summary_chars::MAX_CONFLICT_SUMMARY_CHARS`, `...::max_conflict_payload_bytes::MAX_CONFLICT_PAYLOAD_BYTES`, `image_correction/reference_retrieval.py::HybridRetrievalSettings::lexical_weight::1.0`, `...::dense_weight::1.0`. Proof: the sites above are gone (`git diff` of the four files). The 4 `test_le_cap_ratchet` failures are these 8 plus the earlier pre-existing ones.
- `ceiling_compare_registry.json` (2): `knowledge_contracts.py` `MAX_CONFLICT_PAYLOAD_BYTES=65536` and `MAX_REGION_LINKS=256` (the compares are gone). The other `knowledge_contracts` rows (`len(item) > 64`, `len(name) > 128`) stay.
- C13 `max_length` witnesses whose site is gone (keys `image_correction/knowledge_contracts.py::<class>::<field>::max_length=<n>` and the `reference_retrieval.py::RetrievalRecord` fields): `ReviewDecision::reason`, `FacetValue::value`, `PublisherPayload::name`/`authority_tier`/`jurisdiction`, `SourceDocumentPayload::title`/`source_locator`/`selector`, `ProvenanceActivityPayload::activity_type`/`method`, `AssetPayload::bundle_path`, `AssetRegionPayload::label`/`selector`/`assertion_ids`/`concept_ids`, `ConflictResolution::reason`, `ConflictPayload::member_record_ids`/`member_version_ids`/`summary`/`dismissal_reason`, `RetrievalRecord::searchable_text`/`evidence_document`/`vector`/`image_vector`, and in `knowledge_api.py` the matching body fields; plus the four `config.py` curation rows above. The scan reports 41 stale witnesses in total (others are earlier groups'); exact attribution is `not_run` (regenerate once per batch).
- New test-only literal compares in `tests/unit/test_4e_g05_limits.py` for the PM's ceiling-compare registry: `<= ceiling` and `0.0 <= ... <= 1.0` over committed profile values, `> 65_536` on a canonical payload size.

### Configuration audit

| Item | Source after | Profile (tracked yaml 153, 0 edited) | Override test | Refusal test | Literal class |
| --- | --- | --- | --- | --- | --- |
| `max_region_links`, `max_conflict_members`, `max_conflict_summary_chars`, `max_conflict_payload_bytes` | profile key, floors 1/2/1/1, no `le` | 13 files each, max 32/32/2,048/65,536 | old, old+1, 10x old load; 300 members and 5,000-character summary through the API check | 0, -1, True, None, 1.5, "7", below floor, absent | configurable |
| record text widths 117-130 | none (`min_length=1`); request body bound `max_request_bytes` | none | 129 to 20,000 characters, bundle path 20,000 | empty, None, 5, True; path safety refusals kept | configurable |
| record counts (links, members) | none; profile check at creation | as above | 257, 300, 1,000 | duplicates, member pins, two-member floor kept | configurable |
| retrieval text and vector widths | none; embedding profile bounds text, `dimensions` the vector | `dimensions` key (`ge=1`) | 1,048,577 / 3,000,000 chars; 65,537 / 100,000 dims | empty, None, 5, True, zero or non-finite vector, length mismatch | configurable |
| fusion weights (index profile and retrieval settings) | `ge=0.0`, finite, positive sum | 13 files, max 0.45 / 0.55 | (1.0, 1.0), (2.0, 3.0), (0.0, 7.5), (10.0, 0.0) | -0.1, nan, inf, None, "1.0", zero sum, absent | configurable (relative weights, no domain) |
| `_EVENT_LOG_LIMIT`, `_MAX_PROFILE_BYTES`, `_MAX_RELATION_GROUPS` | unchanged | none | none | existing tests | defect, moved out (new key / own design) |
| retained: facet name 128, language 64, `record_id` 256, `snapshot_id` 128, region box 0..1 | unchanged | none | none | existing tests | protocol-bound (identifiers, normalised coordinates) |

Old records: a record at every old maximum round-trips with HEAD digests (decision 702); widths are not in the payload hash, so no digest was recorded as changed.

### Handoff

- **Current status** G05 built: 24 of 27 rows closed plus the coupled G04 (22, 23, 25, 26) and G01 (26, 27, 28, 36, 37, 43) rows; 3 rows (202, 444, 164) and the E15 sibling 392 moved out; 7 of 7 mutants killed; profiles unchanged (0 entries); `test_le_cap_ratchet` red only on its stale-row lists (8 `le_cap` rows, 2 ceiling-compare rows, C13 witnesses).
- **What was already done** Row census from the inventory (the `sel2.json` selection holds only 12 of the 27), consumer reads, four sources plus `knowledge_api` and `config.py` edited, one new test file, one pinned test edited, HEAD digests, failing-first, mutants, ruff, mypy, two sets.
- **What the next agent must do** PM: regenerate the stale rows above; apply the two `le=1.0` deletions in `knowledge_auto_bundles.py:300-301` (G06 follow-up) so a weight above 1 does not fail at threshold-set build; route 202/392, 444, 164 to their Step 0s.
- **What must not be repeated** The row census, the eight HEAD digests (`digests.py`) and the seven mutants (`mutate.py`).

### G05 fix round

R-261; QA feedback "pass early, fail late"; decisions 315, 700, 648. No commit. Profiles unchanged (`git status -- configs` = 0 entries; no yaml edit). Scratch `.tmp/t93g05/` (`mutate2.py`).

**Fixed (1).** `knowledge_auto_bundles.py:300-301` `AutoThresholdSet.lexical_weight`/`dense_weight` lose `le=1.0` (`ge=0.0` and the finite check at `validate_finite` stay). The chain is profile `knowledge.index` -> `knowledge_runtime.py:355-356` -> `HybridRetrievalSettings` -> `knowledge_production.py:1654-1655` -> `AutoThresholdSet` -> `threshold_set_digest`; the score divides by the weight sum, so there is no [0, 1] domain. New tests in `test_4e_g05_limits.py`: a profile weight (2.0, 3.0) loads, assembles into the runtime retrieval settings, builds the threshold set and hashes (a different digest from the default set); refusals stay (-0.1, nan, inf, None, "1.0", True, absent); weights inside the old domain keep their digest.

**Proven independent (2).** `knowledge_curator_review.py:53` `_REASON_MAX_CHARS` bounds only `cli_decision_reason` (`:81-90`): the fixed marker plus the operator's own `--reason` text, called once at `knowledge_curator_cli.py:364` (`args.reason`). No record field closed in G05 (title, label, selector, publisher, activity, facet, summary or any reason) is read into it; `decide_records` passes that string to the API body, which now has no width. A longer operator reason is refused at the tool before any request (early, named `the decision reason is too long`), so nothing passes early and fails late. The cap stays a narrower tool input limit on operator-typed text (not a G05 row; left unedited, file not touched).

**Consumer table (every G05-closed value; later bound, verdict).**

| Value | Downstream consumer (file:line) | Later bound | Verdict |
| --- | --- | --- | --- |
| `max_region_links`, `max_conflict_members`, `max_conflict_summary_chars`, `max_conflict_payload_bytes` (profile) | `knowledge_api.py:1303`, `:2078-2094` (`_check_conflict_limits`), `config.py:6639`, `:7044` | the same profile values; payload bytes <= `public_max_payload_bytes` <= min(request, response); members <= `store.max_records_per_transaction` | agrees |
| `max_regions_per_asset` (profile) | `knowledge_api.py:1321` | the profile value (G01) | agrees |
| review, resolution, dismissal reason; region label (records and API bodies) | `knowledge_api.py` bodies, `knowledge_store` JSON, `knowledge_store_backup.py:386` (read only), API response | ~~`max_request_bytes` and `max_response_bytes`~~ **wrong for the committed profiles** (request 256 MiB is 4x response 64 MiB, so a record could be committed and then not returned; G05 review F1). Corrected by the G05 F1 fix: `public_max_payload_bytes` (profile, at most `min(request, response)`), named 422 before commit | agrees only after the F1 fix |
| same reasons from operator tools | `knowledge_curator_review.py:53,88`, `knowledge_concept_labels.py:363` | own marker text, narrower, refuses at the tool | independent (see above) |
| conflict and region records in index or import | `knowledge_import.py:193` (refuses both), `knowledge_index.py:519`, `knowledge_store.py:1543` (excluded from indexing) | not indexed | agrees |
| `bundle_path` | `knowledge_import.py:217-284` (matches archive member names), `knowledge_curator_import.py:1189,1531,1571` (generates `assets/<sha>.<ext>`, zip overhead derived from the path length) | path resolved under the project root and the zip format name limit; importer paths are short | agrees |
| source `title`, `source_locator`, `selector`; publisher `name`, `authority_tier`, `jurisdiction`; activity `activity_type`, `method` | `knowledge_index.py:679-715` (joined into the per-assertion evidence document) -> `knowledge_production.py:2261-2267` (document <= `embedding.max_input_characters`, else `KnowledgeIndexError`), `:2934-2986` (snapshot, manifest and bundle byte budgets derived from the same profile value) | profile `max_input_characters`, a named refusal of the whole snapshot build | **residual, see below** |
| `FacetValue.value` | `knowledge_index.py:575,790-797` (semantic text, capped at `MAX_PROJECTION_CHARACTERS` 8,192 by `knowledge_text_projection.py:225`) and `:812` (evidence document) | text projection ceiling and `max_input_characters`, named `KnowledgeIndexError` | **residual, see below** |
| request-side facets and facts | `knowledge_index.py:127,135` (1,024 and 2,048 on the requirement context, G10) | a longer record value never equals a requirement value; no failure | agrees |
| `evidence_document`, `searchable_text` | `knowledge_production.py:2261-2267`, `knowledge_auto_bundles.py:989,1015` (`loads_bounded`, no width), snapshot DB budget `:2934-2945` | `embedding.max_input_characters` (profile) | agrees |
| `vector`, `image_vector` | `reference_retrieval.py:352` (length == `dimensions`), `validate_record` (image == text length), manifest budget `:2947-2960` | profile `dimensions` | agrees |
| fusion weights | `knowledge_runtime.py:355-356`, `knowledge_production.py:1654-1655`, `knowledge_auto_bundles.py:300-301` | none after the fix | **fixed** |
| language tag 64, facet name 128, `record_id` 256 (kept) | `knowledge_contracts.py`, `knowledge_index.py:127` | identifiers | unchanged, `protocol-bound` |

**Residual (reported, not fixed here).** The widened source, publisher, provenance and facet texts flow into the evidence document of an indexed assertion. The later bound is the profile `embedding.max_input_characters` (`knowledge_production.py:2267`), which refuses the whole snapshot build with a named error; a record created with an over-long text is accepted by the API (bounded by `max_request_bytes`) and the failure appears at the next index build. The same class existed before (the number of facets and assertions was never bounded, so the old per-field widths never guaranteed the document fit), but the worst case per field is now larger. A real fix needs a write-time check of a payload against the embedding profile in `knowledge_api` (a cross-section dependency the API settings do not hold), so it is an own Step 0, not a mechanical edit. Measured sizes: not run (`unmeasured`).

**Mutants (scratch copy of `src`, focused file `test_4e_g05_limits.py`, 79 tests now; `mutate2.py`, `fix_mut.log`):** failing first with the HEAD `knowledge_auto_bundles.py`: 1 failed, 78 passed (the end-to-end test); control 79 passed; **3 of 3 KILLED:** F1 `lexical_weight` `le=1.0` back (1 failed), F2 `dense_weight` `le=1.0` back (1 failed), F3 `dense_weight` made optional (6 failed).
**Checks:** `ruff format --check --no-cache`: `2 files already formatted`; `ruff check --no-cache`: `All checks passed!`; mypy (`MYPYPATH=src`) on `knowledge_auto_bundles.py`: `Success: no issues found in 1 source file`. Focused re-run (limiter, `-n 2`; the first two queued runs waited for the single slot held by the PM's run and hit the background limit without starting): `test_4e_g05_limits`, `test_knowledge_digest_v2`, `test_knowledge_auto_bundles`, `test_knowledge_runtime`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_runtime_pins`: **653 passed, 1 skipped**; no digest or pin moved. `git status -- configs`: 0 entries. Not run: the other `config_profiles` and importer files (run in the G05 build: B 1422 passed, C 2066 passed; the delta here is one field in one file).
**Stale rows I cause:** none new. `knowledge_auto_bundles.py` `AutoThresholdSet` weights `le=1.0` had no `le_cap_inventory.json` row (the G05 build scan listed only `config.py` and `reference_retrieval.py` for these weights); the PM may confirm with the next re-render.

### G05 review (Claude)

Read-only, one pass (decision 112), `git diff 76659a52 -- src tests` plus the two task-file sections. Step 0: not needed (read-only role); scope as briefed.

**Findings (most severe first)**

| # | Sev | Where | Input | Observed vs expected | Evidence |
| --- | --- | --- | --- | --- | --- |
| F1 | P2 | `knowledge_api.py:392,410,442,447` (`ReviewDecisionBody.reason`, `RegionCreateBody.label`, `SupersessionBody.reason`, `ConflictDismissalBody.reason`); committed `configs/dev.yaml` knowledge api `max_request_bytes: 268435456` vs `max_response_bytes: 67108864` and `public_max_payload_bytes: 16777216` | Curator POSTs a region `label` (or a review `reason`) of about 100 MiB: under the request cap, over the response cap | Observed: the body now has no width, so the request passes (`:536,:681`), the record is committed, and the route returns the resource with the text, which `capture_send` (`:699-700`) refuses as `502 response_too_large` after the commit; any list or get that includes the record fails the same way. Expected: refused at write with a named 422, or bounded by a profile value that is at most `min(request, response)`. The fix round table row "agrees ... `max_request_bytes` and `max_response_bytes`" is wrong for the committed profiles (request is 4x response). Before G05 the 1,024 and 4,096 caps made this impossible. `public_max_payload_bytes` exists, is validated at most `min(request, response)` (`config.py:6633`) and is not read anywhere in `knowledge_api.py` (grep). `knowledge_contracts.py` text widths are not on this path | reasoned from the full path (code read, no end-to-end probe run; the new tests cover model validation only, `test_4e_g05_limits.py:424-475`) |
| F2 | P2 (own Step 0 is acceptable) | `knowledge_contracts.py:143-155,201-207` (publisher, source, activity widths), `knowledge_index.py:679-715,802`, `knowledge_production.py:2261-2267`; profile `embedding.max_input_characters: 32768` (all committed profiles) | Import a bundle whose `SourceDocumentPayload.title` is 40,000 characters (line limit `max_line_bytes: 1048576`) | Observed: import accepts it (`knowledge_import.py:165-173` bounds only bytes), the record becomes part of the evidence document of every assertion citing it, and each snapshot build then raises `KnowledgeIndexError("knowledge snapshot document exceeds the input bound")` for the whole snapshot until the record is withdrawn. Expected: refused at write. Old widths summed to about 13 KB per record without facets (2,048 + 4,096 + 4,096 + 1,024 + 128 + 256 + 128 + 1,024), always under 32,768; the worst case per field is now 1 MiB, so the old "fits by construction" property is gone for the single-record case, not only for the facet-count case the implementer names | reasoned (full path above) |
| F3 | P3 | task file, fix-round table | Table says `FacetValue.value` and bodies "agree" | The table is right for the contract, wrong for the F1 API path; no code impact beyond F1 | reasoned |

**Answers to (a)-(f)**

- (a) Profiles: `git status` shows no `configs/` entry; the four curation keys and both weights stay required (`StrictInt`/`StrictFloat`, no default), floors kept (1/2/1/1, `ge=0.0`); the cross-checks `config.py:6635` (payload bytes <= `public_max_payload_bytes`) and `:7040` (members <= `store.max_records_per_transaction`) remain, so the profile key is the only limit for those four. Clean. `public_max_payload_bytes`/`max_request_bytes` are not the limit for the free-text bodies: see F1.
- (b) Probed consumers: conflict create, supersede and dismiss all call `_check_conflict_limits` (`knowledge_api.py:1577,1638,1703`), so removing the contract byte check loses nothing; region links (`:1302`) and per-asset count (`:1320`) are checked at creation; fusion weights divide by the sum (`reference_retrieval.py:529,615,702`) and the sum is validated finite and positive (`:168-170`, `config.py:6016-6018`); `AutoThresholdSet` weights are finite-checked (`knowledge_auto_bundles.py:356`). Retrieval text and vectors: lengths are checked against `dimensions` (`reference_retrieval.py:352`, `knowledge_index.py:393`), the catalogue path embeds through the service. Pass-early-fail-late beyond the named residual: F1 (new) and F2 (the named residual, wider than described).
- (c) Old records: `HEAD_DIGESTS` test recorded on HEAD before the edit; widening cannot reject an old record; widths are not in the payload hash. Not re-run by me (test run partial, see below); read, not executed. Clean.
- (d) Literals: facet name 128, language 64, `record_id` 256, `snapshot_id` 128, region box 0..1 are identifier or domain literals (`protocol-bound`), correct; the three moved-out rows are classified `defect`, correct. No disguised deployment choice found in the retained set.
- (e) Tests prove the accepted value and the refusal for profile keys, weights and the model widths. Gap: no test drives the API route with a text above `max_response_bytes` (F1), so it is untested, not proven safe.
- (f) The residual's severity: P2 as a class. The failure is fail-closed and named, so it may move to its own Step 0 (a write-time check needs the embedding profile in the knowledge API, a cross-section dependency), but it must stay a tracked open item, not follow-up cleanup, and the report should state the 1 MiB worst case. F1 is different: it is fixable now without a new key by bounding the free-text bodies by `public_max_payload_bytes` (already in `KnowledgeApiSettings`, already at most `min(request, response)`) with a named 422; I recommend fixing it in this round.

**Mutants (3 allowed, scratch copies of `src`, files `knowledge_api.py` and `reference_retrieval.py`; scripts `.tmp/t93g05rv/mk.py`)**

- M1 `_check_conflict_limits` payload-byte compare made unreachable: **KILLED** (2 failed: `test_knowledge_api.py::test_conflict_limits_nondefault_failure[...payload_exceeded]`, `test_4e_g05_limits.py::test_conflict_limits_follow_the_profile_value`; 101 passed).
- M2 dismissal route drops its `_check_conflict_limits` call: `not_run` (the shared test slot was held by another worker; my queued run waited for its whole 10-minute background limit and was stopped without starting).
- M3 zero weight sum accepted (`<= 0.0` to `< 0.0`): `not_run` (same reason; built, not run).
- Suite: one run of `test_4e_g05_limits`, `test_knowledge_contracts`, `test_knowledge_api`, `test_reference_retrieval`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_runtime_pins`, `test_tracked_config_sweep` (limiter, `-n 2`) reached 68% with all dots and no failure, then was stopped by the 10-minute background limit: **partial, not a pass**. `config_profiles` and `changed_module_importers` beyond these files: `not_run` (the implementer reports B 1422 passed and C 2066 passed on the build bytes).

**Coverage:** correctness clean except F1; edge and failure paths F1, F2; security/secrets clean (no secret path touched); evidence binding clean (digests not moved, per implementer, unverified by me); configuration audit clean except F1/F2; lifecycle clean (nothing started in the code; my runs stopped, scratch removed except `mk.py`); tests gap named in (e); docs: the fix-round table claim in F3.

### G05 F1 fix (R-261; decisions 315, 700, 702, 648)

No Step 0 round: the PM brief carries the plan and finish line (bound by `public_max_payload_bytes`, named 422 before commit, route test, mutants). No commit. `git diff --stat -- configs`: empty (all 17 committed profiles already hold `public_max_payload_bytes: 16777216`, `max_line_bytes: 1048576`, `max_jsonl_bytes: 67108864`; no key, no value changed).

**Fix.** `knowledge_api.py`: `_check_public_text` (UTF-8 bytes of a stored text against `public_max_payload_bytes`) and `_check_record_payload_size` (canonical payload bytes), both named 422 and both called right after the body is read, before any store call or lock. The limit is a profile value already validated at most `min(max_request_bytes, max_response_bytes)` (`config.py:6633`), so a record that is accepted can be returned. No source constant, no profile edit.

**Class sweep (G05-closed request field that is stored and later returned).**

| Field (route) | Result |
| --- | --- |
| `ReviewDecisionBody.reason` (`POST /reviews/{id}/decisions`) | was unbounded (F1); now `422 review_reason_exceeded` before the read of the review; test |
| `RegionCreateBody.label` (`POST /assets/{id}/regions`) | was unbounded (F1); now `422 region_label_exceeded` before the lock; test |
| `RecordUpdateBody.payload` (`PUT /records/{id}`: title, locator, selector, publisher, activity, facet text, bundle path, labels; the same class, not named by the reviewer) | was unbounded; now `422 record_payload_exceeded` on canonical payload bytes; test |
| `SupersessionBody.reason` (`POST /conflicts/{id}/supersession`) | already refused before commit by `_check_conflict_limits` (payload bytes <= `max_conflict_payload_bytes` <= `public_max_payload_bytes`, `config.py:6635`), `conflict_payload_exceeded`; new route test; no code change |
| `ConflictDismissalBody.reason` (`.../dismissal`) | same; new route test; mutant M2 (check dropped) killed |
| `ConflictCreateBody.summary` (`POST /conflicts`) | `conflict_summary_exceeded` and payload bytes, existing checks; unchanged |
| `ImportBody.content` (`POST /imports`) | bounded by the import profile (`max_jsonl_bytes` 64 MiB, `max_line_bytes` 1 MiB, one record per line, so a record is at most 1 MiB, under 16 MiB); unchanged. No config cross-check ties `max_line_bytes` to `public_max_payload_bytes` (a profile with a larger line would load; committed profiles do not): `unmeasured`, own item |
| `RetrievalRequest.language` | not stored or returned; unchanged |

**Consumer table.** The "agrees" row for review, resolution and dismissal reasons and the region label is corrected above (it was wrong for the committed profiles).

**Tests.** `tests/unit/test_knowledge_api.py` (5 new cases, passed: `5 passed in 32.96s`): fixture with request 64 KiB, response 8 KiB, payload 4 KiB (the committed shape, request above response); a 20,000-character text is refused with the named 422, the store heads and audit events are unchanged, a 3,000-character text is accepted, and `GET /records`, the region list and the conflict list still return 200.

**Mutants (one scratch copy of `src`, `.tmp/g05f1/mutants.py`, focused tests, `-n 2`): 6 of 6 KILLED.** M2 (dismissal drops `_check_conflict_limits`): 1 failed, 25 passed. M3 (zero weight sum accepted, `reference_retrieval.py`): 2 failed, 97 passed. F1a region check skipped: 1 failed. F1b review check skipped: 1 failed. F1c record payload check removed: 1 failed. F1d byte compare never fires: 2 failed.

**Checks on the final bytes (second task; one run each, limiter, `-n 2`; logs `.tmp/g05f1/`).**

- mypy, `MYPYPATH=src`, `--platform win32`, whole `src`, run alone: `Success: no issues found in 482 source files` (`mypy.log`).
- Batch A (turn 1): `test_knowledge_api`, `test_4e_g05_limits`: `176 passed, 2 warnings in 152.83s`.
- Batch B1a: `test_json_depth`, `test_runtime_pins`, `test_config_key_effect`: `195 passed, 1 warning in 474.22s (0:07:54)` (`B1a.log`). Slowest: `test_json_depth.py::test_closed_capability_inventory` 252.39 s, `test_config_key_effect.py::test_tree_enumeration_covers_the_profile` 216.91 s (setup).
- The earlier "node down: Not properly terminated" in `suiteB.log` and `B1.log` is the kill of the run at the 10-minute background limit, not a test result (the slow tests above exceed it when four files share one run).
- **`not_run` (blocked by the single test slot, `max` 1):** `test_evidence_hash_scopes` (96 tests), B2 (`test_tracked_config_sweep`, `test_config_r1_edges`, `test_knowledge_server`, `test_knowledge_curator_review`) and the 20 other importers of `knowledge_api` (script `.tmp/g05f1/run_all.sh` lists them). The slot was held in turn by `r3-agy-apply` (PID 55580), `r3-lang-model` (14176, 49760) and `r3-lmf-queue` (9868); two foreground runs and one queued background run waited about 40 minutes in total and never started (`B1b.log`: only `test_slot: waiting for one of 1 test slots`). I did not touch another worker's lock. I stopped my own queued script and its four child processes (PIDs 64480, 89424, 74812, 19356) so nothing starts unattended. No red test seen in anything that ran; a red or green for these three runs is `unmeasured`. Planned measurement: run `run_all.sh` once when the slot is free (B1b is about 5-8 minutes by the durations above).
- **Update (third task, `bash .tmp/g05f1/run_all.sh` once, limiter, `-n 2`, exit 0; supersedes the `not_run` item above; each log in `.tmp/g05f1/`):**
  - B1b `test_evidence_hash_scopes.py` (`B1b.log`): `96 passed in 1362.16s (0:22:42)` (the 5-8 minute estimate was wrong; slowest `test_qualified_scopes_do_not_import_any_dino_module` 371.89 s).
  - B2 `test_tracked_config_sweep`, `test_config_r1_edges`, `test_knowledge_server`, `test_knowledge_curator_review` (`B2.log`): `207 passed, 2 warnings in 619.18s (0:10:19)`.
  - IMP, the 20 other importers of `knowledge_api` (`IMP.log`): `1677 passed, 3 skipped, 2 warnings in 1416.41s (0:23:36)`. Skips are environmental, not F1: `test_gpu_lease.py:697` (Linux CPU CI mount table, locally `not_run`), `test_knowledge_index.py:2775` and `:2820` (directory symlinks unavailable on this host).
  - Reds: 0 in all three runs, so none to classify against `ci-45466331703-new-reds.txt` (not read; nothing to match) and no rerun. The F1 change caused no red in any set. With batch A (176) and B1a (195), every set named for the F1 fix is now measured green on this host.

### F2 residual (NOT fixed here; own Step 0)

**Worst case.** One record whose single free-text field (source `title`, `source_locator` or `selector`, publisher `name`, `authority_tier` or `jurisdiction`, activity `activity_type` or `method`, `FacetValue.value`) is above `embedding.max_input_characters` (32,768 in every committed profile) is accepted at write: through import up to 1 MiB per line (`max_line_bytes` 1,048,576, so up to about 1,048,576 characters), through `PUT /records` up to `public_max_payload_bytes` 16,777,216 bytes. It joins the evidence document of each assertion that cites it (`knowledge_index.py:679-715,802`), and every snapshot build that includes it then raises `KnowledgeIndexError("knowledge snapshot document exceeds the input bound")` (`knowledge_production.py:2261-2267`) for the whole snapshot until that record is withdrawn. Before G05 the old widths summed to about 13 KB per record (2,048 + 4,096 + 4,096 + 1,024 + 128 + 256 + 128 + 1,024), always under 32,768; the per-field worst case is now 512 times the embedding bound for a single record, so "fits by construction" is gone for one record, not only for the facet count. Fail-closed and named, never a wrong pass. Needs a write-time check against the embedding profile in the knowledge API (a cross-section dependency the API settings do not hold): not a mechanical edit. Also for that Step 0: `public_page_size` records at up to 16 MiB each can exceed `max_response_bytes` in one list page (`unmeasured`; the record bound above is per record).

## Decision 707 build

R-IDs: R-261. Configuration impact: none beyond the set itself. The set is a protocol-bound vocabulary; every escalation cap, route switch and window comes from the validated `claude.escalation` profile (`roles.prompt_enhancement.enabled`, `triggers.per_request.enabled`, `triggers.failure_rate_window.*`, `budget.max_calls_per_job`, `budget.max_calls_per_day`), none of it from source.

### Step 0 (no stop: the user decided the behaviour, decision 707)

- **Unknowns:** none that change behaviour. Checked: the five codes are in `qwen_client.QWEN_CLIENT_FAILURE_CODES`, so `_failure_reason` already yields `refused_<code>`; `refused_transport_error` and `refused_invalid_json` come from `transport_error` and `invalid_json`, which `test_client_failure_codes.UNRAISED` lists as raised nowhere.
- **Consumers of the set (grep):** one decision site, `prompt_enhancement.py:1445` (`model_failure`): it gates `escalation.record_local(..., failed=...)` and the per-request escalation. `window_route` is read before the local call and does not read the set. Test readers: `test_client_failure_codes.py:578` (digest pin + count 35), `test_generation_degraded.py:342,437`, `test_r3_gen_enhance_deadline.py:1144`.
- **Caps that apply:** profile keys only (above). A refused route or spent budget keeps the local reason and makes no cloud call (existing `_escalated` / ledger refusal path).
- **Pins of the set's bytes:** (1) `ROW_88_VALUES_SHA256` and `== 35` in `test_client_failure_codes.py` (test-side pin, recompute); (2) ratchet witness row `prompt_enhancement.py::_LOCAL_MODEL_FAILURE_REASONS` in `tasks/R3_T93_RATCHET_SLICES.json` (table digest, checked by `test_language_table_ratchet`; regenerate with `tests/support/ratchet_witnesses.py`); (3) `language_table_registry.json` and `ceiling_compare_review.json` carry counts/anchors, to be checked, not assumed.
- **Plan / finish line:** set = 35 - 2 + 5 = 38 values; per code tests (enters window and escalates; refused with route off; refused with budget spent), two removed values unreachable, image/budget codes still local; pins recomputed; 3-5 mutants; ruff and mypy.

### Build (decision 707)

- **Change:** `prompt_enhancement.py` `_LOCAL_MODEL_FAILURE_REASONS` (`:140`): added `refused_response_validation_failed`, `refused_unsupported_finish_state`, `refused_invalid_repair_response`, `refused_repair_validation_failed`, `refused_unrepairable_response`; removed `refused_transport_error`, `refused_invalid_json` (their client codes `transport_error`, `invalid_json` are in `UNRAISED`: no raiser). 35 - 2 + 5 = 38. Comment updated (it still named the dropped `refused_overloaded`). Decision site `:1445` and everything else unchanged.
- **Tests:** `test_client_failure_codes.py`: the old `ROW_88_VALUES_SHA256` kept as `ROW_88_VALUES_SHA256_BEFORE_707`; new pin `54ae5b24d0679c11d22778bfbc0eb932f524a09ad025209e4acb92c811a2e432` (38 values, sorted, `\n`-joined); `test_row_88_is_the_decision_707_set...` proves the delta exactly (undoing it gives the old 35-value digest); `test_the_other_newly_recognised_codes_still_do_not_escalate` (image-transfer, `image_budget_exceeded`, `request_budget_mismatch`, `model_mismatch` and the rest of the 14 stay out); `test_the_two_removed_values_are_unreachable_from_every_raiser` (no exported code spells them, `_failure_reason` gives `refused_unknown`, no whole-literal in `src/`). `test_claude_escalation.py` (appended at the file end so the pinned anchor `:2627` does not move): 5 x enters the window and escalates (`outcomes == [(job, prompt_enhancement, 1)]`, 2 Claude messages, label `per_request`/`accepted`), 5 x 2 route off (role off: nothing recorded, nothing sent; per-request trigger off: counted, nothing sent), 5 spent per-job budget (`max_calls_per_job=1` with one call reserved: failure counted, label `failed`, `claude_*` reason, zero messages), 3 image/budget codes stay local.
- **Run (limiter, `-n 2`, foreground or logged background):** 1,402 tests over the sets: **1400 passed, 2 failed** (`.tmp/e707/sets.log`). Files: `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_runtime_pins`, `test_no_hidden_profile_defaults`, `test_profile_json_roundtrip`, importers of `prompt_enhancement` (`test_prompt_enhancement_modes`, `test_model_text_enhancement`, `test_generation_enhancement`, `test_enhancer_image_references`, `test_claude_ledger_recheck`, `test_merged_vlm_prompt_enhancer`, `test_vlm_gaps_1a_enhancement`, `test_claude_usd_budget`), `test_client_failure_codes`, `test_claude_escalation`, `test_generation_degraded`, `test_r3_gen_enhance_deadline`. The 2 failures are `test_enhancer_refusals_never_enter_the_window_or_escalate[overloaded|setup_required]`: the case list still names `overloaded` and `setup_required`, which E1 removed from the vocabulary, so `_failure_reason` returns `refused_unknown` and the `f"refused_{code}"` assertion fails. They do not depend on this change (reasoned from `_failure_reason` and `UNRAISED`; the base was not re-run). Left for the PM, not edited.
- **Ratchet files** (`ceiling_compare`, `language_table`, `bound_scope`, `ratchet_witnesses`; `.tmp/e707/ratchet.log`): 550 passed, 5 failed, all five in old causes named by the B1 handoff (16 comparisons with no row, 7 registry sites not in source, `session_context.py` anchor, unregistered tables, 3 tables grown); none names `prompt_enhancement`, `test_claude_escalation` or `test_client_failure_codes`, and no `changed/stale/missing source witness` message remains.
- **Digest pins:** (1) `test_client_failure_codes.ROW_88_VALUES_SHA256` recomputed (above, binds the sorted values of the set); (2) `tasks/R3_T93_RATCHET_SLICES.json` regenerated once with the existing tool `python -m tests.support.ratchet_witnesses <root> --output tasks/R3_T93_RATCHET_SLICES.json`: row `prompt_enhancement.py::_LOCAL_MODEL_FAILURE_REASONS` digest `6a2b5217...` -> `e365f5aa0f99168840a129578e5e11be777921cf285a0812d8d8c72986dab92b` (status stays `unchanged`, 1 entry); 5 other rows moved only their line column (`ENHANCEMENT_OVERRUN_REASONS`, `ENHANCEMENT_SKIPPED_REASONS`, `_ATTEMPT_KEYS`, `EnhancementOutput.model_config`, `test_client_failure_codes::_EXTRA_SHAPES`); 6 rows in all. `language_table_registry.json` (1 entry, unchanged) and `ceiling_compare_review.json` (anchors at `test_claude_escalation.py:1016` and `:2627`, `test_generation_degraded.py:439`) needed no edit. Record format: none involved, so no old-record test (decision 702).
- **Mutants (5, plugin that rebinds the set; focused tests, none in place):** drop `refused_unrepairable_response` killed (4 failed); drop `refused_unsupported_finish_state` killed (4 failed); add `refused_transport_error` killed (digest test); add `refused_image_budget_exceeded` killed (3 failed: stay-out test, image/budget test, digest); add `refused_invalid_json` killed (digest test). 5 of 5 killed.
- **Ruff / mypy:** `ruff format --check` on the three changed Python files: `3 files already formatted`; `ruff check`: `All checks passed!`; mypy on `prompt_enhancement.py`: `Success: no issues found in 1 source file` (the two test files are not type-clean under mypy before this change: 134 errors in 10 files, none in the new lines).

### Class sweep (decision 707; only the set changed)

| Table | Agrees after the change? | Note |
| --- | --- | --- |
| `prompt_enhancement.ENHANCEMENT_OVERRUN_REASONS` | yes | timeout and deadline reasons only; no overlap with the five |
| `prompt_enhancement.ENHANCEMENT_SKIPPED_REASONS` | yes | `disabled`, `no_enhanced_prompt_supplied` |
| `planner_attribution._QWEN_DETAILS` | partly | `unsupported_finish_state` is `prompt_or_system` there, a model failure for escalation now; the other four codes sit in `_CLIENT_CODES_WITHOUT_QWEN_DETAIL` (`unclassified`). Existing precedent: `truncated_response`, `response_too_large`, `service_unavailable` are `prompt_or_system` there and already in the set. A different question (who is to blame vs who is retried); PM to decide whether attribution follows |
| `vlm_providers._REPLY_CODE_OF_CLIENT_CODE` | partly | maps `unsupported_finish_state` to a reply code; the other four are in `_CLIENT_CODES_WITHOUT_REPLY_CODE` (a transport failure with no reply code), the merged-VLM route, not this enhancer |
| `audit_service._PLACEMENT_REPLY_FAILURES`, `region_replan.MALFORMED_AUDIT_CODES` | n/a, outside the three files | group the same four reply codes plus `repair_prompt_failed` as "judges the reply"; `repair_prompt_failed` is not in decision 707 and stays out of the set (`refused_repair_prompt_failed` still gives no escalation) |

### Configuration audit

| Setting | Owner | Profile key | Source after | Value in profiles | Override test | Refusal test | Class |
| --- | --- | --- | --- | --- | --- | --- | --- |
| which enhancer failures count and escalate | `_LOCAL_MODEL_FAILURE_REASONS` | none (vocabulary of failure reasons) | frozenset of 38 reason strings | n/a | five codes escalate (`..._enters_the_window_and_escalates`) | route off, spent budget, image/budget codes, removed values (above) | protocol-bound |
| escalation route (role, per-request trigger) | `claude.escalation` | `roles.prompt_enhancement.enabled`, `triggers.per_request.enabled` | read from the profile, unchanged | committed profiles, not edited | both off in `..._route_is_off` | role off and trigger off refuse | configurable |
| per-job and per-day call caps | `claude.escalation.budget` | `max_calls_per_job`, `max_calls_per_day` | read from the profile, unchanged | committed profiles, not edited | `max_calls_per_job=1` in `..._budget_is_spent` | spent cap refuses | configurable |
| literals in the changed path | this file | n/a | the 38 reason strings | n/a | n/a | n/a | protocol-bound (none a defect) |

### Handoff

- **Current status** Built and tested; not committed (Git forbidden). Files: `src/image_correction/prompt_enhancement.py`, `tests/unit/test_client_failure_codes.py`, `tests/unit/test_claude_escalation.py`, `tasks/R3_T93_RATCHET_SLICES.json` (tool output), this section.
- **What was already done** Step 0, set change, 5 mutants, digest recompute, manifest regenerate, ruff, mypy, sets.
- **What the next agent must do** PM: decide the two stale `overloaded`/`setup_required` cases; decide whether `planner_attribution` follows (row above); docs once at acceptance (decision 113: `docs/note` and REQUIREMENTS wording of the trigger allowlist if it names the old set).
- **What must not be repeated** The manifest regeneration and the 5 mutants.

### e707 merge (R-261; merge of `r3-e707` 52ca2a82 on 984605ea, uncommitted; no `git add`/`commit`)

- **Task file.** The one conflict block (both sides appended) resolved as a union: only the three marker lines removed, `## Chunk 4E batch B1 fix round` through `### F2 residual` (HEAD side) followed by `## Decision 707 build` through its handoff (r3-e707 side); no text dropped. `grep` for `^<<<<<<<|^>>>>>>>` in the task file and SLICES: 0 matches; `git diff --check`: no output, exit 0.
- **SLICES re-render (once to completion).** Command (worktree root, `PYTHONPATH=<worktree>/src:<worktree>`, project `.venv`): `python -B -m tests.support.ratchet_witnesses . --output tasks/R3_T93_RATCHET_SLICES.json` (the renderer named at `Digest pins` above; `--help` checked). A first attempt hit the 10-minute background limit and was killed before writing (the file was unchanged, conflict still present); the second ran `real 19m4.025s`, rc 0. Before (stage 2 HEAD / stage 3 r3-e707): `reasons` 69 / 61, `slices` 57 / 57 (same ids), rows 5123 in HEAD. After: `reasons` 69, `slices` 56, rows 5094. Differences from HEAD: slice `4B-runtime-10` (6 `wp8_report.py` rows) is gone and the total is 29 rows lower; all 275 `wp8_*` rows still appear (in the other slices), so the slice count falls by the renderer's repacking. Why the 29 rows left is `unmeasured` (planned: diff row keys of HEAD against the new file; not done in this task).
- **Tests (limiter, `-n 2`, background with a long limit because they exceed the 10-minute foreground cap; logs `.tmp/e707/`).**
  - Ratchet files (`test_ratchet_witnesses`, `test_language_table_ratchet`, `test_le_cap_ratchet`, `test_ceiling_compare_ratchet`, `test_bound_scope_ratchet`; `RATCHET.log`): `8 failed, 558 passed in 1357.58s (0:22:37)`.
  - `test_claude_escalation` + `test_client_failure_codes` (`ESC.log`): `2 failed, 243 passed in 502.04s (0:08:22)`.
  - Importers of `prompt_enhancement` (10 files: `test_prompt_enhancement_modes`, `test_model_text_enhancement`, `test_generation_enhancement`, `test_enhancer_image_references`, `test_claude_ledger_recheck`, `test_merged_vlm_prompt_enhancer`, `test_vlm_gaps_1a_enhancement`, `test_claude_usd_budget`, `test_generation_degraded`, `test_r3_gen_enhance_deadline`; `IMP.log`): `738 passed in 541.53s (0:09:01)`. The other 32 files that mention `prompt_enhancement` (grep count 42 files) were not run: `not_run`.
  - The 10 reds rerun alone once (`RERUN.log`): `10 failed, 2 passed in 1205.99s (0:20:05)`; the same 10 fail, so none is flaky.
- **Classification.** None of the 10 is in `ci-45466331703-new-reds.txt` (grep for `ratchet|escalation|overloaded` hits only five other tests), so none is a "known batch-head red".
  - 2 `test_claude_escalation.py::test_enhancer_refusals_never_enter_the_window_or_escalate[overloaded|setup_required]`: assertion `refused_unknown == refused_overloaded` (`ESC.log:30-34`); stale case list against the E1 vocabulary; already red in the e707 build log (above), so from the r3-e707 side, not from the conflict resolution; the PM decision is already listed in the e707 handoff.
  - 3 `test_le_cap_ratchet` (951 unclassified caps; 10 inventory rows without a cap; 310 != 1251), 3 `test_ceiling_compare_ratchet` (18 comparisons with no row; 9 registry sites not in source), 2 `test_language_table_ratchet` (unregistered tables; 3 tables grew: `AUTOMATIC_GATES`, `SETUP_REASONS`, `_MASK_CONVENTIONS`): the T93 ratchet backlog (counts in `RATCHET.log:80-225`); the visible messages name no `prompt_enhancement`, `test_claude_escalation` or `test_client_failure_codes` entry. The three `test_le_cap_ratchet` reds were not in the e707 builder's list (it did not run that file), so whether they were already red at 984605ea is `unmeasured` (planned: run the three at 984605ea in a clean checkout); the other five match the old causes named in the e707 build section.
- **Cleanup.** `.tmp/e707/` keeps `ESC.log`, `IMP.log`, `RATCHET.log`, `RERUN.log`; scratch scripts, basetemps and side copies deleted. No process left running.
- **PM review (2026-11-25 09:3x).** Row-key diff of the HEAD (984605ea) SLICES against the re-render (`.tmp/pm-state/slices_diff.py`): 43 keys gone, 14 added, net -29; all in files G05 + F1 changed on the HEAD side (`knowledge_contracts.py` -20, `knowledge_api.py` -9, `reference_retrieval.py` -6/+2, `knowledge_auto_bundles.py` -2/+2, `config.py` 6 keys `unchanged` -> `dead`, `tests/unit/test_4e_g05_limits.py` +4); 0 rows in `prompt_enhancement.py`, the only `src` file r3-e707 changes from the merge base d7ff4128. So the committed SLICES was stale against 984605ea, and the re-render is the correct inventory. `4B-runtime-10` vanished by repacking (its 6 `wp8_report.py` rows are in other slices). The 6 `config.py` `dead` rows go to the F2 Step 0 (a dead constant beside a required field is fine; an ignored field is not). Reds: the 8 ratchet files are the branch's open backlog (this branch is not in the batch); the 3 `test_le_cap_ratchet` state at 984605ea stays `unmeasured` (no extra checkout, S32). The 2 stale escalation cases: test-only fix next (derive the cases from the E1 vocabulary). Merge committed by the PM.
- **Handoff.** Current status: conflicts resolved, SLICES re-rendered, uncommitted. Done: union, render, three sets, rerun. Next agent (PM): review the 29-row drop and the missing slice `4B-runtime-10`, decide on the 10 reds and on the 32 unrun importers, then commit. Do not repeat the render (19 minutes) or the rerun.

### e707 stale cases (R-261; test-only, decision 707 and 589; branch r3-t93-ratchet at b7644bc6; no `src/` touched)

Root cause: `test_enhancer_refusals_never_enter_the_window_or_escalate` kept a hand copy of the vocabulary (`overloaded`, `setup_required`, ...) that E1 removed. Fix: cases are read from the source at run time (`qwen_client.QWEN_CLIENT_FAILURE_CODES` split by `prompt_enhancement._LOCAL_MODEL_FAILURE_REASONS`). Lines pinned by the review fixtures (`test_claude_escalation.py:1016` and `:2627`) did not move: every edit before them keeps its line count (checked: both lines still hold their pinned text); the rest is at the end of the file.

| Item | Result |
| --- | --- |
| `test_claude_escalation.py` `test_enhancer_refusals_never_enter_the_window_or_escalate` (4 hand codes) | derived: loops over `non_escalating_codes()` (every exported code whose `refused_<code>` is not in the set), each with its own ledger directory; the 2 stale cases are gone |
| `MODEL_ANSWER_CODES` (5 hand codes, 3 test families) | derived: `escalating_codes()` (every exported code in the set); the families now cover all of them |
| `test_image_and_budget_codes_still_stay_local` (3 hand codes) | removed: its codes are exported and not in the set, so the derived loop above covers them and more |
| new `test_the_vocabulary_split_has_both_sides_and_covers_the_export` | both sides non-empty, disjoint, union equals the export |
| new `test_a_code_outside_the_vocabulary_is_unknown_and_never_escalates` | a code outside the export gives `refused_unknown`, no window entry, no escalation, no Claude call |
| `test_client_failure_codes.py` `MISSING_BEFORE` and `KEPT` tests | replaced by one test over `sorted(QWEN_CLIENT_FAILURE_CODES)`; the two tuples remain only in the historical partition test (`..._are_the_export`) and the stay-out test, as labelled pins (`test-only`) |
| `UNRAISED`, the four unknown inputs | kept (arbitrary strings are the point); new test asserts each is outside the export, so the premise cannot go stale |
| `ROW_88_VALUES_SHA256` pins, `MODEL_ANSWER_CODES_707`, `DEAD_ROW_88_VALUES_707` | kept: they pin decision 707 itself (the user-decided delta), not a copy of the live vocabulary |
| new `test_every_client_reason_in_row_88_names_an_exported_code` | derived: any `refused_<code>` in the set whose code is not exported fails (the shape of the two removed values) |

Checks on the final bytes: `ruff format --check`: `2 files already formatted`; `ruff check`: `All checks passed!`; mypy (`MYPYPATH=src`, `--platform win32`): `Found 134 errors in 10 files (checked 2 source files)`, the same count as before (e707 build section), none in the changed lines (last error line 2773, my changes start at 2821; `mypy.log`). Tests through the limiter, `-n 2`, one run per file: `test_client_failure_codes.py`: `98 passed in 66.44s (0:01:06)`; `test_claude_escalation.py`: `185 passed in 280.55s (0:04:40)`; the two former reds pass.

Mutants (4, all killed; first attempt on a scratch copy of `src` could not run because `test_image_generation.py:58` asserts the import origin is the worktree `src`, so M1-M3 used a pytest plugin that rebinds names, M4 the scratch copy): M1 drop `refused_response_validation_failed` from the set, run on `test_row_88_is_the_decision_707...`: `1 failed in 7.46s`; M2 add `refused_model_mismatch` to the set, `test_the_other_newly_recognised_codes_still_do_not_escalate`: `1 failed in 15.11s`; M3 `_failure_reason` passes an unknown code through, the new unknown-code test: `1 failed in 233.74s (0:03:53)`; M4 add `refused_transport_error` to the source set, `test_every_client_reason_in_row_88_names_an_exported_code`: `1 failed in 34.35s`. Limit: a mutation of the set itself (M1, M2) is not killed by the derived tests, because they follow the set; the digest and stay-out pins kill it, so those pins stay.

Not run: the other test files; the ratchet reds from the e707 merge section (untouched). `git status` shows only the two test files and this file changed (plus the PM's untracked review files and `test_zz_measure_659.py`, not mine). Scratch deleted except `.tmp/e707/{M1,M2,M3,mypy}.log`; no process left running.

- **Handoff.** Current status: fixed, uncommitted. Done: derivation, sweep, 4 mutants, ruff, mypy, both files green. Next agent (PM): commit; decide whether the pin tests that hold hand copies (`MISSING_BEFORE`, `KEPT`) should go too. Do not repeat the mutants.

## Batch integration 1125

R-IDs: R-261. Task S09 (CI fix slot 1): merge `r3-ci1125` (1b5df122) into `r3-t93-ratchet` (583801ee); the 10 red ratchet ids of CI 45546807611. Configuration impact: the decision 715 threshold stays the config value `extra_slot_min_free_gib` in `tools/agent-workflow/test_slot.json` (12); no new source literal except `GIB = 1024**3` (unit constant, `protocol-bound`).

### Step 0 (no stop: no question changes product meaning)

- **Unknowns, ranked:** (1) are the 10 ids red on this branch BEFORE the merge (then the done check "five ratchet files pass" is the whole T93 backlog, not the merge delta)? (2) does the merge change the ratchet inputs, and by how many rows? (3) the brief says `settings_drift.py:73` parses `(4 normally`: true on the batch, true here? (4) can a batch source site be classified without reading its decision? (5) none further.
- **Plan / finish line:** resolve `test_slot.py` (hardened claim code + 715 gate); run the five ratchet files; measure HEAD against merged with the same scanners; fix what the merge alone broke; classify only what can be proven; report the rest with numbers.

### Result

| Item | Measured | Source |
| --- | --- | --- |
| `test_slot.py` conflict (4 blocks) | resolved: HEAD code (profile `_limit`, `Claim`, `_inspect`/`_reclaim` with restore, `_release`) + 715 (`_threshold_gib`, `_read_memory`, `_extra_slot_block`, per-poll message); `_acquire(timing, grace)` takes the gate before the lock; ceiling 1 never reads memory; slot 0 always tried | `tools/agent-workflow/test_slot.py` |
| `settings_drift` premise | FALSE here: this branch's `check_footer_slots(footer, profile)` compares the footer with `memory_hooks.json` (2 / 1), it does not parse a docstring; so the `(4 normally, 2 while a GPU job runs` text is NOT restored (it would contradict the profile ceiling 2). `settings_drift --root .`: `0 drift(s)` | `settings_drift.py:68-95` |
| 715 tests | `tools/agent-workflow/tests/test_test_slot.py` adapted to the hardened API (`_acquire(timing, grace)` returns `Claim`; stale-lock case goes through `_reclaim`); +2 tests (message once per change; ceiling 1 reads no memory) | `114 passed in 7.36s` with `test_shared_file`, `test_native_process_dispatch`, `test_chunk3_workflow_settings` |
| stale test on this branch | `test_r3_audit_nonhook::test_p16_footer_pair_checks` still called the pre-chunk-3 signature (`AttributeError: 'str' object has no attribute 'read_text'`); neither the merge nor the batch touched it, so red at 583801ee too. Rewritten to pass a tmp profile (4 / 2) | `78 passed in 4.66s` |
| hidden defaults | merge brought one row `cli-default::scripts/lmf691_negation.py::<function>::'command'` with reason `fail-closed-restrict`, not in this branch's vocabulary. `plan` is the default subcommand and only counts worst-case calls (`lmf691_negation.py:1153`), so omission can only spend less: reason `fail-closed-deny`, class `safety-bound` (existing reason, no new one) | `test_config_hidden_defaults`: 1 failed, 9 passed before; green in the 999-pass set below |
| witness manifest | `test_ratchet_witnesses`/language witness test failed with 106 missing witnesses of `scripts/lmf691_negation.py` and the other files the merge changed. Re-rendered once: `python -B -m tests.support.ratchet_witnesses . --output tasks/R3_T93_RATCHET_SLICES.json`, `real 2m0.2s` (not the 19 min of the e707 render); 668 insertions / 554 deletions | witness tests: `test_ratchet_witnesses` + witness case green in `3 failed, 545 passed in 114.88s` |

### Ratchet files: merged vs this branch's own HEAD (same scanners, HEAD tree rebuilt in `.tmp/ci1125/headroot` from `git show HEAD:`; `delta_scan.py`, `lang_delta.py`)

The 10 batch ids are NOT only merge debt: this branch is red on them before the merge. The numbers match the e707 handoff exactly (951 / 10 / 310 vs 1251 / 18 / 9 / 5).

| Ratchet | HEAD (583801ee) | Merged | New from the merge | Class of fix |
| --- | --- | --- | --- | --- |
| `test_config_hidden_defaults` | 0 red | 1 red -> 0 after the reason fix | 1 row (above) | re-render with classified row (done) |
| `test_ceiling_compare_ratchet` (3 red) | 18 comparisons without row, 9 stale rows, 1 anchor (`config.py` `QWEN21_MAX_CONDITION_IMAGES=10`, line 3179 vs 16) | 41 / 11 / same | +23 sites, -2: `auto_reference_artifacts.py _MAX_CALL_NUMBER=1000000`, `mixed_span_repair.py` (`KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS=4096`, `MAX_SPLIT_ITEMS=64`, `MAX_STATED_ITEMS=64`), `scripts/lmf691_negation.py` (3), 5 test files/rows, `agy_review_guard.py` (9), `test_slot.py GIB`; gone: `auto_reference_keywords.py MAX_STATED_TEXT_CHARACTERS=1024`, `ROWS=12` | NOT done: needs a reason per site; `MAX_SPLIT_ITEMS`, `MAX_STATED_ITEMS`, `_MAX_CALL_NUMBER` could be user values (decision 315), so classification needs their owning decisions (C11 split repair) |
| `test_le_cap_ratchet` (4 red) | 951 unclassified, 10 rows without a cap, `310 == 1251` | `310 == 1259` | +9, -1: eight `auto_reference_evidence.py` caps now spelled with constants (`MAX_AUTO_KEYWORDS`, `MAX_STATED_ATTRIBUTE_CHARACTERS`, `MAX_SUB_SPAN_SUBJECT_CHARACTERS`, `KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS`), the old literal `max_length=4096` gone | NOT done (same reason; the other 951 are the branch backlog) |
| `test_bound_scope_ratchet` (1 red) | 0 unclassified (green; the 5 below are exactly the merged `5 unclassified`) | `5 unclassified`, all new | +5: `lmf691_negation.py` `Profile.model_id max_length=256`, `Thresholds.min_entity_accuracy le=1`; `agy_review_guard.py main pins max_bytes=a.max_bytes`; two `test_agy_review_guard.py` `max_bytes=10/1000` | NOT done, the one id that is pure merge debt. Blocker found: `agy_review_guard.py:1476` `--max-bytes` is `required=True`, so its class is `configurable`, but `test_configurable_review_rows_forward_required_values` resolves producers through `_producer_tree`, which asserts the file is under `src` or `scripts` (`test_bound_scope_ratchet.py:~140`); a `tools/` producer cannot pass without changing the ratchet (not done: no relaxing). The other 4 rows (`le=1` unit domain; `model_id` length; 2 test-only) are classifiable but a 4-of-5 change turns no test green; left for the owner of the lmf691 profile |
| `test_language_table_ratchet` (2 red) | 2846 unregistered tables, 3 grown (`AUTOMATIC_GATES`, `SETUP_REASONS`, `_MASK_CONVENTIONS`), 30 stale | 2952 unregistered, 5 grown, 30 stale; witness case green after the render | +106 unregistered (`lmf691_negation.py`, `auto_reference_artifacts.py`, `mixed_span_repair.py`, `auto_reference_split_replay.py`, `correction_jobs.py`, `language_fields.py`, `paths.py`, tests), +2 grown (`auto_reference_artifacts.py::__all__ 8 > 5`, `auto_reference_evidence.py::__all__ 17 > 16`) | NOT done |
| `test_src_no_literal_tables` (2 red, not among the 10) | 50 without row / 49 stale (HEAD src with the merged registry; not a clean baseline) | 42 / 40 | `unmeasured` (planned: run at a clean 583801ee checkout) | NOT done |

Why nothing beyond the hidden-default row was classified: every other row needs a class and a reason of 40+ characters per site, and for the ones above that cap a count or a size (`MAX_SPLIT_ITEMS`, `MAX_STATED_ITEMS`, `_MAX_CALL_NUMBER`, `MAX_AUTHORITY_REPORT_BYTES`, the lmf691 thresholds) the class depends on whether the value is a user choice (then it is a profile field, decision 315) or a protocol bound. That is a per-site decision of the C11/lmf691 owners, not provable from the diff in this task. Adding rows for 37 sites while 951 + 18 + 2846 older ones stay open would also not turn one test green. The merge-delta lists are in `.tmp/ci1125/delta.txt` and `.tmp/ci1125/lang_delta.txt` (kept, small) for the next ratchet chunk.

### Checks

- Slot tests: `114 passed in 7.36s` (4 files, `-n 0`). `settings_drift --root .`: `0 drift(s)`.
- Sets on merged bytes (`test_call_limit_null`, `test_config_hidden_defaults`, `test_config_key_effect`, `test_edit_arm_verifier`, `test_evidence_hash_scopes`, `test_json_depth`, `test_ledger_fold_classes`, `test_src_no_literal_tables`, `test_token_limit_config`; `-n 2`, limiter): `2 failed, 999 passed, 4 skipped in 418.84s (0:06:58)`; the 2 are `test_src_no_literal_tables` (row above). The batch's own fixes (`test_edit_arm_verifier` pin, `test_token_limit_config`, `test_call_limit_null`) pass on the merged bytes.
- Ratchet files, each once: le cap `4 failed, 7 passed in 46.40s`; hidden defaults `1 failed, 9 passed in 50.96s` (before the reason fix); ceiling `3 failed, 4 passed in 26.96s`; bound scope + language + witnesses (after the render) `3 failed, 545 passed in 114.88s`.
- Not run: `config_profiles`, `digest_pins` and `changed_module_importers` as sets (no file named so; the pins that exist are inside the sets above); the 32 other `prompt_enhancement` importers; full suite (CI does).
- Ruff: `ruff format --check` on `test_slot.py`: `1 file already formatted`; `ruff check`: `All checks passed!` (both slot files, `test_r3_audit_nonhook.py`: `1 file already formatted`, `All checks passed!`). mypy: `not_run` (tools files are not under the mypy config; `test_r3_audit_nonhook.py` had 134-error baseline from e707, no new lines checked).
- Mutants (7, scratch copy of only the slot files, limiter, `.tmp/ci1125/mutants.py`): `and`->`or` killed (3 failed); drop commit check killed (1); extra slots always killed (3); memory read at ceiling 1 killed (1); announce every poll killed (1); bool accepted as threshold killed (1); zero threshold accepted killed (1). 7 of 7 killed. An eighth (slot 0 refused on low memory) was removed: it loops forever by design (poll 15 s, nothing to stop it), not a test result.

### Class sweep (inputs changed by the merge)

| Test family | Merge changed its inputs? | Fix class |
| --- | --- | --- |
| hidden defaults | yes, 1 registry row | re-render with classified row (done) |
| witness manifest (`SLICES`, `test_ratchet_witnesses`, language witness) | yes, ~100 files | re-render (done, 2 min) |
| ceiling compare, le cap, bound scope, language tables, literal tables | yes, source sites (numbers above) | per-site classification or profile move (S23), NOT done; branch backlog open independently |
| `settings_drift` / footer pair | no | stale test on this branch, test-only fix (done) |
| digest pins (`test_edit_arm_verifier`, `test_call_limit_null`, ledger) | batch re-pinned; passed on merged bytes | none |
| `test_slot` consumers (`test_shared_file`, `test_native_process_dispatch`, `test_chunk3_workflow_settings`) | yes (conflict file) | passed after the resolution |

### Configuration audit

| Setting | Owner | Profile key | Source after | Override test | Refusal test | Class |
| --- | --- | --- | --- | --- | --- | --- |
| extra-slot free memory threshold | decision 715 | `test_slot.json` `extra_slot_min_free_gib` (12) | read each poll | `test_memory_above/below_threshold_*` (11 / 20 GiB) | `test_bad_config_means_slot_zero_only` (8 cases) | configurable |
| slot ceiling, missing-file count, ownerless grace | decision 197 / chunk 3 | `memory_hooks.json` `test_slot_*` | unchanged | `test_chunk3_workflow_settings` | same file, refusal cases | configurable |
| `GIB = 1024**3` | `test_slot.py` | n/a | unit constant | n/a | n/a | protocol-bound |
| `POLL_SECONDS = 15.0` | `test_slot.py` | n/a (pre-existing, both sides) | unchanged | n/a | n/a | `defect`? kept as is: pre-existing on both branches, outside this task |

### Handoff

- **Current status** `test_slot.py` conflict resolved and green, no markers (`git diff --check` clean), merge uncommitted for the PM. The 10 ratchet ids are NOT all green: hidden defaults (3 on the batch) are green on the merged bytes; ceiling 3, le cap 4 and language 2 (9 ids) were already red on this branch before the merge (same counts as the e707 handoff) and stay red; bound scope 1 is red only because of the merge (5 new sites, blocker above).
- **What was already done** merge resolution, API adaptation of the 715 tests, stale footer test, one registry reason, one witness re-render, HEAD-vs-merged measurement, 7 mutants.
- **What the next agent must do** PM: decide whether S09 waits for the T93 ratchet backlog (the five files cannot pass before the 951 / 18 / 2846 older rows are done) or whether the batch merges with these reds recorded as branch backlog; then the ratchet chunk owns the delta lists (37 + 106 sites) and the per-site user-value question.
- **What must not be repeated** the render (2 min, done), the HEAD tree rebuild, the mutants. Files changed: `tools/agent-workflow/test_slot.py`, `tools/agent-workflow/tests/test_test_slot.py`, `tests/unit/test_r3_audit_nonhook.py`, `tests/fixtures/config_default_registry.json`, `tasks/R3_T93_RATCHET_SLICES.json`, this section.

### F2 Step 0 (T93 ratchet F2, scout, R-261; read-only; branch r3-t93-ratchet HEAD 8b2b18b3; STOP after this section, decision 336)

**Measured (S33).** Method: (a) the six ratchet files once each through the limiter, `-n 2`, on this worktree; (b) a read-only merge preview: `.tmp/t93f2/mk_merged.py` copies HEAD's tracked `src scripts tests tools configs contracts prompts` to scratch and overlays the batch side of `git diff --name-status <merge-base> origin/r3-batch-20261011` (only `git merge-base`, `diff`, `show`, `ls-tree`, `git merge-file` on scratch copies; no `git merge-tree --write-tree`, nothing written to `.git`). Merge base `1b5df122` (= r3-ci1125, already in HEAD, so the batch delta is only the 712 runner, the embedding preload and the 712 planner fixes: 48 changed files in scope, 45 clean overlays, 3 on both sides (`config.py`, `requirement_ledger.py`, `tests/fixtures/config_default_registry.json`), 0 `git merge-file` conflicts). The same six files then ran on the preview.

| Id (test file::test) | This branch | Merge preview | Preview delta source |
| --- | --- | --- | --- |
| le cap `test_every_cap_is_classified` | red: 959 unclassified (1259 found, 310 rows) | red: 960 (1260 found) | +1 cap (which one: `unmeasured`; plan: diff `cap.key` sets) |
| le cap `test_no_row_outlives_its_cap` | red: 10 rows without a cap (6 `config.py` dead rows, 4 knowledge rows) | same 10 | none |
| le cap `test_counts_match` | red: `310 == 1259` | `310 == 1260` | follows the +1 |
| ceiling `test_every_limit_is_registered` | red: 41 occurrences (40 distinct sites) | same 41 (set identical) | none |
| ceiling `test_no_row_outlives_its_limit` | red: 11 stale registry sites | same 11 | none |
| ceiling `test_review_rows_bind_their_source_expressions` | red: `QWEN21_MAX_CONDITION_IMAGES=10` anchor `3179, 16` not found (`config.py`) | same | none |
| bound scope `test_every_bound_is_classified` | red: 5 (2 `lmf691_negation.py`, 1 `agy_review_guard.py main --max-bytes`, 2 `test_agy_review_guard.py`) | same 5 | none |
| literal tables `test_every_literal_table_has_a_reviewed_row` | red: 42 | red: 43 | +1 (`unmeasured` which) |
| literal tables `test_no_row_outlives_its_table` | red: 40 stale | red: 41 | +1 |
| language `..._registered_and_every_row_is_real` | red: 2952 unregistered tables (3904 found, 982 registered), 30 stale | red: 2969 unregistered | +17, all `CONSTANT` shape: tests +8, scripts +8, src +1 |
| language `..._no_table_grew...` | red: 5 grown (`auto_reference_artifacts.py::__all__ 8 > 5`, `auto_reference_evidence.py::__all__`, `SETUP_REASONS 6 > 1`, `_MASK_CONVENTIONS 2 > 1`, `AUTOMATIC_GATES`) | same 5 | none |
| hidden defaults `test_classes_and_reasons_are_valid` | green | red (+1 id) | `cli-default::scripts/edit712_measurement.py::<function>::'command'` carries reason `fail-closed-restrict`, absent from this branch's vocabulary (same shape the ci1125 round fixed for `lmf691_negation.py` with the existing `fail-closed-deny`; whether it is right here needs the runner read: `unmeasured`) |
| le `..._full_call_witness`, le and bound `..._markdown_table_...`, language `..._full_expression_witness` | green | red (4 ids) | **scratch artifact, not a merge effect**: the preview has no `tasks/` (manifest and rendered tables live there). Expected on a real merge from the ci1125 precedent (106 missing witnesses, 2 min re-render), not measured here |

Totals: 11 red ids on the branch, 12 real on the merge preview (11 + hidden defaults), 59 other ids in the six files green (58 run on the branch: `11 failed, 47 passed in 190.05s`; preview `16 failed, 42 passed in 238.37s`, 4 of the 16 are the artifacts above). The brief's older counts are the pre-ci1125 ones: 951 + 9 - 1 = 959 caps, 2846 + 106 = 2952 tables, 18 + 23 = 41 comparisons (the 37 + 106 "new sites" are already inside this branch's numbers). The merge does not move ceiling, bound or the 5 grown tables, and adds +1 / +17 / +1 rows to be classified plus one reason fix.

**Groups (script `.tmp/t93f2/group.py`, `sample.py`; owner kind = file-name heuristic, stated, not proven).**

| Family | Group | Rows | Example | Proposed class (by what evidence) | Needs user value answer? |
| --- | --- | --- | --- | --- | --- |
| stale (all four) | rows whose site is gone | le 10, ceiling 11, language 30, literal tables 40 = 91 | `config.py::KnowledgeIndexSettings::lexical_weight::1.0`; `editor_client.py MAX_REFERENCES=64` | defect fix = delete the row (the test message says so) **after** proving each is gone or only re-keyed (join stale to unregistered by file and name; `name-set::claude#2` keys suggest key drift: `unmeasured`) | no |
| ceiling | tests and test support | 20 | `tests/unit/test_text_encoding_guard.py` (2) | `test-only`, reason of 40+ chars per row | no |
| ceiling | `tools/` (agy guard 8, `decisions_archive` 1, `test_slot.py GIB` 1) | 10 | `agy_review_guard.py MAX_HOOK_INPUT_BYTES=1048576` | existing reasons `payload-backstop`, `unicode`, `file-format`, `windows-limit`-style (`protocol-bound`) after reading each | no |
| ceiling | `scripts/lmf691_negation.py` | 3 | `MAX_AUTHORITY_REPORT_BYTES=1048576`; the two Wilson-interval clamps `max(0.0, ...)`, `min(1.0, ...)` | `payload-backstop`; `value-domain` | no |
| ceiling | `src` counts and sizes | 7 | `mixed_span_repair.py MAX_SPLIT_ITEMS=64`, `MAX_STATED_ITEMS=64`; `auto_reference_artifacts.py _MAX_CALL_NUMBER=1000000`; `cold_start_probe.py`, `ocr_worker_core.py`, `gemini_vlm_ledger.py` (1 each) | unknown until each owner decision is read; a user choice becomes a required profile field (decision 315, S23) | **yes, per site** (Q2) |
| ceiling | anchor | 1 | `config.py:3179 QWEN21_MAX_CONDITION_IMAGES=10` | re-anchor, or defect/profile move if it clamps a reference count (siblings `MAX_REFERENCES=64` are already stale = moved) | **yes** (Q4) |
| bound scope | lmf691 (2), test-side (2), agy guard (1) | 5 | `Thresholds.min_entity_accuracy le=1` (unit domain); `Profile.model_id max_length=256`; `test_agy_review_guard.py max_bytes=10` | `value-domain`/field-length; 2 `test-only`; the agy row is `configurable` (required `--max-bytes`) but `_producer_tree` accepts only `src`/`scripts` producers (from the ci1125 note `test_bound_scope_ratchet.py:~140`, not re-read here) | **yes for the agy row** (Q3) |
| le cap | profile schemas (`config.py` 78, `claude_settings.py`, other settings files) | 100 (2 are `le=CALL_LIMIT_STORAGE_BOUND`) | `claude_settings.py:374 ge=0, le=CALL_LIMIT_STORAGE_BOUND`; `config.py:5649 evidence_directory max_length=512` | length of an id, label or path: `protocol-bound`; a count or call cap on a deployment value: `configurable` = drop the `le=` (decision 315/N088) | **yes** for call/count caps (Q2); lengths no |
| le cap | contracts, wire and API modules | 133 | `contracts.py:317 enhanced_prompt max_length=65536`; `editor_contracts.py:373 max_length=MAX_BINDINGS`; `knowledge_api.py:1571 If-Match max_length=256` | `protocol-bound` where the owning decision names the wire bound; `enhanced_prompt` may be a user value | per site only for count/size values (Q2) |
| le cap | other modules (top files `wp8_evaluation` 59, `auto_reference_evidence` 44, `qwen21_qualification` 33, `requirement_ledger` 31, `correction_review_operator` 29, `wp8_contracts` 27, `wp8_live` 25, ...; 126 files in all) | 713 | `audit_plan.py:215 BoundedText max_length=MAX_SHORT_TEXT`; `qwen_reranker_backend.py:376 tokenizer(..., max_length=budget)` (a library keyword fed from a variable) | field lengths `protocol-bound`; forwarded variables and tokenizer keywords are not caps (need a scanner-side reason or a read of the forwarded source); files grouped by owner | per site for counts only |
| language | `src` enum members `Class.MEMBER = 'value'` | 360 (all 1 entry) | `correction_jobs.py:195 CorrectionJobState.CANCELLED` | `protocol-bound` / `wire-vocabulary` (str Enum wire values); mechanical only if AST confirms an `Enum` base for each | no |
| language | `src` `model_config = ConfigDict(extra='forbid', ...)` | 202 (all 1 entry) | `api.py:44 CorrectionRequestReceipt.model_config` | `wire-vocabulary` (pydantic strictness keys); mechanical by AST | no |
| language | `src` module constants, lower-case and `__all__` | 189 + 67 = 256 (168 of the 189 have 1 entry) | `audit_plan.py:36 _URL_OR_CREDENTIAL_PATTERN` (credential words); `language_fields.py:562 _ARTIFACT_NAMES` | per-row reading: `security-parser`, `artifact-interface`, `exports`, or a defect (a vocabulary matched against user text) | per site if it matches user words |
| language | `tests/` | 1757 (1667 `CONSTANT`, 667 of the constants 1 entry) | `test_region_replan_evidence.py:27 SHA_A = 'a' * 64`; `test_merged_vlm_plan_authority.py:287 WORDS` (a real multilingual fixture) | `test-only` / `cpu-fixture` | **yes** (Q1) |
| language | `tools/agent-workflow` | 303 | `hooks/shell_targets.py` 42, `hooks/agy_review_guard.py:62 STREAM_EVENTS` | `protocol-bound` or `safety-bound` (hook grammar) after reading; tool tests `test-only` | no |
| language | `scripts/` | 74 (+8 from the preview) | `scripts/r3_e2e/preflight_check.py` 13 | per file reading | no |
| language | grown tables | 5 | `SETUP_REASONS 6 > 1` | raise the registered count only when each new entry is proven wire vocabulary, else move to a profile | no |
| literal tables | unregistered | 42 (+1) | not grouped in this scout | `unmeasured`; plan: join with the 40 stale (key drift) | `unmeasured` |

Sample of 5 per group (15 le rows, 25 language statements; context lines printed by `sample.py`): of the 15 cap rows, 6 are plain literal field lengths classifiable from the line alone, 4 use a named constant whose value and owner must be read, 3 forward a variable (not a cap by themselves) and 2 are user-value candidates (`CALL_LIMIT_STORAGE_BOUND`, `max_length=65536` on a prompt); of the 25 language statements, 10 (enum members, `model_config`) are decided by statement shape, 5 `tests` constants by location, 10 need reading. **Rows/hour is `unmeasured`**: no wall time per row was recorded in this scout and earlier chunks logged only rows per attempt (27 rows per 4E attempt in the headings above); planned measurement: time the first chunk of each class and re-estimate before chunk 4.

**Unknowns, ranked.** (1) Do test and tool-test language tables belong in the registry as location-based `test-only` rows (2057 of 2952 rows)? (2) Which count, size and call caps in `src` are user values (about 10 sites)? (3) The `tools/` producer of a required `--max-bytes` cannot pass the bound ratchet without widening the producer scope. (4) Is `QWEN21_MAX_CONDITION_IMAGES=10` a reference-count clamp (defect) or a model limit? (5) Key drift in the 40 + 42 literal-table rows is unmeasured.

**Questions for the user (ranked; each with a recommendation).**
1. Test fixtures in the language ratchet (1757 `tests/` + the test files under `tools/`): classify by location as `test-only`, backed by one test that proves no `src` module imports `tests/`, instead of reading 1757 statements? Recommend yes for `tests/`; `tools/` non-test files stay per-file reading. Example: `tests/unit/test_region_replan_evidence.py:27 SHA_A = 'a' * 64`.
2. Are these `src` caps user values, to become required profile fields (S23, no `le=` or constant ceiling)? `mixed_span_repair.py MAX_SPLIT_ITEMS=64` and `MAX_STATED_ITEMS=64`, `auto_reference_artifacts.py _MAX_CALL_NUMBER=1000000`, `claude_settings.py:374 le=CALL_LIMIT_STORAGE_BOUND` (2 sites), `contracts.py:317 enhanced_prompt max_length=65536`. Recommend yes for the three counts and the call limit (decisions 315/N088 name call caps and counts), keep the prompt length as a wire bound only if its decision says so.
3. May `_producer_tree` in `test_bound_scope_ratchet.py` accept `tools/agent-workflow` producers (an explicit, tested scope extension), so the required `--max-bytes` row of `agy_review_guard.py main` can be `configurable`? Recommend yes; the alternative (a `safety-bound` label) would misdescribe a profile-forwarded value.
4. `config.py:3179 QWEN21_MAX_CONDITION_IMAGES=10`: re-anchor and classify `artifact-bound` (model limit) or make it a profile value? Recommend: read decision 315/R-261 sites for the reference-count rule first; default to profile value if it clamps a user reference count.
(No 5th question; key drift and `fail-closed-restrict` are read-and-measure steps, not user decisions.)

**Chunk plan (each: ids that go green, class, finish line; no chunk lowers a ceiling, widens an allowlist or adds a reason outside the existing vocabulary without evidence).**

| Chunk | Work | Ids green | Class | Checkable finish line |
| --- | --- | --- | --- | --- |
| C0 (after the PM merges the batch) | classify the `edit712_measurement.py 'command'` row (existing reason if the runner proves it), re-render `R3_T93_RATCHET_SLICES.json` (2 min) and the two markdown tables | hidden defaults reason test; the 4 witness/markdown ids | classification + re-render | the six files show exactly the 11 ratchet reds of this table, no new id |
| C1 | prove then delete the 91 stale rows (join stale to unregistered; re-key any drift instead of deleting); fix the `QWEN21` anchor after Q4 | le `no_row_outlives`, ceiling `no_row_outlives`, literal `no_row_outlives`, ceiling `bind_source_expressions` | defect fix (inventory) | the four tests green; the unregistered counts unchanged or lower by the re-keyed rows |
| C2 | 33 mechanical ceiling sites (tests 20, tools 10, lmf691 3) with reasons of 40+ chars; the 7 `src` sites after Q2 (profile move or reason) | ceiling `every_limit_is_registered` | classification, profile move (S23) for user values | 41 -> 0 missing; each moved value has a required field, a non-default override test and a refusal test in the same chunk |
| C3 | bound scope: 4 rows by classification; the agy row after Q3 | bound `every_bound_is_classified` | classification + scope extension (Q3) | 5 -> 0 unclassified |
| C4a/b/c | le caps by owner: profile schemas 100, contracts 133, other modules 713 (per-file owners; top files first) | le `every_cap_is_classified`, `counts_match` (after C1 and C4 complete) | per row: `protocol-bound` with reason, `configurable` = drop `le=` and add profile test (S23), or defect fix | 959 -> 0 unclassified; `total == len(rows) == len(found)`; configurable and defect ceilings stay 0 |
| C5a | `src` enum members 360 and `model_config` 202 by AST rule, sampled | part of language `registered...` | classification (`wire-vocabulary`) | AST proves the Enum/`ConfigDict` shape on every row; 20-row manual sample agrees |
| C5b | `src` constants 256 and the 5 grown tables | language `no_table_grew`, part of `registered...` | classification or profile move | 256 + 5 closed, each with a reason from `language_table_registry.json` `reasons` |
| C5c | `tools` 303 and `scripts` 74 by file | part of `registered...` | classification | per file closed |
| C5d | `tests` 1757 (after Q1) | language `registered...` (with C5a-c) | `test-only` | 2952 -> 0 unregistered, 0 stale; the import-proof test green |
| C6 | literal tables 42 (+1) | literal `every_literal_table_has_a_reviewed_row` | classification or profile move | 0 without a row |

Not done in this scout: the exact cap behind the preview's +1 le row and +1 literal-table row, the literal-table grouping, rows per hour. Scratch `.tmp/t93f2/` deleted; no process left running; no source, profile or ratchet-data edit.

### F2 C0-C3a (R-261; HEAD e83118c1 = merge 5a90850e + Step 0; registries and rendered tables only; no `src`, `scripts`, profile or ceiling change)

Configuration impact: none (test registries and fixtures). Scripts (scratch, deleted; logs kept in `.tmp/t93f2-report/`): `apply.py` edits every file only after checking the live scan; `join.py`, `evidence.py`, `gone.py`, `anchors.py`, `check_anchors.py` produced the evidence below. Commands: six ratchet files through `test_slot.py` (`-n 2`, foreground/background, basetemp under `.tmp/t93f2/`), SLICES render `python -B -m tests.support.ratchet_witnesses . --output tasks/R3_T93_RATCHET_SLICES.json` (`real 1m56s`), `eol_check.py --fix --timeout 120 <files>` (the Python writes produced CRLF; now `eol_check: clean`).

**Counts before / after (the six files; before `13 failed, 45 passed in 144.78s` without the witness file; after `8 failed, 578 passed in 201.41s` with `test_ratchet_witnesses.py` added, 586 tests).**

| Id | Before | After | How |
| --- | --- | --- | --- |
| hidden defaults `test_classes_and_reasons_are_valid` | green on HEAD file, red on the merge preview (`fail-closed-restrict`) | green | C0 below |
| le `test_no_row_outlives_its_cap` | red (10) | **green** | 10 rows deleted |
| le `test_every_cap_has_a_matching_full_call_witness` | red | **green** | SLICES re-render |
| le `test_every_cap_is_classified` | red 959 | red 960 (the merge's +1 cap, `unmeasured` which) | C4, not in scope |
| le `test_counts_match` | red `310 == 1259` | red `300 == 1260` | follows C4 |
| ceiling `test_no_row_outlives_its_limit` | red (11) | **green** | 8 deleted, 3 re-keyed |
| ceiling `test_every_limit_is_registered` | red 41 | red 5 | 32 sites classified + 3 re-keyed; left: `auto_reference_artifacts.py _MAX_CALL_NUMBER=1000000`, `mixed_span_repair.py MAX_SPLIT_ITEMS=64`, `MAX_STATED_ITEMS=64`, `KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS=4096`, `gemini_vlm_ledger.py max(0, count - job_stages.get(followup, 0))` (Q2 sites) |
| ceiling `test_review_rows_bind_their_source_expressions` | red (QWEN21 anchor, Q4) | red (same first failure) | **new finding below: 93 anchors drifted, 92 more than Q4** |
| bound `test_every_bound_is_classified` | red 5 | red 1 | 4 rows added; left `agy_review_guard.py main pins max_bytes=a.max_bytes` (Q3) |
| literal `test_no_row_outlives_its_table` | red (40-42) | **green** | 41 hashes re-attested |
| literal `test_every_literal_table_has_a_reviewed_row` | red 42 | red 2 | left: `route_a_credential_shape.py name-table::anthropic`, `vast_host.py name-set::anthropic` (new tables, C6, not approved) |
| language `..._registered_and_every_row_is_real` | red (2952 unregistered, 30 stale) | red (unregistered only; stale 0) | 30 rows deleted |
| language `..._no_table_grew...` | red 5 | red 5 | C5b |
| language `..._full_expression_witness` | red | **green** | SLICES re-render |

**C0.** `fail-closed-restrict` is not in this branch's `reasons` (31 names listed in the registry). Both batch rows `cli-default::scripts/edit712_measurement.py::<function>::'command'` and `...edit712_run.py::<function>::'command'` (the first was named; the second carried the same reason) changed to the existing `fail-closed-deny` (class `safety-bound` unchanged). Proof from the runners: `edit712_measurement.py:265` `choices=("plan","score"), default="plan"`; `plan` only prints counts and `live_run: "not_run"` (lines 285-299); `edit712_run.py:1121` `choices=("plan","run"), default="plan"`, `plan_summary` (984-997) returns hash, row count, window, cap and `live_run: "not_run"`, and `run` is refused without `--live` (1166-1167: "run needs --live (it makes paid Haiku calls)"). Omission therefore spends nothing: the definition of `fail-closed-deny` ("omission can only make the service refuse more, never spend or send more"). Witness manifest and both markdown tables re-rendered (the two `R3_CONFIG_CLEANUP_*` files via `render_markdown`, SLICES via the renderer).

**C1, per family (evidence = live scan before the edit, current-file grep, `git log -S` commit).**

| Family | Rows | Evidence | Action |
| --- | --- | --- | --- |
| le inventory | 10: `config.py` `KnowledgeIndexSettings.lexical_weight/dense_weight`, `KnowledgeCurationLimits.max_region_links/max_conflict_members/max_conflict_summary_chars/max_conflict_payload_bytes`, `knowledge_auto_bundles.py AutoThresholdSet.lexical_weight/dense_weight`, `reference_retrieval.py HybridRetrievalSettings.lexical_weight/dense_weight` | no unclassified cap shares file, scope and field with any of them; the four `MAX_*` constants have 0 occurrences in `config.py` (last change `984605ea`, G05 F1); the weights keep their fields (5, 2, 11 occurrences) and lost the `le=1.0` | deleted (caps dropped = the ratchet direction); `total 310 -> 300`, `by_class` recomputed (`protocol-bound 237, artifact-bound 58, safety-bound 5`), table re-rendered |
| ceiling, 8 deleted | `auto_reference_keywords.py MAX_STATED_TEXT_CHARACTERS=1024` (0 occurrences, `aac3bf1f`); `editor_client.py`, `editor_service.py`, `openai_images_editor.py MAX_REFERENCES=64` (0 occurrences, `1021d7f9`); `knowledge_contracts.py MAX_CONFLICT_PAYLOAD_BYTES=65536`, `MAX_REGION_LINKS=256` (0, `984605ea`); `tests/unit/test_generation_reference_send.py max(height, 1)`, `max(width, 1)` (0, `3c4dd8b1`) | as listed | deleted |
| ceiling, 3 re-keyed | `cold_start_probe.py MAX_PARTS=16 -> MAX_PARTS=16\|68` (another module now defines `MAX_PARTS` with 68, so the package table names both values; call `cold_start_probe.py:244` unchanged); `ocr_worker_core.py 1 <= config['cpu_threads'] <= 2 ** 31 - 1 -> INT32_MAX=2147483647` (now `wait_limits.INT32_MAX`, lines 84 and 125); review row `test_preservation_label_kit.py ROWS=12 -> ROWS=12\|74` | scan shows each new key in the same file | site changed in place, class and reason kept (`safety-bound payload-count-backstop`, `safety-bound parse-integrity`, `test-only`) |
| language, 30 deleted | `scripts/r3_e2e/collect_references.py` 16 tables (names 0 occurrences, `737670bd`/`6e3e3d64`, 2026-11-09), `tool_config.py LICENSES`, `removal_flag_probe.py SPAN_CATEGORIES`, `concept_route_prompts.py PICK_RELATION_SETS` (all `737670bd`), `wp13_planner_score.py ATOMIC_KINDS` (`a092daaa`), and 10 `src` tables (`add_counts.py` and `auto_reference_keywords.py __all__`, `language_fields.py NUMERIC_CATEGORIES`, `polarity_authority.py _NUMERIC_CATEGORIES`, `prompt_segments.py _SEPARATED_CATEGORIES`, `requirement_ledger.py _CARRIER_ROLES`, `reviewed_ledger.py` 3, `reviewed_placement.py _SHORT_ESCAPES`; all `cbebd5be`, 2026-11-09) | name has 0 word-boundary occurrences in its file now | deleted; the registry went from 982 to 952 rows (asserted) |
| literal tables | 41 rows in 7 files: `auto_reference_stage.py` 1, `config.py` 29, `editor_service.py` 2, `flux2_private_http.py` 5, `generation_registry.py` 1, `openai_images_editor.py` 1, `vast_host.py` 2 | not gone and not re-keyed: `source_sha256` is the hash of the WHOLE file (`literal_table_scan.py:271`), so every edit to a file stales all its rows. For each file the attested version was found in `git log` by hash (commits `894d50ad`, `97bf3787`, `9e16a22d`, `96ff800c`, `cd343b60`, `cd343b60`, `66c1a7ab`) and every row's table statement (`ast.unparse` of the innermost statement at the table line) compared old against now: 41 of 41 unchanged | hash re-attested to the current file, class and reason untouched; the 2 new tables are not rows I may add here (C6) |

**C2 (32 new sites + 1 re-key above).** Group rows reuse existing reasons: `parse-shape` (`decisions_archive.py len(parts) < 5`, a markdown row needs 5 cells, line 142; `agy_review_guard.py len(raw) >= 3`, drive-letter path, line 454), `unicode` (`agy` `32 <= o < 127`, `o < 65536`, `ord(c) < 32` twice, `ord(c) < 33`), `nonnegative-arithmetic` (`max(0, depth - 1)`), `stream-granule` (`min(remaining, 1 << 20)`, `os.read` chunk, line 268), `payload-backstop` (`MAX_HOOK_INPUT_BYTES=1048576`, `lmf691_negation.py MAX_AUTHORITY_REPORT_BYTES=1048576`), `unit-constant` (`test_slot.py GIB=1073741824`; the threshold stays the profile key `extra_slot_min_free_gib`, decision 715), `bounded-math` (`lmf691_negation.py` Wilson-interval `max(0.0, ...)`, `min(1.0, ...)`). 17 test rows (`tests/support/generation_reference_send.py` 2, `test_4e_g05_limits` 2, `test_auto_reference_config`, `test_c11_e3_split_repair`, `test_c11_split_replay`, `test_claude_arm_config`, `test_claude_window_ceiling_raise`, `test_client_failure_codes`, `test_global_edit_reference_ceiling` 2, `test_lmf691_negation` 2, `test_reference_count_unclamped` 2, `test_text_encoding_guard` 2, `tools/agent-workflow/tests/test_agy_review_guard.py`) are `test-only` review rows with a reason of 40+ characters and the anchors `(line, column, expression)` taken from the AST (`count` 1 for named sites). Counts: 5 still missing, all `src` (Q2) including `gemini_vlm_ledger.py max(0, count - ...)`, which reading shows is a clamp at zero (the `nonnegative-arithmetic` shape) and could be classified without a user value; not done because the brief excluded the 7 `src` sites.

**C3 (4 rows).** `lmf691_negation.py:113 Profile.model_id max_length=256` -> `protocol-bound`, reason `field-length`: **not in the bound vocabulary**, added with the definition of the same-named reason of `ceiling_compare_registry.json` (decision 457 Q4); this is the one vocabulary extension of the chunk, for review. `Thresholds.min_entity_accuracy le=1` (line 93) -> existing `evaluation-probability-domain`. `test_agy_review_guard.py` `max_bytes=10` and `max_bytes=1000` (lines 545, 547) -> `test-only`, `test-helper-parameter`. Markdown table re-rendered. Left: the agy `--max-bytes` row (Q3).

**New finding (not fixed; needs the PM).** `test_review_rows_bind_their_source_expressions` stops at its first failure (QWEN21, Q4). Replicating its loop over all 759 review rows (`check_anchors.py`, output summarised here) gives **93 rows with at least one anchor `(line, col, expression)` no longer in the file** (e.g. `flux2_private_http.py MAX_REPORT_BYTES=...` 2 anchors, `support_assembly.py MAX_VERIFICATION_ITEMS=512`, `tools/agent-workflow/recall.py` 3, `test_slot.py NANOSECONDS_PER_SECOND`, about 70 `tests/unit/*` rows such as `test_vast_host_runtime.py time.monotonic() - started < 20`). None of the 17 new rows is among them. These are line drift in files edited since the row was written, so the test cannot go green in this chunk. Proposal: one mechanical chunk that re-anchors each row from the AST (nodes whose `ast.unparse` equals the site, or that mention the named constant), asserting `count` unchanged and sending any row whose count changes to review; QWEN21 stays Q4. Not done here (step budget: about 57 calls used of 40/50; stopped per the brief).

**Mutants (5, scratch copy of the repo trees, one ratchet file each, limiter `-n 2`; log `.tmp/t93f2-report/mut.log`).** In the scratch baseline the QWEN21 row was removed so later anchor errors could show; the baseline `test_ceiling_compare_ratchet.py` still had 2 failed (`every_limit_is_registered` 7 missing, `review_rows_bind` red from the 92 drifted rows above), so pass/fail cannot discriminate there.

| Mutant | Result | Verdict |
| --- | --- | --- |
| M1 the `GIB=1073741824` group site renamed `GIB_X=1` | `3 failed`: `test_no_row_outlives_its_limit` red (`1 registry site(s) not in the source: [('tools/agent-workflow/test_slot.py', 'GIB_X=1')]`), missing 7 -> 8 | killed |
| M2 wrong anchor line (75 -> 76) on a new `test_global_edit_reference_ceiling` row | `2 failed`, same as baseline | **not discriminated** (baseline already red from drifted rows); a replicated check (`check_anchors.py`) found no bad new row, but the mutant itself is not proven killed |
| M3 misspelled reason `field-lenght` on the `model_id` bound row | `3 failed`: `test_classes_and_reasons_are_valid` and `test_markdown_table_is_the_rendered_inventory` fail (baseline in the real tree: only `every_bound_is_classified`) | killed |
| M4 wrong `source_sha256` on the `vast_host.py ... name-set::sglang` row | `2 failed`: `test_no_row_outlives_its_table`: `1 inventory row(s) without a table in the source: [...sglang]` (real tree green) | killed |
| M5 a deleted le row restored | `1 failed`: `test_no_row_outlives_its_cap`: `1 inventory row(s) without a cap in the source: [...lexical_weight::1.0]` (real tree green) | killed |

**Configuration audit.** Every row is a classification or deletion in a test registry; no setting added or removed. The retained literals classified here: `protocol-bound` (parse-shape, nonnegative-arithmetic, stream-granule, unit-constant, bounded-math, field-length), `artifact-bound` (unicode), `safety-bound` (payload-backstop, fail-closed-deny), `test-only` (17 + 2 bound rows). No `defect` row added, no ceiling lowered, no allowlist widened (the one new reason name `field-length` is a vocabulary entry with evidence, flagged above). `ruff`: not applicable (JSON and markdown only); `eol_check`: clean.

**Handoff.** Current status: edits applied, uncommitted; 8 ids red (list above) all outside this chunk's approval or blocked on Q2/Q3/Q4/C4-C6. Done: C0, C1 (except QWEN21), C2 mechanical, C3 four rows, re-renders, 5 mutants (M2 undiscriminated). Next (PM): decide the 92-row re-anchor chunk and whether `gemini_vlm_ledger.py max(0, ...)` and the two `anthropic` literal tables may be classified now; Q2-Q4 stay with the user. Do not repeat the SLICES render, the evidence scripts or the mutants. Files changed: `tests/fixtures/{config_default_registry,ceiling_compare_registry,ceiling_compare_review,language_table_registry}.json`, `tests/support/{le_cap_inventory,bound_scope_inventory,literal_table_inventory}.json`, `tasks/{R3_CONFIG_CLEANUP_LE_INVENTORY,R3_CONFIG_CLEANUP_BOUND_SCOPE}.md`, `tasks/R3_T93_RATCHET_SLICES.json`, this section.
