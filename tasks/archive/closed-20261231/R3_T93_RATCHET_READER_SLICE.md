> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T93-RATCHET reader slice, R-261

Use the [slice manifest](R3_T93_RATCHET_SLICES.json) and the slice ID in your assignment. Each turn covers one slice. The freeze records 5,136 live occurrences and 30 dead registry keys. Review happens against the frozen bytes. A source witness establishes AST identity, and the reader establishes the class from the source and its consumer.

## Slice list

| Slice IDs | Cluster | Queue | Rows |
| --- | --- | --- | ---: |
| `4B-config-01` | C13 | Unregistered configuration declarations/calls | 90 |
| `4B-runtime-01`–`4B-runtime-10` | C13 | Remaining unregistered cap sites | 949 |
| `4B-existing-01`–`4B-existing-04` | C13 | Existing classified cap sites and full-call witnesses | 310 |
| `4C-scripts-01` | C25 | Script additions, dead keys and changed entry counts | 89 |
| `4C-runtime-01`–`4C-runtime-09` | C25 | Runtime additions, dead keys and changed entry counts | 816 |
| `4C-existing-01`–`4C-existing-10` | C25 | Existing equal-count table keys of every path, including test-tree and tool keys | 943 |
| `4D-tests-01`–`4D-tests-17` | C25 | Test-tree additions, changed counts and dead keys, including repeated keys | 1,698 |
| `4D-workflow-tests-01`–`4D-workflow-tests-02` | C25 | Workflow-test additions, changed counts and dead keys | 111 |
| `4D-tools-01`–`4D-tools-02` | C25 | Remaining tool additions, changed counts and dead keys | 160 |

Ranges contain at most 100 rows. IDs and contents come from key and occurrence order. Read a group by the row status, not by the path: `_groups_for` in `tests/support/ratchet_witnesses.py` sends every unchanged equal-count key to `4C-existing`. Group names route review work. The class depends on the actual consumer for every row.

## Read your slice

For example, from the assigned worktree in PowerShell:

```powershell
$manifest = Get-Content -LiteralPath tasks/R3_T93_RATCHET_SLICES.json -Raw | ConvertFrom-Json
$selected = @($manifest.slices | Where-Object id -eq '4B-config-01')
if ($selected.Count -ne 1) { throw 'Expected exactly one slice' }
$selected[0].rows | ConvertTo-Json -Depth 6
```

Each row is `[key, ordinal, line, entries, sha256, status, prior_reason_id]`. The manifest groups `rows` by slice and gives the cluster on each slice. `reasons[prior_reason_id - 1]` is the legacy `[class, reason]` pair, with legacy shorthand expanded. Unregistered rows have a null prior reason. Dead rows have null ordinal, line, entry count and digest. Read the legacy registry by key for earlier entry counts and other original fields.

- C13 keys retain the cap scanner's `file::scope::field::bound` format, including a `#N` suffix for repeated keys. Prefix `src/` to its file path when opening source. The separate ordinal is one because C13 already encodes repetitions in the key. The digest binds the whole canonical call, full annotation and every binding form of the names the callable and bound operands read, module-wide and ignoring scope: imports (including `*`), assignments, loop, `with`, comprehension, `except` and `match` targets, parameters (header with defaults and annotations), function and class definitions (body included), type parameters, attribute stores (`self.x = ...`, by chain and by `.x`), class members, and subscript stores. A name no form defines (builtins and `__file__`, `__cached__`, `__path__` excepted) makes the witness refuse the row. Limits the digest keeps: a parameter without a default takes its value from callers, which the digest does not read (its caller supplies the bound, so trace the callers); an enclosing `if`, `try` or other branch is outside the digest (open the enclosing block); a name rebound in another module is only as current as the import statement. Resolve the particular callee, imported constants, local shadowing and producer chain before classifying the row.
- C25 keys use `file::name`. The one-based ordinal addresses every emitted assignment/call in scanner order within that key. The digest binds the whole canonical assignment, annotation when present, or inline `maketrans` call, plus (only when the statement reads a bound name) the binding forms of those names as for C13; an unbound name makes the witness refuse the row. The enclosing branch is outside the digest. `entries` is the scanner count for that occurrence. Record complete membership and consumer meaning for changes of equal size as well as count changes.
- To check a moved source line, use `tests.support.le_cap_scan.scan_modules` with the C13 file path relative to `src`, or `tests.support.language_table_scan.scan_occurrences` with the C25 path relative to the repository. Then pass the records to `cap_witnesses` or `table_witnesses` in `tests.support.ratchet_witnesses`. Compare by `(key, ordinal)` and digest. A line shift alone may update the locator. A changed digest requires a delta review or a PM-approved slice refresh.
- C25 has eight occurrences across `tests/fixtures/precision_entrypoint_probe.py::raw`, `::backend` and `::plan`. Each occurrence gets its own disposition even when text or reason repeats. For a dead row, identify a deletion, moved key or changed AST form and cite the surviving source or supplied revision evidence. Leave the row unresolved when that evidence is missing.

## Classify and record

Open the full declaration or statement, then the consumer and the contract, artifact, or profile that governs it. Record the evidence at `file:line` and classify exactly once as `configurable`, `protocol-bound`, `artifact-bound`, `safety-bound`, `test-only` or `defect`. An ambiguous row remains pending with a concrete check and owner. Read source declarations in their applicable environment without loading live resources.

| Class | Required proof |
| --- | --- |
| `configurable` | A validated, required profile value reaches the actual consumer without a fixed source clamp. Record the producer, every forwarding step and non-default/invalid-or-missing witnesses. For arithmetic on a profile value, cite the derivation and record which part is protocol-bound, such as UTF-8 expansion. |
| `protocol-bound` | Name the implemented wire, schema, format, parser, state machine or mathematical domain and show the producer and consumer agree with the exact bound or membership. |
| `artifact-bound` | Name the immutable artifact and its pinned revision or format and demonstrate the requirement at the artifact consumer. |
| `safety-bound` | Describe the specific integrity or resource protection and the refusal behavior. Establish why the width or set serves that invariant. |
| `test-only` | Identify the fixture, test double, assertion or test-only schema and its actual caller. Check executable entry points and imports before using this class. |
| `defect` | Record the wrong result, governing requirement and proposed repair. Give the owning profile field or structural behavior, a passing non-default witness and a refusal test. Keep the finding outside admitted rows until the repair. |

Prefill is allowed as a draft on these exact previously examined expressions when the bound source and consumer still agree. Use the current digest for the final review.

| Cluster | Exact draft sites |
| --- | --- |
| C13 | Nine `src/image_correction/audit_plan.py` declarations at manifest lines `215,216,254,339,340,354,602,603,606` (line 354 starts the `Field(` call whose `max_length` is on line 355). Use the individual audit wire field and resolved length bound. |
| C25 runtime | `claude_arm_manifest.py::NAMED_SAM_MANIFEST_RULES`, `qwen_smoke.py::_ENDED_PROCESS_STATES`, `wp8_residency.py::ResidencyPhase` and `wp8_residency.py::__all__`, all in `src/image_correction/`. Prove the manifest rules, process-state vocabulary, phase type and export interface respectively. |
| C25 tests | In `tests/unit/`, `test_stale_evidence_638.py::ENTRY_KEYS`, `test_placement_verification_coordinator.py::LISTED`, `test_r3_audit_nonhook.py::EXAMPLE`, `test_route_a_config.py::LOCAL_VALUES`, `test_lmf1_set.py::COVERED`, `test_count_qualification.py::READER_ROUTES`, `test_count_relative.py::T2_STORED`, `test_pcr2_measure.py::RUN_439_BLOCK`, `test_gemini_edit_gate.py::LEGACY_SURFACES` and `test_evidence_hash_scopes.py::NEWLY_SCOPED`. Confirm the named fixture or assertion consumes each. |

The seven C25 lexical matches across distinct keys need a reader.

## Fill in and hand off

Record the following in the task file or the assignment's designated evidence file. Use one row per occurrence, including each pending or dead row. Reference the shared class reason where multiple occurrences have already proved the same authority.

- Slice ID and cluster, manifest SHA-256, assigned count, completed count and pending count.
- Census for the slice by status and final class. Counts must reconcile with the manifest rows.

| Key and ordinal | Source line and digest | Prior status | Actual consumer and governing contract or profile | Class | Reason, evidence and next action |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

For any confirmed defect use the configuration task template before runtime work. For each pending row name the unresolved dependency and next check. Record focused commands/tests or `not_run` with the reason. Report **Current status**, **What was already done**, **What the next agent must do**, and **What must not be repeated**. Implementation and registry changes require their assigned slice and authority. Preserve both scan coverages and all zero ceilings. The source manifest cannot classify a registry gap or authorize a re-pin.
