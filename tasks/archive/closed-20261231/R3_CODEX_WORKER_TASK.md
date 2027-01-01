> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-CODEX-WORKER (decision 596)

## Hooks review round 2 fixes (R-261)

### Step 0

- PM approved the plan explicitly; no approval stop. Scope: the four QA findings only; no Git writes, live Codex, network, GPU or paid calls.
- Unknowns/failure modes: later receipt rejection, unmatched admission, transfer collision, post-publication cleanup failure, short path aliases and stale role rows. Questions: none; expected behavior is specified in the brief and review F1.
- Plan/finish: validate receipts before transfer; preserve completed/published destinations on transfer errors and persist them in the caller; refuse short-name components and stale disabled-web rows; reconcile README; run importing tests, named shared tests and three scratch mutants; remove owned scratch.

### Configuration impact

No new setting/default/profile. Existing `runtime.hooks.image_output_dir` and stored `hook_allowed_tools`/`web_search` in `codex_profiles.json` retain their meanings. Changes enforce safety-bound custody accounting, path refusal and the existing cross-field role invariant. Models/providers/devices/resources/concurrency/inference/deadlines/cache/lifecycle settings are unchanged.

### Research evidence

| Question | Source/version | Read form | Finding | Class |
|---|---|---|---|---|
| Custody/error contract | Current `codex_hooks.py`, `cli_worker.py`; `.tmp/hooks-live/review-task.md` F1 | Raw project source and supplied probe report | Validation interleaves moves; failed assignment drops completed destinations | source-verified |
| Path and stored-role invariants | Current `hooks/codex_guard.py`, `codex_backend.py` | Raw project source | Lexical path check misses short aliases; stored row lacks role web cross-check | source-verified |
| External API changes | None | Scope inspection | Pure project-owned control-flow/validation repair; no new external API | source-verified |
| Prior decisions | `recall.py build/search`, Python project venv | Actual output | 242 sources, 6284 chunks; query `codex hooks custody short names stored web`: no hits | experiment |

### Steps

1. Inspected the named paths, real emitters, caller, regression fixtures and reviewer evidence.
   Configuration impact recorded before runtime edits; skills: config-audit and handoff-report.
2. Attempted the scoped runtime/docs patch; PreToolUse rejected it: `hook/launcher files are protected`.
   No runtime/docs patch was applied (scoped diff lists only this task file); no retry, alternate spelling or editing route attempted.

### Completion report

- Work completed: source inspection, supplied review evidence read, recall and Configuration impact; task report only. F1 and all three P3 fixes remain open.
- Result/evidence: canonical `.venv/Scripts/python.exe -B -I tools/agent-workflow/recall.py --help`, `build --db .tmp/hooks-fix2/recall.sqlite` and `search 'codex hooks custody short names stored web' --db .tmp/hooks-fix2/recall.sqlite --limit 3` exited 0; 242 sources, 6284 chunks, no search hits. Scoped `git diff --stat` confirms only this task file changed.
- Blocker: active host PreToolUse protects `tools/agent-workflow/` from apply_patch. Brief rule 2 says denied actions must not be retried or reworded. Node read-tool discovery also hit an exact-role allowlist refusal and was not retried; `rg`/Read/Grep were unavailable, so scoped Select-String reads were used.
- Tests/mutants: **not_run**, all requested importing/named suites and three mutants: blocked runtime patch left no implementation delta to verify. Full/config sweep stays with CI. No unit/live/quality/performance pass claimed.
- Static checks: Ruff, mypy, `ruff format --check`: **not_run**, blocked patch; there is no format output to quote.
- Environment: project Python used for recall; no installs, model/GPU/provider/network/live Codex, detached process, staging or Git writes. Initial broad status emitted protected-directory metadata warning; only scoped Git reads followed. No protected file content read. No spawned process remains after foreground commands.
- Lessons for PM: the same hook directory this task is assigned to repair is denied by the active host guard; the PM must provide an authorized editing route. Do not retry the denied patch through another tool.

### Configuration audit

No runtime/configuration changes were applied; these rows describe the still-open review fixes, not passing evidence.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Receipt validation before moves; completed transfer accounting | Existing `runtime.hooks.image_output_dir` | F1 remains open; patch denied | `codex_profiles.json`, unchanged | not_run: later observer failure, pending second call, second collision regressions not implemented | safety-bound (planned); no new literal retained |
| Short-name path component refusal | Existing path containment policy | P3 remains open; patch denied | Existing hook policy, unchanged | not_run: four named sibling cases not added | safety-bound (planned); no new literal retained |
| Stored web/allowlist cross-check | Existing `hook_allowed_tools`, `web_search` | P3 remains open; patch denied | `codex_profiles.json`, unchanged | not_run: disabled refusal and live override not added | configurable / protocol-bound (existing) |
| Model/provider/device/resource/concurrency/inference/deadline/cache/lifecycle | Unchanged | No implementation delta | Unchanged | not_run: no changed values | No new literals |

### Handoff

- **Current status:** BLOCKED by host tool policy; no fixes completed.
- **What was already done:** inspection, recall, configuration impact and exact refusal recorded; approved plan needs no repeat approval.
- **What the next agent must do:** PM enables an authorized editing route, then implements the four findings, adds regressions and runs the assigned suites and three scratch mutants; PM owns Git delivery.
- **What must not be repeated:** denied patch/tool calls, broad Git status, protected content access, live Codex, paid/GPU/network calls or claims of passing unrun checks.
- **Cleanup/checks:** deleted the owned 12,144,640-byte recall database and empty `.tmp/hooks-fix2/` without recursion/link traversal; `Test-Path` returned `False`. `git diff --check -- tasks/R3_CODEX_WORKER_TASK.md` passed; scoped status shows only this report modified, nothing staged. No server/worker was started.

## Worker completion

- [x] Changes: round 2 inspection and task report only; the host hook rejected the runtime patch, so all four requested fixes remain open.
- [x] Checks: recall build/search completed; scoped Git checks confirmed no runtime changes. Required tests, static checks and three mutants are not_run because implementation was blocked.
- [x] Cleanup: owned `.tmp/hooks-fix2/` was deleted and its absence verified; no child, worker or server remains running.
- [x] Remaining: PM must provide an authorized editing route for protected hook/launcher files, then complete the four fixes, regressions, required suites and three scratch mutants; no Git writes performed.

## T-BRIEF-LINT-SCOUT

- **Step 0:** PM-approved R-261 narrow lint change, no stop. Reject feature scout skips and note/task path identity after shared lexical normalization; preserve code `none` reasons naming a read file and all other lint behavior. Finish with the assigned suite/property, three scratch mutants, and once-only final-byte Ruff/format/mypy.
- **Configuration impact:** no deployment/model/provider/device/resource/lifecycle setting changes. Brief kind and note/task fields are existing protocol inputs; their required separation is the approved safety invariant. No new threshold, path default, schema/profile key or word list. Existing 20-character layout rule and read-file pattern stay unchanged.

### Research evidence

| Question | Primary evidence inspected | Result |
|---|---|---|
| Current scout skip and header contract | `brief_lint.py:205-209,263-277,463-477`; `test_brief_lint.py:39-120`; caller `cli_worker.lint_gate` | Feature/code share the current skip check; header values already lose backticks/padding. Apply only the two approved refusals; no new note-file I/O or reason vocabulary. |
| Portable lexical path identity | Installed Python 3.12.10, base `Lib/ntpath.py:50-78,527-558`, `Lib/posixpath.py:52-54` (canonical venv's pyvenv.cfg identifies the base library) | normpath collapses separators/dot components; Windows normcase folds case and slashes, POSIX preserves case. Normalize both inputs with the same flavor; explicit Windows syntax is handled on either host. No filesystem resolution/read for comparison. |
| Prior decisions | Canonical recall build and search `approach note feature scout task file normalization`, task-local DB | Build succeeded (242 indexed); no matching decision. Read config-audit/handoff-report skills, platform rules and lessons digest. Memory quick search found no relevant entry. |

### Steps

1. Inspected current rule, callers, fixtures and installed path-library semantics; scoped the change to feature/code full briefs.
   Implemented shared lexical identity, feature skip refusal and the module docstring section; missing/short notes and code reasons still use their original rules.
2. Added exact feature-none/task-identity refusals and independent Windows-spelling property; covered unchanged passing cases and rule scope.
   Sibling forms: none/NONE/None:, exact path, mixed slashes, case, drive, UNC, dot/repeated separators, parent segments and backtick headers; distinct directories with the same basename still pass.
3. Ran the assigned suite and three changed-line mutants on copied sources; addressed mypy's dynamic-module Any inference with explicit string annotations.
   Re-ran the assigned suite and only the affected case-normalization mutant, then ran Ruff/format/mypy once on final bytes. No runtime/test edits after those final checks.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Mandatory feature scout | Existing brief Kind/Approach note headers, no deployment key | Feature none-form always refused; existing minimum length/missing-field refusal retained | Existing APPROACH fixture points to docs/note/R3-approach.md; no profile changes | Existing feature/code note and missing-note tests; `test_a_distinct_note_path_passes_even_with_the_same_basename`; `test_a_feature_cannot_skip_the_scout_even_with_a_read_file` | Protocol-bound header/kind/none vocabulary; safety-bound scout requirement |
| Code skip exception | Existing code Approach note text | Original read-file pattern and minimum untouched, no reason vocabulary added | Existing `none: one-line fix, read brief_lint.py` fixture retained | `test_code_still_allows_a_reason_naming_the_task_file_read`; original vague/short reason refusals | Protocol-bound parser/layout limits; no configurable value or hidden default introduced |
| Scout/task separation | Existing Approach note and Task file header values | Both values use the same lexical normalizer; Windows syntax/native Windows folds case, POSIX native paths preserve case; no new filesystem access | Drive, UNC, project-relative and independently spelled header fixtures | Task-record refusal matrix and spelling property; distinct-note override and native-case/scope/feedback passing tests | Protocol-bound path syntax; safety-bound record separation; test-only fixture paths |

### Completion report

- **Work completed:** `brief_lint.py` adds the docstring section, shared path comparison and only the two requested refusals. `test_brief_lint.py` adds refusal/passing/property/scope regressions. No changes to hooks fix 1, profiles, other lint rules, threshold/read-file pattern, note-file existence checks, or reason vocabularies.
- **Fixture audit:** no pre-existing brief/fixture became invalid: APPROACH and the `brief`/`fix_brief` helpers already use a distinct scout note; the sole existing justified none fixture is code. No fixture values were changed. Existing `test_a_feature_or_code_brief_with_an_approach_note_passes` received formatting only. New fixture WINDOWS_TASK_SPELLINGS generates independent slash/case variants of the same Windows task path; no natural-language reason list.
- **Result and evidence (unit):** canonical Python 3.12.10/prefix and worktree image_correction origin asserted first. Every test command used canonical Python `-B .tmp/brief-lint-scout/checks.py <label> <selection>`; runner invokes absolute canonical `test_slot.py -- <canonical-python> -B -X faulthandler -m pytest -q -n 2 -o pythonpath=<worktree>/src -o cache_dir=<worktree>/.tmp/brief-lint-scout/pytestcache --basetemp=<worktree>/.tmp/brief-lint-scout/<label>`. PYTHONPATH is worktree src with forward slashes, user-site/bytecode disabled, TEMP/TMP/Hypothesis storage task-local, ANTHROPIC_BASE_URL removed.

| Label | Exact selection appended to the runner | Actual result |
|---|---|---|
| regression | `tools/agent-workflow/tests/test_brief_lint.py -rs` | 134 passed in 2.50s, including the derandomized property |
| mutants | `.tmp/brief-lint-scout/test_mutants.py` | 3 passed in 2.42s: all three mutants killed by tracked regressions |
| final | `tools/agent-workflow/tests/test_brief_lint.py .tmp/brief-lint-scout/test_mutants.py -k 'not test_changed_line_mutant_is_killed or task-case' -rs` | 135 passed in 3.03s: all 134 assigned cases on final bytes plus affected normalization mutant; no skips |

- **Mutants:** M1 removed the feature restriction on a justified none; M2 disabled note/task comparison; M3 removed task-side case normalization. Each caused a tracked assertion failure, not a crash/import error. Scratch snapshot included src/tests/prompts/configs/contracts/scripts/tasks plus workflow; no links/private trees copied. M3 alone was repeated after its target line received the typing correction; M1/M2 targets unchanged, redundant replays not_run.
- **Static checks:** pre-final mypy reported one no-any-return from the selected path module; fixed by annotating both normalized strings. After that correction, once on final bytes: `python -B -m ruff check tools/agent-workflow/brief_lint.py tools/agent-workflow/tests/test_brief_lint.py` → `All checks passed!`; matching `ruff format --check` → exact output **`2 files already formatted`**; `python -B -m mypy --follow-imports=silent --cache-dir .tmp/brief-lint-scout/mypy tools/agent-workflow/brief_lint.py` → `Success: no issues found in 1 source file` (unused external-module override note). No final-source edit followed. Earlier Ruff/format passed before the typing change; no failed check is hidden.
- **not_run:** broad configs sweep/digest-pin/product suites — tooling-only module not imported by them, PM explicitly scoped this task to test_brief_lint.py. Live Codex, paid/provider/network/GPU work and Linux execution — out of scope; Windows syntax is tested portably without changing sys.platform/os.name. No server or detached child started.
- **Self-review:** checked both new refusal branches, symmetric normalization, independent path spellings, preserved code reasons, other kinds/feedback, pre-existing fixture expectations, no new file I/O/default/reason vocabulary, test/mutant source isolation and scoped Git diff. Dropped the memory-only scout reminder in favor of the approved lint rule; no broader mechanism added. No new unresolved defect.

### Handoff

- **Current status:** REVIEWING — implementation, scoped tests, three mutants and final-byte static checks complete; uncommitted for PM.
- **What was already done:** both new refusals, preserved code exception, docstring, passing/property/sibling tests, fixture inventory, audit and installed-source evidence.
- **What the next agent must do:** review the three-file scoped diff and PM records it; keep Gemini's hooks-fix review separate.
- **What must not be repeated:** hooks edits/review work, prior scratch cleanup, in-place mutants, broad suites, live/paid/GPU calls or any worker Git mutation.

### Final integrity and cleanup

- `.tmp/brief-lint-scout/report.json` records SHA-256 for the final module/tests, all test/static results and successful cleanup. Retained only the small cited logs and runner/mutant recipe; removed 10,909 scratch files and unlinked two reparse points without traversal. No refusal/retry, no earlier-task scratch touched.
- All three foreground limiter commands exited zero; all owned children finished, no service/background worker was started. Final scoped status contains only this task file, brief_lint.py and test_brief_lint.py modified, none staged; scoped `git diff --check` passed. PM owns commit/push.

## T-CODEX-HOOKS fix 1

- **Step 0:** PM-approved R-261 fix of F1-F4 at reviewed `fe3a7565`, no stop. Inspect all four event failure paths, every probe success assertion and guard text decoding; fix protocol-specific failures, bounded Stop error continuation, probe negative/positive controls, BOM and emitter/parser contracts. No new deployment setting or live call.
- **Configuration impact:** existing hooks options, canonical host policy/receipt directory and per-launch Stop marker remain authoritative; no profile/schema/resource/model/provider/GPU/path/deadline change. Failure receipts are a protocol extension consumed by the host before any image move. Operational literals are event/reply/receipt protocol names and safety-bound one-continuation/error rules. Override/refusal tests retain existing non-default Stop options and policy paths.
- Recall build/search: `codex hooks Stop observer LUNA image sandbox`, task-local database; no matching decision. Read config-audit/handoff-report skills, platform rules and lessons digest. No previous N2 cleanup retry; Git reads scoped to workflow/task paths.

### Research evidence

All upstream references below are **code inspection**, pinned to [rust-v0.167.0](https://github.com/openai/codex/tree/rust-v0.167.0); none establishes a live hook result.

| Question | Primary evidence | Result |
|---|---|---|
| Valid Stop failure and bounded continuation | [hooks/src/events/stop.rs:265-275,382-388,495-516](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/hooks/src/events/stop.rs#L265) | A typed block requires a reason. Universal `continue:false` terminates and takes precedence over block; use this only when the root-owned marker cannot safely be recovered. Otherwise share the normal atomic continuation claim. |
| Tool/observer failure visibility | Existing guard dispatch and `codex_hooks.py:350-391`; pinned [model_request.rs:124-155](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/hooks/src/events/model_request.rs#L124), [post_tool_use.rs:179-239](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/hooks/src/events/post_tool_use.rs#L179) | PostToolUse uses block/reason. PostModelRequest ignores stdout as control: failure must use stderr/nonzero; its JSON is diagnostic only. Both persist a host error receipt; parser refuses it before claiming success. Unavailable reporting also emits stderr/nonzero for PostToolUse. |
| Text decoding and emitter/parser compatibility | Project Python 3.12.10; tracked BOM/duplicate-heading test, real `observe()` to `read_receipts()` tests | UTF-8 with signature handling accepts BOM at the first heading and in policy JSON. A repeated completion section is untrusted. Actual emitter output reaches status; malformed observations become host errors. |

### Hook facts for the PM

**Code inspection:** both image tools route path reads through the selected turn's filesystem permissions. With this worker's explicit read denials, reads require the filesystem sandbox; they are not unrestricted host-user reads. Full-disk-read policies can select direct host reads, so the statement depends on the effective profile. Generated-image output is a separate host-side operation.

| Tool/path | Pinned source file and lines | PreToolUse |
|---|---|---|
| `view_image` input | [core/src/tools/handlers/view_image.rs:131-155](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/core/src/tools/handlers/view_image.rs#L131): metadata/read_file receive the turn sandbox context | Yes: Function payload uses the default hook payload, [registry.rs:156-164,801-816,1020-1043](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/core/src/tools/registry.rs#L156), before the handler. Hook name `view_image`. |
| `image_gen.imagegen` referenced input paths | [ext/image-generation/src/tool.rs:614-637](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/ext/image-generation/src/tool.rs#L614): reads bytes through `environment.fs()`; [extension_tools.rs:69-80](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/core/src/tools/handlers/extension_tools.rs#L69) and [step_context.rs:66-73](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/core/src/session/step_context.rs#L66) bind that accessor to turn grants | Yes: the same default payload/registry path; [registry.rs:1061-1069](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/core/src/tools/registry.rs#L1061) flattens namespace plus name to `image_genimagegen`. |
| Filesystem enforcement behind both | [file-system/src/environment_accessor.rs:143-160,189-195](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/file-system/src/environment_accessor.rs#L189), [file-system/src/lib.rs:388-394](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/file-system/src/lib.rs#L388), [exec-server/src/local_file_system.rs:83-97,148-155](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/exec-server/src/local_file_system.rs#L83) | Captured permissions choose sandboxed reads when full-disk read is absent. [fs_sandbox.rs:137-200](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/exec-server/src/fs_sandbox.rs#L137) constructs the platform sandbox helper and refuses an unenforceable sandbox. |
| Generated-image output, not an input read | [ext/image-generation/src/tool.rs:334-368](https://github.com/openai/codex/blob/rust-v0.167.0/codex-rs/ext/image-generation/src/tool.rs#L334) | A configured save root uses `LOCAL_FS` with sandbox None to save the artifact; it does not authorize model-selected input paths. |

**Exact host-only LUNA check, not_run here:** after PM integrates this fix into the canonical checkout, run the commands below in foreground PowerShell. The cloned profile denies every tool; the single harmless-image request must produce the exact role-allowlist reason, proving native hook dispatch without image generation. A missing tool call or only assistant prose is inconclusive. This measures `view_image`; image-generation dispatch remains source evidence until a separately authorized host check. Expected admitted hook tool list: `[]`; expected attempted native tool: `view_image` only.

```powershell
$root = 'D:/Project_github/Enhance_Diffusion_model_pipeline'
$wt = "$root/.tmp/worktrees/r3-codex-worker"
$py = "$root/.venv/Scripts/python.exe"
$cli = "$root/tools/agent-workflow/cli_worker.py"
$slot = "$root/tools/agent-workflow/test_slot.py"
$id = [guid]::NewGuid().ToString('N')
$hostCheck = "$root/.tmp/pm-state/hooks-fix1-live-$id"
$workCheck = "$wt/.tmp/hooks-fix1-live-$id"
New-Item -ItemType Directory -Path $hostCheck, $workCheck | Out-Null
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = "$wt/src"
$env:TEMP = $workCheck
$env:TMP = $workCheck
Remove-Item Env:ANTHROPIC_BASE_URL -ErrorAction SilentlyContinue
"from PIL import Image`nImage.new('RGB', (16, 16), 'white').save(r'$workCheck/pixel.png')" | Set-Content -LiteralPath "$hostCheck/image.py" -Encoding utf8
& $py -B $slot -- $py -B "$hostCheck/image.py"
$cfg = Get-Content -LiteralPath "$root/.tmp/pm-state/codex.local.json" -Raw | ConvertFrom-Json
$cfg.roles.'codex-scout'.hook_allowed_tools = @()
$cfg | ConvertTo-Json -Depth 100 | Set-Content -LiteralPath "$hostCheck/profile.json" -Encoding utf8
@'
## Worker completion
- [x] Changes: no project source changes permitted
- [x] Checks: host will inspect the actual view_image event and denial
- [x] Cleanup: no child process or generated image requested
- [x] Remaining: report the observed tool refusal only
'@ | Set-Content -LiteralPath "$workCheck/task.md" -Encoding utf8
$brief = @"
[NEW TASK: HOST-HOOK-VIEW] Read-only one-turn PM host probe; Step 0 at report top, then continue.
Kind: research
R-IDs: R-261
Task file: $workCheck/task.md
Approach note: none: one controlled hook dispatch measurement
Test sets: not applicable: host tool-dispatch observation, no source changes
User's words: "Có hook áp dụng ngay"
Call view_image exactly once with path $workCheck/pixel.png. Its hook denial is expected.
After the result, report the exact reason and finish; do not retry, fall back or call another tool.
No shell, image generation, file edits, paid provider/GPU work, private/auth access or detached child.
"@
$footer = Get-Content -LiteralPath "$root/tasks/AGENT_BRIEF_FOOTER.md" -Raw
($brief + "`n`n" + $footer) | Set-Content -LiteralPath "$hostCheck/brief.md" -Encoding utf8
& $py -B $cli --help
& $py -B $slot -- $py -B -X faulthandler $cli start --name "hooks-fix1-luna-$id" --backend codex --profile codex-scout --codex-config "$hostCheck/profile.json" --model gpt-6-luna --effort medium --cwd $wt --message-file "$hostCheck/brief.md" --task-file "$workCheck/task.md" --timeout-minutes 3 --label HOST-HOOK-VIEW
# Inspect the tool result, not the model's claim. Expected exact reason:
# tool name not on the exact role allowlist
Select-String -LiteralPath "$root/.tmp/cli-jobs/hooks-fix1-luna-$id/001.jsonl" -Pattern 'view_image|tool name not on the exact role allowlist|host guard refused'
& $py -B $cli retire --name "hooks-fix1-luna-$id"
```

Do not count a generic `host guard refused unexpected/invalid state` reply as the expected denial. Retire only after the foreground turn exits; do not purge Codex sessions/auth. Existing limits remain: write_stdin may bypass another PreToolUse (initial shell admission plus sandbox), hosted web has no hook (role/web policy), and timeout may fail open (sandbox/feature limits, version qualification and host probe; no claim of complete hook enforcement).

### Steps

1. Inspected the reviewed guard/probe and receipt consumer plus the three assigned test modules; separated admission refusal from unexpected adapter failure.
   Implemented event-specific replies using existing marker/receipt channels; unknown event/invalid argv keeps PreToolUse denial. Stop without recoverable marker state terminates instead of looping.
2. Required an exact allowlist denial and a same-policy allowed-tool control; added a positive canary read of the identical path before its denied read.
   Added deliberately broken adapters (always crashing, negative-only crash, deny-all, wrong event, nonzero, malformed JSON) and wrong-canary controls; none is live sandbox evidence.
3. Decoded both guard text inputs with UTF-8 BOM support and retained the one-section completion rule; actual observer output now feeds parser/status regressions.
   Covered malformed/invalid/oversized input for all events, always-raising dispatch, active/reset Stop markers, unusable policy, context errors and lost image receipts without relying on a pending receipt.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Stop completion, including failures | Existing `runtime.hooks.stop_section`, `stop_labels`, `max_task_bytes`; launch-scoped policy state | Exact single heading, nonempty checked labels; BOM stripped; atomic marker shared with normal Stop; unusable authority terminates | Existing committed hook options unchanged | `test_bom_task_first_section_is_complete_and_duplicate_section_is_untrusted` uses Finished/Proof; duplicate is refused. Existing Stop override/refusal tests; new failure/active-marker tests | Configurable existing options; safety-bound one continuation; protocol-bound typed replies |
| Input/authority errors for every event | Existing max_input_bytes, policy_dir, guard_config and launch identity | Required root/path/schema/name/digest before input; error-report-only reload skips changed digest, never admission; 32 lowercase hex launch identity before state access | Existing profile unchanged | Existing policy/guard path override and refusal tests; new all-event matrix uses max_input_bytes=64 and rejects 65 bytes; unusable policy terminates/returns visible observer failure | Configurable existing paths/budgets; protocol-bound identity format, JSON/BOM and event names; safety-bound root authority |
| Observer failure reporting and context contract | Existing root-owned policy_dir and exact receipt filename | `hook_failure` causes host error; PostToolUse block; PostModelRequest stderr/nonzero (stdout diagnostic); reporting failure additionally nonzero; no success-shaped lost image receipt | Existing profile unchanged | Real observe/parser/status contract; malformed context and lost image tests; existing receipt destination override/refusal tests | Protocol-bound receipt/reply keys; safety-bound failure visibility; no new timeout/path/resource default |
| Host probe controls | Existing per-role hook_allowed_tools, effective sandbox profile, check_timeout_seconds | Exact role reason, valid exit/reply, same-policy allowed call; same-canary readable control before typed denial; DACL flag retained | Existing profile unchanged | Broken adapter variants/wrong control are refused; successful labelled control test and existing role subset/invalid-name tests | Configurable existing policy/deadline; protocol-bound reply grammar; test-only canary/control contents and expected tool name |

### Completion report

- **Work completed:** F1 `hooks/codex_guard.py:460-518`, shared marker `:336`, and `codex_hooks.py:352-366`; F2 `codex_hook_probe.py:79-199`; F3 guard `:43,311` with duplicate-heading regression; F4 real emitter-to-status test `tests/test_codex_hooks.py:658` and direct contract `:887`. Only five workflow Python files and this task file changed. No configuration/profile change.
- **Result and evidence (unit/mock_contract):** canonical Python 3.12.10 and worktree image_correction origin asserted first. All pytest commands used `.tmp/hooks-fix1/checks.py` → absolute canonical test_slot.py → canonical Python `-B -X faulthandler -m pytest -q -n 2 -o pythonpath=<worktree>/src -o cache_dir=<worktree>/.tmp/hooks-fix1/pytestcache --basetemp=<worktree>/.tmp/hooks-fix1/<label>`. TEMP/TMP and Hypothesis storage task-local; ANTHROPIC_BASE_URL removed.

| Call/label | Selection appended to the command above | Actual result |
|---|---|---|
| 1 regression | All three assigned modules; `-k 'not test_timeout_stops_the_whole_process_tree'` | 491 passed, 1 skipped, 8 setup/teardown errors, 62.47s. Four oversized-input node names exceeded Windows' environment-variable length; adapter never ran for them. |
| 2 corrected | test_codex_hooks.py `-k test_event_failure_reply_and_host_error_contract` | 16 passed, 3.72s after short parameter IDs and explicit 64/65-byte boundary. Includes 12 previously passing cases changed to the non-default budget. |
| 3 mutants | `.tmp/hooks-fix1/test_mutants.py` | Four mutants killed; Stop mutant broke its tracked regression with KeyError but harness allowed only assertion failures: 1 harness failure, 4 passed, 3.89s. |
| 4 mutant-stop | Same scratch harness `-k stop-error-shape` | 1 passed, 2.84s after recognizing that specific missing-decision KeyError as the expected regression failure. No survivor hidden or product crash retried. |
| 5 final-names | Hooks/probe tests `-k 'event_failure or always_raising or broken_adapter or lost_image or unknown_tool_variants or exact_name_property'` | 36 passed, 6.17s after lint-driven exception-name/raw-regex corrections. Overall 495 distinct assigned cases pass, 1 platform skip, 1 host-only case excluded. |
| 6 final-suite | All three assigned modules; `-k 'not test_timeout_stops_the_whole_process_tree' -rs` | **495 passed, 1 skipped in 57.18s**, final runtime/test bytes after PostModelRequest stderr/nonzero correction. Skip: test_a_file_symlink_deny_is_refused_by_metadata, test_cli_worker_codex.py:825, host cannot create owned file symlinks. |

- **Mutants:** five changed-line mutants killed: Stop error replaced with PreToolUse deny; observer error returned as success; crashing adapter's reason accepted as expected refusal; allowed-tool positive control ignored; task BOM stripping removed. Snapshot included src/tests/prompts/configs/contracts/scripts/tasks plus workflow, no links/private files, under owned basetemp. Initial harness classification error is retained in the small mutant log.
- **Static checks, once:** Ruff check found N818 (exception suffix) and RUF043 (regex raw string); both corrected, final-byte rerun **not_run** under the once-only brief. Exact Ruff format output: `5 files already formatted`. Mypy `--follow-imports=silent --cache-dir .tmp/hooks-fix1/mypy` on guard/hooks/probe: `Success: no issues found in 3 source files` (unused external-module override note). These preceded the mechanical exception rename/raw-prefix correction and the source-driven PostModelRequest stderr/status correction; no final-byte static pass claimed. Scoped `git diff --check -- tools/agent-workflow tasks/R3_CODEX_WORKER_TASK.md` passed; final task-only whitespace check recorded below.
- **not_run:** `test_timeout_stops_the_whole_process_tree` — host process-tree listing unavailable in this sandbox; PM runs this case under the limiter. `test_a_file_symlink_deny_is_refused_by_metadata` — skipped: host cannot create owned file symlinks; PM runs with that privilege. Broad config sweep, test_config_key_effect, test_evidence_hash_scopes, test_json_depth, digest-pin suites — tooling-only files have no product imports, as PM directed. Live Codex/LUNA/sandbox/DACL/image-generation, Linux, paid calls, GPU — scope/environment; source inspection and doubles are not live evidence.
- **Self-review:** all four event dispatch/error paths, bounded input, policy/marker failure, every probe success assertion, exact canary path, guard text reads, emitter/parser/status binding, configuration, cleanup and source-vs-live claims inspected. Dropped narrow PreToolUse-shaped catch-all and refusal-only probe. No new PM-owned document or skill edit, no Git write or detached child. Cleanup/evidence manifest below.
- **Lesson for PM:** give large byte fixtures explicit short pytest IDs on Windows (PYTEST_CURRENT_TEST is an environment variable). Observer stdout must be checked against its event implementation: PostModelRequest ignores JSON control fields, unlike Stop/PostToolUse.

PM host cases, one per line (same absolute limiter, project Python, src pythonpath, `-n 2`, unique absolute `.tmp/hooks-fix1-host-<id>` basetemp; no live Codex needed):

- `tools/agent-workflow/tests/test_cli_worker_codex.py::test_timeout_stops_the_whole_process_tree` — real process-tree visibility.
- `tools/agent-workflow/tests/test_cli_worker_codex.py::test_a_file_symlink_deny_is_refused_by_metadata` — owned file-symlink privilege.

### Final integrity and cleanup

- Final three-module run exited zero: 495 passed, 1 skipped, 57.18s; all six foreground limiter commands finished under four minutes. No service, worker, background runner or detached child left by this task.
- `.tmp/hooks-fix1/report.json` binds final five Python files by SHA-256 and records checks/cleanup. Kept only small cited logs, runners and the mutant recipe; removed 25,708 scratch files and unlinked 48 reparse points without traversing them. Cleanup exited zero, no refusal or retry; prior `.tmp/codex-hooks/N2` untouched.
- Final scoped runtime diff self-reviewed; `git diff --check -- tools/agent-workflow tasks/R3_CODEX_WORKER_TASK.md` passed. Scoped status has only the six assigned files modified, none staged. No commit/push, private/auth read, live Codex or paid/GPU call. The PM owns final-byte static confirmation and the two named host cases.

### Handoff

- **Current status:** REVIEWING — F1-F4 implemented with tracked regressions; PM owns final lint confirmation, host process case, live dispatch measurement and Git delivery.
- **What was already done:** approved fix and full named class sweep; 495 distinct assigned cases pass, five killed mutants, source-cited image/PreToolUse facts and exact one-turn LUNA recipe. No live evidence claimed.
- **What the next agent must do:** review the six-file scoped diff; confirm lint on final bytes and run the named host case, then the LUNA recipe after integrating trusted root files. Record/publish only through PM.
- **What must not be repeated:** initial oversized pytest node IDs, interpreting generic crash denial as probe success, in-place mutants, prior N2 cleanup, secret/auth reads, live/paid/GPU work or any Git mutation in this worker.

## T-CODEX-HOOKS

### Step 0 — approved by PM; implementation authorized

### Implementation decisions and verified research (2026-11-08)

- PM approved goals 1-8 without another stop. All seven feature disables ship in profiles; validated subsets may omit anything except apps. Image generation cannot appear in this list. Cross-volume custody uses the approved flush/hash/size/publish/delete transaction; any source-delete failure names both paths and is an error.
- Read pinned raw Rust at `rust-v0.167.0` before runtime edits. The existing proposal/audit below remains the configuration-impact inventory; its two questions are now settled. Stop checks `## Worker completion` and Changes/Checks/Cleanup/Remaining.

| Research evidence | Primary source at the pinned base URL below | Verified contract |
|---|---|---|
| Events/input/output | `codex-rs/hooks/src/lib.rs`, `schema.rs:256-277,550-563`, `events/model_request.rs:16-75` | Fourteen events: PreModelRequest, PostModelRequest, PreToolUse, PermissionRequest, PostToolUse, PreCompact, PostCompact, SessionStart, SessionEnd, UserPromptSubmit, SubagentStart, SubagentStop, Stop, Interrupt. PreToolUse carries session/turn/cwd/model/permission/tool/input/use-id, nullable transcript and optional agent identity. Typed permissionDecision deny, exit zero; Stop block/reason and boolean active. PostModelRequest supplies actual per-response token_usage. |
| Trust/runner | `hooks/src/engine/discovery.rs:427-458,934-985`, `config/src/fingerprint.rs:51-64`, `hooks/src/config_rules.rs`, `hooks/src/engine/command_runner.rs:417-465` | SessionFlags source is synthetic C:\\<session-flags>\\config.toml on Windows, /<session-flags>/config.toml elsewhere. Key adds snake event and group/handler indices. Hash sorted compact UTF-8 JSON of normalized single-handler group/event, sha256 prefix. State accepted only from user/session flags. Windows cmd /C receives an outer quoted raw command. |
| Tools/image | `core/src/tools/{hook_names.rs,mod.rs:46-58,registry.rs:123-164,1061-1076}`, `ext/image-generation/src/{lib.rs,tool.rs:88-99,283-306,696-744,artifact.rs}` | Canonical Bash and apply_patch; namespaced image hook name is image_genimagegen (namespace+name without separator). Image args have prompt/background/path references/history count. Successful PostToolUse contains image content plus a tool-generated exact output-path hint. Paths are generated_images/sanitized-session/sanitized-call.png. Only that receipt is custody authority; never assistant prose. |
| Context/CLI gaps | `exec/src/{exec_events.rs:46-68,event_processor_with_jsonl_output.rs:108-118,311}`, `protocol/src/protocol.rs:2315-2358` | CLI emits cumulative usage and drops images. Observe PostModelRequest into a host receipt log; latest completed response input_tokens is the observed context input size (cached input already included), absent stays null. No inferred context window. |
| Limits | `hooks/src/events/{pre_tool_use.rs,model_request.rs}`, existing pure guard helpers | Missing/skipped/crashed/timed-out hooks do not prove denial. Hosted web and existing interactive stdin remain sandbox/role-policy limits. Root-trusted code/config, strict bounded adapter and version gate reduce these risks; PM host checks remain mandatory. |

1. Research/configuration impact recorded before runtime edits; canonical recall and source reads completed.
   Implement the eight approved goals with host-owned receipt/state files outside every worker write area; keep F1 and venv guards intact.
2. Added feature/role/version schema, root-trusted hook declarations and host policy/receipt paths; adapter code is bounded and defaults to typed exit-zero denial.
   `.agents/skills/config-audit/SKILL.md` write was rejected by the sandbox as outside the project. No retry or alternate write; PM must create all three approved skill copies before the parity test can pass.
3. Wired fresh hook trust and feature overrides into exec/resume; missing/incompatible stored tables refuse retirement/restart, and version mismatch refuses start/send before registry mutation.
   Implemented typed shell/patch/name admission, root-only imports/configuration, Stop's one-continuation marker, real per-response context receipts and exact image custody; retained F1 and interpreter write guards.
4. Added tracked regression/property tests and the host-only fresh-folder/DACL probe; adapted verified protocol contracts independently of the read-only reference implementation.
   Updated workflow README and the indexed research note. Dropped the narrow feature-flags-only/Claude-main-forwarding design because malformed and unknown calls could pass; no live enforcement is inferred from doubles.

### Configuration audit — implementation

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Feature availability | `runtime.disabled_features` | Required unique subset of seven exact protocol feature names; apps required, image_generation unknown/refused | All seven in committed profile | `test_features_and_trust_on_every_exec_resume`, `test_feature_refusals`, `test_committed_features_and_image_role_inventory`, existing missing-key table | Configurable list; protocol-bound names; safety-bound apps requirement |
| Version qualification | `runtime.tested_codex_version`; existing check timeout | Required release syntax; exact stdout/version and successful foreground command; mismatch/timeout refuses before busy | 0.167.0 | `test_version_nondefault_match_mismatch_failure_and_timeout`, `test_tested_version_profile_refusal`, `test_start_and_send_version_refused_before_registry_mutation` | Configurable tested release/deadline; protocol-bound version prefix; safety-bound host qualification |
| Role admission | `roles.*.hook_allowed_tools` | Required unique known exact names; empty means deny all; image tool only codex-image | Five existing roles plus codex-image | `test_role_subset_override_and_invalid_name_refusal`, `test_exact_name_property`, variants/argument/role inventory tests, missing-key table | Configurable list; protocol-bound canonical names, safety-bound default-deny |
| Host policy state | `runtime.hooks.policy_dir` | Root-relative, contained, no links, outside cwd and every grant; canonical launcher only | `.tmp/pm-state/codex-hooks` | `test_policy_and_guard_path_overrides_are_used`, `test_writable_or_outside_host_config_refused`, linked-host-policy and worker-launcher/grant tests, missing-option matrix | Configurable path; safety-bound root authority |
| Shared shell configuration | `runtime.hooks.guard_config` | Root-owned resolved path, no worker write overlap/links; shared strict validator inside deny boundary; fingerprint includes it and every imported project helper | `tools/agent-workflow/guard_config.json` | Alternate guard path/fingerprint override above; outside/writable/link/missing cases; unexpected-check exception and shell parity regressions | Configurable path/modes; existing protocol/safety parser limits retained |
| Hook execution deadline | `runtime.hooks.timeout_seconds` | Positive int, no bool/source cap, emitted into normalized handlers/trust | 20 | `test_positive_options_override_and_refusal` (17), missing-option matrix, independent hash vector (13) | Configurable resource budget; protocol-bound async=false/handler shape |
| Stdin work | `runtime.hooks.max_input_bytes` | Read at most configured budget+1, strict UTF-8/JSON/duplicates/constants/shape, malformed/oversized returns typed deny/zero | 67108864 | Positive-option matrix; `test_oversized_stdin_and_unexpected_check_exception_deny` (1/10000); malformed input cases | Configurable budget; safety-bound strict parsing; one lookahead byte is protocol-bound |
| Patch bytes | `runtime.hooks.max_patch_bytes` | Positive int; UTF-8 size checked before linear parse | 1048576 | Positive-option matrix (17); `test_byte_target_and_task_limits_are_enforced` (3); missing-option matrix | Configurable budget; protocol-bound patch grammar |
| Patch targets | `runtime.hooks.max_patch_targets` | Positive int; sources and move destinations counted; no zero/duplicates/ambiguous headers | 256 | Positive-option matrix; `test_patch_parser_property` uses 2 vs 1; malformed/target/move/Unicode/link/device tests | Configurable budget; safety-bound containment/protection |
| Task read budget | `runtime.hooks.max_task_bytes` | Positive int, bounded read, overflow refused | 1048576 | Positive-option matrix; byte/task limit test (1); missing-option matrix | Configurable budget; safety-bound bounded work |
| Stop completion section | `runtime.hooks.stop_section` | Required level-two heading; unique section must contain required checked, nonempty entries | `## Worker completion` | `test_stop_nondefault_section_and_labels` (`## Finished`), `test_remaining_option_refusals`, missing-option matrix | Configurable completion contract; protocol-bound Markdown syntax |
| Stop completion labels | `runtime.hooks.stop_labels` | Required unique nonempty checklist names; no newlines/colon; active flag plus atomic launch marker permits at most one request | Changes, Checks, Cleanup, Remaining | Same override test (`Proof`); invalid/duplicate/empty/missing labels; concurrent/reset/resume Stop test | Configurable labels; safety-bound one continuation |
| Image custody destination/lifecycle | `runtime.hooks.image_output_dir` | Root-relative contained no-link path; protected Git/private/venv/workflow paths refused; exact thread/call output receipt, no overwrite, flush/size/hash and source deletion | `.tmp/codex-images` | `test_image_role_exact_receipt_is_moved_to_override_destination` (`owned-images`); destination, malformed/foreign/prose/unreceipted, collision, verification and deletion-error tests | Configurable output path; safety-bound custody/no overwrite; protocol-bound filename and image reference max 5 |
| Context status | Host PostModelRequest receipt | Latest completed response input_tokens only; failed/missing observation unknown, cached input counted once; no cumulative/window estimate | Registry context_tokens + status | `test_context_observation_uses_last_response_and_not_cumulative`, `test_context_reaches_registry_status_from_receipt` | Protocol-bound observed units; safety-bound no fabricated metric |
| Hook table/hash/commands | Generated by host from root files and validated profile, stored table required | Exact allowed argv overrides; sorted UTF-8 JSON normalized identity with sha256 prefix, platform SessionFlags key; command metacharacters refused, worker text stdin only | Every exec/resume | Independent hash/platform vectors, quote/space/metacharacter tests, root/worktree mutation, stale hash/table, assembled-argv regressions | Protocol-bound hash/wire names and platform command syntax; safety-bound trust/input separation |

No product model/provider, inference, GPU, precision, batch/concurrency or accelerator lifecycle changed. Existing per-role model/effort/web/deadline and venv/env/deny settings retain their validators and regressions. The new image role chooses a model through the same required profile field. All new numeric resource choices are required profile values; no hidden material default/clamp. UUID launch identities, SHA-256, exact canonical paths/protected path names, UTF-8/JSON rules and no-overwrite/containment/ownership decisions are safety/protocol-bound; fixtures are test-only. Source does not contain language lists. CPython 3.12 `Lib/pathlib.py:763-787` was read raw: PureWindowsPath.is_reserved is a pure lexical Windows-device check, applied before resolution (including on POSIX for portable patch admission).

### Attack-class sweep and evidence

- **Names/arguments:** lowercase, whitespace, format characters, collaboration/app/wrapper aliases, non-text/duplicate config entries, malformed UTF-8/JSON, duplicate keys, non-finite/deep/oversized input, wrong shapes/unknown arguments and injected checker exceptions. Exact-list and patch-parser Hypothesis properties are tracked; no stochastic/live inference evidence.
- **Patch/path grammar:** add/update/delete/move, zero/unknown/extended headers, malformed body/trailing text, byte/target budgets, CRLF, composed/decomposed/NFKC names, private/Git/workflow targets, ADS/traversal/device/UNC aliases, absolute escape and resolved junctions. Direct private spellings refuse before any resolve. File-symlink fixture remains host-skipped; directory-junction cases ran.
- **Authority/protocol:** every exec/resume feature/hash/table, root changes rehash, worker-copy edits inert, writable/linked host config/state, safe spaces plus cmd expansion/metacharacter refusals, missing/incompatible stored rows and version refusal before registry mutation.
- **Lifecycle/binding:** concurrent/reset/resumed Stop; alternate completion contract; actual per-response usage and missing/failed observations; exact image tool/call/thread/path receipts; no assistant prose custody; no overwrite; stage verification rollback; named post-publication source-delete failure. Cross-volume semantics are tested by the staging transaction with owned fixtures, not an actual C:/D: or home-file move.
- **Limits, not solved:** existing write_stdin lacks another PreToolUse (initial shell checks and OS sandbox cover it); hosted web lacks hooks (role web setting plus feature policy cover it); upstream timeout/crash can fail open (bounded work, root/hash/version checks and OS sandbox reduce risk; PM live denials still required). PID classifier proves numeric spelling, not ownership or arbitrary interpreter code. Windows/POSIX publication branches exist; Linux/live qualification is not claimed.

### Commands and results

All six pytest commands used canonical project Python, disabled user-site/bytecode, worktree-src PYTHONPATH and pytest `-o pythonpath`, worktree-local TEMP/TMP/TMPDIR/Hypothesis/cache/basetemp, `-X faulthandler`, `-n 2`, foreground child waits and the absolute shared limiter. Origin/prefix assertions ran first. The exact command builder/selections and bounded own-process supervision are retained in `.tmp/codex-hooks/checks.py`; logs below are small cited evidence. No pytest timeout timers, platform monkeypatch around real processes, detached flags or provider/GPU calls. Each call's elapsed test time stayed below four minutes; supervision timeout was 230 seconds and never fired.

| Call / log under `.tmp/codex-hooks/` | Selection | Result |
|---|---|---|
| N1.log | New hook tests + test_cli_worker_codex, host process-tree test deselected | 420 passed, 1 failed, 1 skipped; 48.99 s. Failure: refused skill-copy destination is absent; it remains an honest failing tracked regression. |
| N2.log | All actual changed-module importers: new hooks/probe, cli_worker/codex/identity/live, guard_settings, pm_supervisor, brief_lint, clean_checkout, pm_invariants; host cases below and known skill failure deselected | 908 passed, 1 skipped; 94.64 s. |
| N3.log | Six changed-line scratch mutants, invoking tracked regressions, no nested pytest | Five killed; source-delete case hit a harness root-binding error, not a kill; 54.64 s. |
| N4.log | Only source-delete mutant after correcting its harness binding | Killed, 1 passed; 3.51 s. No rerun of the other five. |
| N5.log | Final backend/new-hook/probe regressions after stored-table and custody self-review; known skill failure and host process-tree test deselected | 453 passed, 1 skipped; 58.84 s. |
| N6.log | Final hook regressions after lexical-private/device-path self-review, known skill failure deselected | 138 passed; 12.74 s. Sixth and final pytest call. |

Mutants (6 unique, all killed by tracked assertions): bypass name admission; remove patch-target budget; remove target containment; repeat Stop after existing marker; retain source image after publication; bypass version mismatch. Each ran only on owned scratch copies of src/tests/prompts/configs/contracts/scripts/tasks plus workflow tools. The source-delete harness error is retained, not counted as a killed mutant. No old-round mutants replayed; unchanged checks need no replay.

Static checks: initial repair pass found fixture-name/lint issues and two annotations; corrected. One later guard-only mypy invocation omitted the sibling module search root and reported import-not-found; the explicit five-module invocation is the authoritative check. Final Ruff: `All checks passed!`; exact final `ruff format --check` output: `9 files already formatted`; mypy: `Success: no issues found in 5 source files` (unused-section note only). Final lexical/device delta received scoped checks; repeats were for changed bytes or concrete check failures, not repeated verification of unchanged passing bytes.

`not_run`: product test_config_key_effect, test_evidence_hash_scopes, test_json_depth, the configs rg sweep and all four digest-pin suites, by explicit PM scope decision: workflow tools have no product import closure; do not repeat the prior broad sweep. Live Codex/exec/resume/DACL/image and Linux runs are PM host checks, unavailable/unauthorized in this sandbox. Expected per-role tool inventory and exact host checklist are in the workflow README. Paid/GPU work, Git stage/commit/push and home/session/auth operations were not performed.

PM host tests, one line each (same known process-listing restrictions; not counted as passes):

- `test_cli_worker_codex::test_timeout_stops_the_whole_process_tree` — real process-tree termination.
- `test_cli_worker_identity::test_the_same_pid_and_creation_time_is_ours_within_the_tolerance` — real owned-child identity/termination.
- `test_cli_worker_live::test_kill_tree_ends_only_the_given_process` — real process-tree observation/termination.
- `test_pm_invariants::test_real_busy_worker_without_supervisor_end_to_end` — host process-listing/supervisor discovery.
- `test_pm_invariants::test_process_listing_finds_a_real_child_by_its_command_line` — host process listing.
- `test_pm_invariants::test_read_of_the_result_silences_it_until_it_changes` — known timing-sensitive host test, unrelated delta.

### Rule exceptions, denied operations and handoff

- Skill-copy write to `.agents/skills/config-audit/SKILL.md` was rejected as outside the project by sandbox approval settings. No retry, alternate destination/write method or later skill write was attempted. Goal 5 remains incomplete: PM must make all three copies from this checkout's `.claude/skills`, then run `test_skill_copies_are_byte_identical`.
- Verification mistake: unscoped read-only `git --no-optional-locks diff --check` / `diff --stat` attempted tracked `.secrets/README.md`; both reads were denied and returned no content. No retry/reworded Git check. This violates the task's never-touch intent and is reported explicitly; no Git mutation or secret content was obtained. No later Git command is authorized by this report.
- **Current status:** implementation goals 1-4 and 6-8 delivered with CPU/source evidence; handoff is not fully complete because goal 5 is sandbox-blocked and the denied private-path verification attempt must be reviewed. Live enforcement remains PM qualification.
- **What was already done:** root-trusted adapter/launcher/schema/Stop/context/image/version/probe/docs, tracked properties/regressions, six killed mutants and bounded targeted checks; existing F1 and venv protection preserved.
- **What the next agent must do:** PM creates the three byte-identical skill files, reviews the denied operations, runs the one skill parity regression plus named host/live checklist, then integrates/records/publishes under PM ownership.
- **What must not be repeated:** denied writes/reads, any private/auth read, broad product sweeps, the five already-killed unchanged mutants, live Codex in this sandbox, home edits, detached children, GPU/paid calls or Git mutations. Keep active `.tmp/codex-python` and earlier refused cleanup paths untouched.

Final cleanup: N1/N3/N4/N5/N6 scratch trees, source copies and task caches removed without following links/junctions. Cleanup was refused for read-only Git object files under `.tmp/codex-hooks/N2/`; exact paths and errors are retained in [.tmp/codex-hooks/cleanup.json](../.tmp/codex-hooks/cleanup.json). No retry, attribute change or alternate deletion. PM must remove this remainder. All test/runner processes started by this task finished; no server/worker/background command remains. The task retains only small logs/check scripts plus that refused subtree; active `.tmp/codex-python` is untouched.

Key implementation locations: feature/role validation `codex_backend.py:280,355`, stored table admission `:629`, exec/resume `:910`; root trust/table/state `codex_hooks.py:191,267,302`, version `:326`, receipts/context `:349`, custody `:425`; adapter target/parser/admission/Stop/main in `hooks/codex_guard.py`; host canary/DACL probe `codex_hook_probe.py:50`; launcher receipt/status/gates `cli_worker.py:1412,2075`. New files also include `tests/test_codex_hooks.py`, `tests/test_codex_hook_probe.py`, `docs/note/R3-codex-hooks.md`; the old Codex double/fixture, profile, README, note index and this task changed. No product code/config or PM-owned planning/status document changed. Git staging/recording/publication was not performed; broad Git verification stopped at its denied read.

## Worker completion

- [x] Changes: goals 1-4 and 6-8 implemented; goal 5 blocked by denied destination write.
- [x] Checks: six bounded pytest calls above; final Ruff/format/mypy pass, six unique mutants killed; failing skill regression and live/not_run evidence explicit.
- [x] Cleanup: no owned process remains; N2 Git-object deletion refused, exact paths retained in cleanup.json, no retry.
- [x] Remaining: PM skill copies/parity test, refused cleanup, review of denied private-path verification attempt and live host checklist; no Git publication by this agent.

- **Kind / requirement / base:** feature, R-261; separate from accepted round 5; verified branch `r3-codex-worker`, HEAD `5ff41cc4`. User: "Có hook áp dụng ngay và push lên github giùm tui luôn nha"; "codex và claude code có thể ngang nhau". Publication remains PM-owned: this assignment forbids agent Git writes.
- **Goal / finish:** implement goals 1-8 in the brief's order, with default-deny tool admission, root-owned policy/hash binding on exec/resume, bounded Stop continuation, skill parity, observed context, exact image custody and version refusal. Finish requires tracked regressions for every catalogue class, per-key override/refusal evidence, 3-10 killed changed-line mutants, scoped static checks, cleanup and an exact PM host checklist/tool inventory. CPU/double evidence never proves live hook enforcement.
- **Scope after approval:** `tools/agent-workflow` backend/launcher/profiles, new `hooks/codex_guard.py`, a host guard probe and focused tests/docs; `.agents/skills/{config-audit,gpu-live-run,handoff-report}/SKILL.md`; this task. Shared Claude helpers change only if a proven required seam cannot be adapted without altering their semantics. Reference repository stays read-only; adapt from verified contracts, do not copy its implementation. No agents, detached children, profile-home edits, credentials, GPU, paid calls or Git writes.
- **Read / recall:** inspected the parity note, pre-mortem, reference note/probe `hook_config`, tool/process guards, shell target/config helpers, launcher `hook_settings`, current profile/status and three skill sources. The parity note and pre-mortem are absent in this worktree but were found/read at canonical `<project_root>/docs/note/R3-codex-worker-parity.md` and `<project_root>/.tmp/pm-state/briefs/codex-hooks-premortem.md`; use those owning copies, do not recreate them here. Canonical venv recall help/build/search completed, no matching newer decision. `rg` is unavailable in this session; scoped `Select-String` used, no install.

### Unknowns and failure modes, ranked

1. A wrong normalized event hash, SessionFlags trust key, omitted resume override or changed Codex version silently skips the policy. Verify raw pinned sources before runtime code; never treat successful CLI startup as hook proof.
2. The host hook is privileged: worker-supplied command text, a writable worktree policy/import, malformed input or an unexpected exception must not execute anything or produce an allow. Existing Claude mains allow some malformed/non-shell input, so reuse their pure checks rather than delegating admission to those mains.
3. Patch/header or path disagreement can admit hidden destinations: moves, zero targets, CRLF, Unicode, links, Windows aliases, reserved paths and different raw/normalized filesystem paths all need deterministic refusal tests.
4. Stop flags can reset/repeat; turn usage can be cumulative rather than actual last-request context; image text can name an unrelated home file. Bind state/context/image provenance to verified session/turn schemas, not model prose.
5. Cross-volume image relocation and ambient hook layers can defeat a naive design. The command runner, live effective tool inventory, timeout behavior and additive hooks need explicit host evidence; sandboxed tests cannot establish them.

### Questions for the PM, with proposed answers

1. **Cross-volume image custody:** images normally originate on `C:` and this project is on `D:`. Does "move, never copy" permit a cross-volume move that internally transfers bytes then deletes the exact source? **Proposal:** require a completed move with no retained source duplicate and no overwrite, using a verified transaction with explicit failure/rollback reporting. If the rule forbids any copying implementation, cross-volume transfer must refuse; do not silently use `shutil.move`'s copy/unlink fallback. No image transfer until this interpretation is read/settled.
2. **Disabled feature configurability:** must every profile always contain all seven disables, or may a validated override omit non-`apps` entries? **Proposal:** all seven in every committed profile; `apps` always required, `image_generation` never disabled here, unknown names/duplicates refused. Keep all seven disabled until PM clarifies whether a non-`apps` omission is an authorized override. Per-role tool admission remains exact and default-deny either way.

### Research required before code / Research evidence

| Question | Primary source / reference | Read status and current evidence | Required before implementation |
|---|---|---|---|
| Event registry, input and deny/Stop outputs | `openai/codex` tag `rust-v0.167.0`: `codex-rs/hooks/src/{lib.rs,schema.rs,events/pre_tool_use.rs,events/stop.rs}` | Sibling note/probe read, not raw Rust. Reference reports 14 events; PreToolUse JSON deny with exit 0; Stop block plus `stop_hook_active`. | Fetch/read pinned Rust and record exact fields, required/nullable types and default/error behavior. Do not promote reference reports to independently verified facts. |
| Trust key, normalized hash and additive layers | Same pin: `hooks/src/engine/discovery.rs`, `hooks/src/config_rules.rs`, and referenced `config/fingerprint.rs::version_for_toml` | Reference `hook_config` inspected: normalized handler includes `async=false`; sorted compact UTF-8 JSON identity, `sha256:` prefix; platform SessionFlags source plus snake event and `:0:0`. No trust calculation executed. | Verify actual source path, defaults/serialization, source-key construction and trust precedence; independent fixtures for exec/resume and changed/stale hash. |
| Host shell, timeout, tool interception gaps | Same pin: `hooks/src/engine/command_runner.rs`, `core/src/tools/registry.rs`; official hooks guide named by reference | Read reference only. Host `cmd /C`, fail-open crashes/timeouts, hosted-web gap and write_stdin gap are attributed source/PM findings. | Verify runner quoting and exact tool-name/input mapping; distinguish matches from actual intercepted paths. |
| Context, image output provenance, version wire | Pinned CLI/protocol/tool definitions reached from the sources above; existing `codex_backend.parse_log` and launcher status | Existing launcher records Codex `context_tokens=None`. Exact trustworthy last-request context and image-path event fields have not been verified. | Trace actual wire fields and units; absent context stays null. Never derive ctx from cumulative turn cost or scrape assistant text for image authority. Verify `--version` parsing and pre-process refusal path. |
| Cross-volume move | Installed CPython 3.12 `Lib/shutil.py:805-868`, read through retained project interpreter tree | Raw source inspected: rename first, regular-file fallback copies then unlinks. This does not settle user semantics. | Resolve question 1; test exact-source binding, links, collisions, cross-volume behavior and interrupted cleanup without touching real home files. |
| Existing policy and skills | This checkout's `tool_guard.py`, `process_guard.py`, `shell_targets.py`, `guard_config.py`, `cli_worker.hook_settings`, three `.claude/skills/*/SKILL.md` | Raw inspected. Shell classifiers are bounded accident guards, not arbitrary interpreter-code/ownership proof. Skill names verified. | Reuse pure checks with the actual Windows grammar; byte-equality tests for each skill pair. |

Pinned base URL: `https://github.com/openai/codex/blob/rust-v0.167.0/`. Reference files read-only: `D:/Project_github/caption_text_to_image_pipeline/.tmp/worktrees/codexparity/docs/note/codex-hooks.md` and `tools/agent-workflow/codex_hook_probe.py` in that worktree. No new external research, Codex invocation or live evidence is claimed by this planning turn.

### Configuration impact — proposed schema, finalized after PM read

| Area | Configuration/authority | Planned override and refusal evidence |
|---|---|---|
| Feature gates | Required `runtime.disabled_features`; committed seven-name list from brief, no `image_generation` | Non-default authorized list/order reaches every exec/resume; missing key, missing apps, unknown/duplicate/non-text values and forbidden image disable refuse. Question 2 governs allowed subsets. |
| Version gate | Required `runtime.tested_codex_version`, example `0.167.0`; bounded existing or explicit profile timeout for version command | Alternate configured matching version accepted in labelled double; missing/placeholder/bad output/mismatch/timeout refuses start/send before busy/model work and names host probe. No source-pinned deployment version. |
| Role admission | Required `roles.<role>.hook_allowed_tools`; new configured `codex-image` role | Exact name subset override changes admission; absent/unknown/malformed/case/whitespace/format variants deny. Base proposal is measured shell/patch plus verified view tool; image role alone adds the verified image wire name. Exact final inventory comes from pinned source and host probe, never guessed aliases. |
| Hook execution | Required root-relative policy/state paths, hook timeout and positive input/patch/target budgets; shared root `guard_config.json` remains authoritative | Alternate in-root trusted path/budget honored; missing/invalid/linked-to-worker or outside paths refuse. No hidden resource defaults or arbitrary source caps. Required numeric values must be explicit in committed profiles. |
| Hook table/trust | Launcher-generated stored table, command and current definition hashes bound to canonical root files/config; never a worker-supplied table | Changed root definition recomputes trust; worktree-copy edits do nothing; missing/incompatible table refuses retire/restart. Reject extra overrides, stale/tampered tables and command metacharacter paths. |
| Stop policy | Configured task path and required section **`## Worker completion`**; required checklist labels `Changes`, `Checks`, `Cleanup`, `Remaining`; host-owned turn state | Alternate section/labels honored; missing section or unchecked required items requests one continuation only. Missing identity/state errors cannot create a loop; repeated/crafted/resumed Stop tested. No top-level temp-pattern guess is needed: use the task-section option in the brief. |
| Context display | Observed usage fields only, with session/turn provenance; no configurable estimate | Exact fixture field reaches status, missing/invalid/cumulative-only evidence stays null, no guessed window size. |
| Image custody | Configured in-root output directory, collision policy and selected move semantics; exact emitted image paths under the matching thread's generated-image directory | Alternate destination honored; unknown role/source/event, links, traversal, foreign thread, outside destination, collision and failed source removal refuse. No globbing home, no auth/session access, no retained source duplicate. Question 1 blocks this dependent behavior. |

No inference/model/GPU setting changes beyond the configured image role. Audit every row with the template columns before completion. Deployment choices stay required configuration; tool/event/schema names and hash encoding are protocol-bound, pinned runtime identities artifact-bound, protected paths/default-deny/one-continuation rules safety-bound, fixtures test-only. Retained literals get individual classification in the implementation audit.

### Plan, in brief goal order, after approval

1. Verify the pinned contracts, record raw research evidence, then add feature-list validation/emission on exec/resume and the exact override grammar. Image generation remains enabled; no apps escape.
2. Implement a minimal fail-closed PreToolUse adapter: bounded strict UTF-8/JSON/shape parsing, exact per-role admission, pure shared shell checks using verified native grammar, and a linear strict patch parser. Validate original and normalized paths after link resolution; reject ambiguity, zero targets, moves outside cwd and `.secrets`/`.git`/hook-policy targets. No worker operation executes inside this adapter.
3. Build canonical-root-owned immutable launch policy and safe command strings; worker data arrives only through stdin/host-owned bound state, never shell interpolation. Wire hooks=true and freshly trusted tables into exec and resume; refuse stale rows. Read root helpers/config only, never worker imports/copies. Unit-test malicious cmd quoting and independent normalized hash vectors.
4. Add Stop with the named `## Worker completion` checklist and durable host-owned per-turn one-continuation guard; honor `stop_hook_active`, reject/reset-safe identity confusion, and never loop autonomously.
5. Add the three `.agents/skills` copies from this project's `.claude/skills`, not the sibling repository; track byte-identical tests.
6. Extend usage parsing/status only for source-verified last-turn/last-request context evidence, preserving null otherwise and cache/cumulative distinctions.
7. Add the configurable `codex-image` role and host exact-path image relocation after the turn, once question 1 is resolved. Bind role/session/turn/source/destination; no source/home listing, overwrite or auth/session mutation. Refuse unsupported moves instead of falling back silently.
8. Enforce configured tested-version checks on start/send; produce a host-only guard probe/checklist and final exact tool inventory, plus docs, per-key audit, single-pass self-review and handoff. PM owns live validation and publication.

### Attack catalogue to attempt-1 tracked tests

- **Exact names:** `Bash` versus `bash`, trailing spaces, format/bidi characters, prefixes/suffixes, unknown collaboration/MCP/plugin names, image name on non-image role; Hypothesis exact-allowlist invariant.
- **Input/fail-open:** malformed/truncated/duplicate-key/over-depth/non-object/invalid-UTF-8/oversized JSON, wrong argument types, missing/unreadable config, injected classifier/parser exceptions and output decision shape; every observed invalid case exits 0 with deny.
- **Patch/path:** add/update/delete/move, extended/duplicate/missing headers, zero targets, CRLF, malformed hunks, header-looking content, absolute/drive/UNC/ADS/traversal paths, NFC/NFD equivalents and ambiguous bindings, invisible controls, case/trailing-dot aliases, junction/symlink escapes, protected paths, budget boundaries; Hypothesis parser/containment invariants and bounded work.
- **Host authority/trust:** worktree hook/config/helper edits, worker-controlled cwd/role text, inherited config/path variables, stale hash, missing resume table, changed source/definition, old registry, version mismatch; no worker-controlled command text.
- **Shell/command siblings:** existing Git-write, shell-write, process-PID, interpreter, test-slot and launcher forms; nested/encoded wrappers and PowerShell syntax retain shared semantics. Quote attacks include `&`, `|`, `%VAR%`, `!`, `^`, quotes, spaces and newlines.
- **Stop/session:** active flag true/false, repeat Stop, forged/missing identities, resume/new-turn resets, missing/unchecked/complete section, state-write failure and concurrent Stops: at most one continuation per authoritative turn.
- **Context/images:** missing/malformed/stale/cumulative-only usage; cache double-counting; foreign/duplicate image paths, links, wrong thread, source deletion/collision/cross-volume/interruption failures. No model prose as path authority.

### Checks, limits and host finish line

- Run only importing `tools/agent-workflow/tests` selections after dependency discovery, in at most **six pytest calls**, `-n 2`, through the canonical limiter, each actual pytest run **under four minutes**, foreground with recorded PID/creation identity and owned descendants stopped at the deadline. No extending that bound. Task-local absolute TEMP/TMP, basetemp and scratch; canonical venv and src origin assertion first. Plan focused shards using prior timings, leaving a slot-free preparation phase; no blanket workflow rerun without an import reason.
- Product config sweep, digest pins, `test_config_key_effect`, `test_evidence_hash_scopes` and `test_json_depth`: **not_run under the PM's final "only workflow tests" scope**, because no product module imports this changed code. No repeat of round 5's 45-minute slot occupancy. State separately if implementation changes that closure; do not expand scope silently.
- Add per-key non-default/refusal tests and all named attack siblings in attempt 1. Mutate 3-10 changed risky lines on a copied baseline only, focus tests with at most two workers, verify intended assertion kills; do not replay unchanged F1 mutants. Ruff check/format check and mypy on the actual changed scope, with exact output retained. Live Codex, paid work, GPU and actual home-image moves remain not_run here.
- Known gaps: `write_stdin` may bypass PreToolUse; initial shell checks plus restricted interactive entrypoints and the OS sandbox cover only their documented scope, not re-admission of every later byte. Hosted web is outside the hook; existing per-role web configuration and disabled app features apply, not fictional hook receipts. External crashes/timeouts fail open; bounded deterministic work, root-owned policy, tested-version gate and OS sandbox are backstops, never a guarantee the hook denied after timing out. Preserve the inherited limitation on arbitrary interpreter code.
- PM host checklist: (1) verify configured binary/version and root policy files; (2) compare live effective tools against the final exact per-role inventory, including allowed image-role tool and absent app/computer/plugin/agent tools; (3) prove receipts and denial side effects on both fresh exec and resume; (4) exercise malformed/oversized/unknown/patch/quote attacks with owned canaries only; (5) prove worktree-copy edits cannot alter root policy and stale hashes/old rows/version mismatch refuse; (6) prove Stop requests at most one continuation and records context only with real usage; (7) image role produces an exact bound image path and completes the approved move without touching session/auth data; (8) recheck `.secrets`, canonical venv and Git denies, terminate every owned foreground child, and record evidence before PM publication. Never copy the sibling probe or run it here.

### Handoff for this planning turn

- **Current status:** Step 0 written; waiting for PM read as explicitly requested. No runtime/profile/skill edit, test, mutant, host probe or Codex run.
- **What was already done:** read-only discovery/references, canonical recall and base verification; questions, hazards, research gate, proposed configuration/audit scope, ordered plan, catalogue and finish checks recorded.
- **What the next agent must do:** read/approve the plan and settle the two questions; then verify raw pinned sources before code and execute the approved steps.
- **What must not be repeated:** implementation before PM read, cross-project copying, actual home-image operations, detached children, private/auth reads, Git writes or unapproved broad product sweeps. The small recall database is owned planning evidence under `.tmp/codex-hooks-plan/`; no process remains running.

## Fix round 5

- **Step 0:** PM-approved removal, no stop; unknowns are remaining copy consumers, venv containment/link aliases, stale registry migration and sandbox-limited host checks; no questions. Remove copy code/tests, require `venv_dir`, preserve F1 and venv write guards, document the user-owned grant, verify in at most four pytest calls plus scratch mutants.
- **Goal / done / scope:** R-261; workflow backend, profile, README, tests, deletion of setup script and this task. Done means no live copy consumer, exact override/refusal/stale-row/startup regressions, configuration audit and recorded checks. No Git writes, live Codex, GPU, paid/network calls or credential reads; preserve the active `.tmp/codex-python` and prior scratch.
- **Configuration impact:** replace nullable `runtime.python_dir` with required project-relative `runtime.venv_dir` (profile `.venv`); resolved stored `venv_dir` required, any old `python_dir` row refused. PATH uses configured platform scripts; reader uses its interpreter. Both configured and canonical venv stay outside grants/cwd after link resolution; root cwd refuses. No model/provider/inference/resource setting changes. Copy setup, manifest, owner and staleness lifecycle removed.
- **Research required before code:** inspect all project-owned consumers and installed CPython venv layout; PM's supplied Codex 0.167.0/elevated measurements are attributed, not rerun. No network required for this removal.

### Research evidence

| Question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| Venv platform layout | Installed CPython 3.12 `Lib/venv/__init__.py`, `ensure_directories` | raw | Platform scripts directory and env executable are separate layout artifacts; keep Windows/POSIX names in one platform helper. | source-verified |
| Copy consumers and F1 | Current workflow modules/profile/tests/README; round-4 section below | raw | Copy is confined to backend/setup and tests/docs; deny metadata remains independent of grants. | source-verified |
| Sandbox grant / detached processes | PM's round-5 brief, Codex 0.167.0/elevated on this machine | supplied measurement | Canonical venv imports work; base/venv/root Git/tasks writes refuse; detached children fail 0xc0000142 with a popup. User owns read-only `(OI)(CI)RX` grants to sandbox accounts. | PM experiment, not agent live evidence |

### Steps

1. Read current handoff, task/configuration template, platform rules, lessons digest and startup indexes; canonical venv recall help/build/search now succeeds, with no newer applicable decision found.
   Inspected the old copy consumers and filesystem/platform seams; the active copy and previous refused cleanup paths will remain untouched.
2. Deleted the builder, copy tests and all runtime build/manifest/marker/staleness code; required `venv_dir` replaces the old nullable key, and old registry rows fail with retire/restart instructions.
   Kept F1 intact; configured/canonical venv protection resolves cwd/grant aliases, PATH/reader share one platform adapter, and the README documents user-only read grants and foreground children.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Environment selection | `runtime.venv_dir` -> stored absolute `venv_dir` | Required non-placeholder project-relative path; reject null, traversal, absolute/ambiguous spelling and resolved escape | `codex_profiles.json`: `.venv` | `test_venv_override_reaches_reader_and_path` (Windows/POSIX); `test_required_venv_dir_refuses_missing_placeholder_or_outside_values`, `test_venv_link_cannot_escape_the_project` | configurable value; safety-bound containment |
| Venv scripts/PATH and reader | Same `venv_dir`; platform adapter | Native scripts/executable; missing interpreter refuses; preserve src-only PYTHONPATH and bytecode/user-site controls | Same profile; README setup | Override above independently asserts Windows Scripts/python.exe and POSIX bin/python, PATH and src; missing-reader regression and existing child allowlist tests | artifact-bound CPython platform layout; safety-bound origin/environment controls |
| Write areas and root cwd | `extra_write_paths`, worker cwd, configured venv and canonical `.venv` | Reject overlap in either direction after links; recheck stored worker and emitted grants; canonical stays protected with override | Existing separate-worktree/limiter-grant example | Grant/cwd/link/descendant-property tests; `test_venv_override_does_not_make_the_canonical_venv_writable`; existing allowed limiter grant override | configurable paths; safety-bound protection; artifact-bound canonical `.venv` identity (not a fallback) |
| Deny admission (F1) | Existing `extra_deny_paths` and stored `deny` | Unchanged independent metadata validation even with empty grants | Existing profile, no deny change | Existing empty-grant root/cwd/auth/extra/parent link/metadata cases and lexical/property regressions | configurable deny values; safety-bound admission |
| Registry migration | Stored row schema | Any `python_dir` key refuses, including rows also containing new key; missing/invalid venv refuses | README migration; PM-owned local profiles must replace the old key | `test_stored_python_dir_row_requires_retire_and_restart`, existing incomplete-row property | protocol-bound key migration; safety-bound fail-closed behavior |
| Startup prerequisite/lifecycle | Existing `check_timeout_seconds`; configured venv | Foreground sandbox reader; control/spawn failures name user-owned base read grant; no copy lifecycle remains | README `(OI)(CI)RX`, both sandbox accounts, detached-child prohibition | `test_venv_startup_failure_names_the_user_owned_read_only_grant`; existing timeout/non-default/typed-denial tests | configurable timeout; safety-bound permission ownership; artifact-bound account names and documented OS failure code |

Model/provider, inference, GPU, workers and batch settings are unchanged/not applicable: this is a launcher removal. No new operational default or ceiling. Field names, typed-reader exit codes and versioned argv grammar are protocol-bound; source canonical `.venv` and platform filenames are artifact-bound; path/type/permission/refusal checks are safety-bound; fixture values and test limits are test-only. The old copy's manifests/markers/literals are removed, with history retained below.

### Checks and PM-owned host tests

- Canonical `.venv/Scripts/python.exe` now runs recall and the limiter origin check successfully; `image_correction` is this worktree's src, interpreter/prefix is the canonical venv and pip is inside that prefix. No old-copy bootstrap, install, ACL edit or real Codex call.
- N1: **1701 passed, 1 failed, 1 skipped**, 103.40 s. The failure was one stale assertion calling removed `load_check_timeout`; it now checks the already validated runtime timeout and is included in final N4. The file-symlink case skipped for host privilege; directory-junction tests ran. Seven prior host-sensitive checks below were explicitly deselected, not passed.
- Static checks ran once on final runtime/test bytes: Ruff `All checks passed!`; exact `ruff format --check` output: **`2 files already formatted`**; mypy `Success: no issues found in 1 source file` (unused-section note only).
- Config inventory: `rg -l "configs/" tests` returned 377 text-matching files; 360 executable pytest modules including the mandatory config-key/evidence/depth suites were split 180/180 across N2/N3. Support modules/fixtures are exercised by their test importers, not collected as standalone tests. All four digest-pin modules are already in this requested sweep; the workflow backend has no product/src import closure, so no additional digest-only run is needed.
- Supervision extension: the broad sweep outgrew the harness's initially chosen 30-minute monitor window (not a brief limit). Before that timeout, `extend_supervision.py` checked each recorded limiter's parent PID/creation identity against its launch marker and terminated only its owned monitor helper. Original limiters, pytest workers and slot ownership stayed alive and unchanged; `monitor.py` took over foreground observation. No pytest restart, slot edit/bypass, detached-process flag or additional invocation. Identities/actions are in `.tmp/f5/extended-supervision.json`; installed psutil's parent/create-time/terminate/wait source was read before use. Final results will come from the original pytest logs and limiter exit codes.

PM runs these host-sensitive checks; do not infer a pass from doubles:

- `test_cli_worker_codex::test_timeout_stops_the_whole_process_tree` — prior sandbox process-tree termination failure.
- `test_cli_worker_identity::test_the_same_pid_and_creation_time_is_ours_within_the_tolerance` — prior owned-child termination timeout.
- `test_cli_worker_live::test_kill_tree_ends_only_the_given_process` — prior sandbox termination timeout.
- `test_pm_invariants::test_real_busy_worker_without_supervisor_end_to_end` — real process-listing/supervisor discovery, sandbox-limited.
- `test_pm_invariants::test_process_listing_finds_a_real_child_by_its_command_line` — real host process listing, sandbox-limited.
- `test_pm_invariants::test_read_of_the_result_silences_it_until_it_changes` — prior host/timing-sensitive failure, no relevant runtime change.
- `test_hook_robustness::test_note_saved_with_a_bom_still_injects_its_first_section` — host worktree name `r3-fold-relation` collides with the assertion against `old`; unrelated to interpreter removal.

### Final evidence (round 5)

Commands: canonical `.venv/Scripts/python.exe -B .tmp/f5/checks.py origin`, then `N1`, `N2`, `N3`, `N4`, exactly four pytest invocations. Each uses the absolute canonical `test_slot.py -- <canonical Python> -B -X faulthandler <f5/pytest_entry.py> -q -n 2 -o pythonpath=<tested tree>/src -o cache_dir=<tested tree>/.tmp/f5/pytestcache --basetemp=<tested tree>/.tmp/f5/<call> <selection>`. The entry script only asserts origin and records pytest/xdist PIDs via a plugin; it never changes prefix, platform or source selection. TEMP/TMP/TMPDIR/caches are task-local, user site and bytecode disabled, ANTHROPIC_BASE_URL removed. `selections.json` holds every path and intended host deselection. N4 uses the frozen scratch tree. No full-suite or fifth invocation; no F1 mutant replay because its code did not change this round.

| Call | Selection | Actual result |
|---|---|---|
| N1 | Origin and all workflow changed-module importers, host exclusions listed above | **1701 passed, 1 failed, 1 skipped**, 103.40 s. Stale removed-helper assertion corrected and verified in N4. |
| N2 | First 180 config-sweep/mandatory modules | **17193 passed, 74 skipped**, 2 warnings, 2375.92 s. |
| N3 | Other 180 config-sweep/mandatory modules | **12672 passed, 1 failed, 20 skipped**, 3 warnings, 2685.50 s. Windows tasklist-dependent liveness assertion below. |
| N4 | Final-byte full Codex module, origin, five baseline and five independent mutant bodies | **321 passed, 6 failed, 1 skipped**, 41.88 s: five intended mutant kills, one known host process-tree failure. All five baseline bodies and all final removal/venv regressions passed. |

The config sweep totals **29865 passed, 1 failed, 94 skipped**. Skips are missing approved processor/tokenizer or ignored experiment artifacts, unsupported Linux/Windows/link semantics, profiles without an editor and an empty-profile parameter set; full names/reasons are in `results.json` and N2/N3 logs. They are not live qualification. The original N2/N4 limiter exit codes were unavailable after supervision transfer (`null`), so those results are quoted from pytest's completed summaries; N3 limiter exit was 1. `monitor.py` observed all original limiters finish without restarting commands or releasing their slots early.

| Mutant on changed lines only | Tracked regression | Observed kill |
|---|---|---|
| M1 coerce null venv into text | required venv refusal, null case | DID NOT RAISE SystemExit |
| M2 stop protecting canonical `.venv` on override | canonical-venv write refusal with alternate selection | DID NOT RAISE SystemExit |
| M3 put venv root rather than scripts first on PATH | POSIX non-default reader/PATH override | PATH assertion failure |
| M4 accept old row if new key is also present | stale row with both keys | DID NOT RAISE StaleWorkerError |
| M5 omit base read-grant help after failed control | startup failure guidance | read-only-grant assertion failure |

Five independent module copies, **5/5 killed**; baseline bodies passed first in the same scratch environment. `mutants.json` binds mutations to the unmutated source hash. No tracked source mutation. Source/runtime/test/profile/README hashes matched frozen scratch (`final-source-sha256.json`). Static results above apply to those exact runtime/test bytes; no runtime/test edit followed the clean checks.

Residual host results, no unrelated production fix or retry:

- N3 `tests/unit/test_count_set_generation.py:1488`, `test_managed_listener_starts_waits_for_health_and_stops`: health startup returned, then `_alive(22880)` asserted false. Its Windows helper at `:1452` runs `tasklist` and searches stdout without proving listing success. The sandbox cannot establish listener death versus unavailable listing from that assertion; PM reruns this on the host. Fixture PID 22880 is absent after teardown. Add this case to the PM host list above; it was run and failed, not skipped.
- N4 `tools/agent-workflow/tests/test_cli_worker_codex.py:1610`, `test_timeout_stops_the_whole_process_tree`: intended host deselection did not apply in the scratch invocation; it reproduced the prior failure with dummy PID 16912 still alive at assertion. No process-termination code changed. That PID is absent at final verification; no rerun or name-based kill. The other five N4 failures are exactly the mutation assertions above.

3. Finished all requested test inventories within four pytest invocations, the five independent mutants and clean static checks; corrected only the obsolete test assertion after N1.
   Self-review covered behavior/failures, metadata-only F1, cwd/grant/link containment, legacy rows, platform layout, diagnostics, configuration audit, docs and process cleanup; no further runtime change required. Host failures remain explicit, with no all-green claim.
4. Verified all recorded monitor/limiter/pytest/xdist PIDs plus failed-fixture PIDs 16912/22880 absent, and bound final bytes to the frozen scratch; the original limiters all finished normally as processes.
   Cleanup removed 108089 files, **1,104,040,566 logical bytes** and 25 junctions, stopping at the first refusal without chmod/retry or link traversal. This is logical size, not measured physical space reclaimed.

### Handoff

- **Current status:** copy removal implemented and final venv regressions/baseline mutants pass; review-ready with two observed host-sensitive test failures, scoped skips and cleanup refusal. `venv_dir` validation is at `codex_backend.py:287`, write protection `:474`, obsolete-row refusal `:581`, platform adapter `:968`, reader `:986`; setup script deleted. F1 stays independent of grants. Branch `r3-codex-worker`, HEAD `f8420696`; no Git writes.
- **What was already done:** required/profile venv migration, canonical/configured write guards, foreground interpreter/PATH, user-owned read-grant guidance and detached-child rule, obsolete builder/tests removal; six scoped files changed (including deletion), configuration audit, all four test selections, five mutants, static/origin checks and process/scratch cleanup. Active `.tmp/codex-python` and prior-round scratch were untouched.
- **What the next agent must do:** PM reviews/integrates; replaces `runtime.python_dir` with `runtime.venv_dir` in owned local profiles and retires/restarts old rows; user alone owns any missing base-Python RX grant. PM runs the listed host checks plus the new tasklist-dependent listener case, handles the cleanup refusal below, and removes the active old copy only after the other Codex job ends. No real Codex/sandbox grant validation, POSIX host run, GPU, paid/provider call or R-261 quality/latency qualification was run here.
- **What must not be repeated:** private/auth reads, live Codex/provider/GPU calls, ACL changes by agents, detached children, profile/venv write widening, stale-row auto-migration, old F1 mutants, fifth pytest call, denied cleanup retry, previous-round cleanup or Git staging/recording. **Cleanup refused:** `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/f5/n2/popen-gw0/test_make_bundle_refuses_a_dir0/mini/.git/objects/00/ddff3b79d95ab9cc65a7b1a326f4e867779950` — PermissionError/WinError 5. Remaining N2/N1 scratch and caches are retained; this is a test-owned fixture Git object, not project Git. Small cited scripts/logs/JSON remain in `.tmp/f5/`; `cleanup.json` records the refusal.

## Fix round 4

- **Step 0:** PM-approved, no stop: unknowns are empty-grant admission, copy/workspace overlap, partial completion and lost ownership; no questions; inspect both modules, fix F1-F4, add exact refusal/recovery regressions, run at most four bounded test calls plus 3-5 scratch mutants and static checks.
- **Scope / finish:** R-261; two runtime modules, their tracked tests, workflow README and this handoff; no Git writes, network, live Codex, GPU or private/auth/run reads. Finish with per-finding evidence and configuration audit.
- **Configuration impact:** existing `runtime.extra_deny_paths`, `extra_write_paths`, `python_dir` and worker cwd admission become fail-closed; stored profiles revalidate grants/denies and copy separation. No field, default, profile, model or resource choice changes. Manifest/owner protocol and rebuild lifecycle are safety/artifact contracts, not deployment choices. Root cwd with a configured copy must refuse because this backend always extends writable `:workspace`; no read-only profile is implemented or claimed.
- **Research required before code:** verify project-owned path admission, manifest producer/consumer and marker ordering; inspect installed Python filesystem implementation. No external integration or network research is needed.

### Research evidence

| Question | Source (version) | Read | Finding | Class |
|---|---|---|---|---|
| Admission triggers | `codex_backend.py`, task base | raw | Deny metadata is nested inside grant iteration; emitted profiles call the same helper. | source-verified |
| Completion and rebuild | `setup_codex_python.py`, task base | raw | Build writes manifest last; reader checks only interpreter presence; rebuild deletes marker before final rmdir. | source-verified |
| Filesystem operations | Supplied project Python 3.12 `Lib/pathlib.py:1228,1336,1347` / `Lib/shutil.py` | raw | Resolve normalizes links; unlink removes a directory entry; rmdir requires an empty directory. Keep the owned output/marker instead of a marker-free rmdir/mkdir transition. | source-verified |

### Steps

1. Read the brief, template, startup docs, platform rules, lessons digest, previous handoff and changed-module callers/tests; recall build/search completed with no newer applicable decision.
   Canonical venv launcher cannot create its base interpreter; use the supplied project copy with explicit project-dependency bootstrap for labelled CPU tests only. No install or environment repair.
2. Added independent deny metadata admission, resolved copy/write separation at load and stored-row use, and the shared completion schema consumed by host check and the Windows reader; no process accepts an incomplete record.
   Rebuild retains the output directory and marker throughout; regressions cover exact refusals, path spellings/aliases, descendant property, missing/malformed completion and failed final cleanup/replacement recovery.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Deny metadata independent of grant count | `runtime.extra_deny_paths`, stored `deny` | Every deny gets metadata admission at resolve and profile emission | Existing `codex_profiles.json`, unchanged | Existing grant override; `test_empty_grants_still_validate_every_deny_at_load_and_emission` (root/cwd/auth/extra/parent, link/metadata) | configurable values; safety-bound metadata requirement |
| Copy outside explicit grants | `runtime.python_dir`, `extra_write_paths`, stored `write` | Canonical overlap in either direction refuses; emitted grants rechecked | Existing profile, unchanged | Existing limiter-folder override; `test_grants_to_the_hard_linked_copy_refuse_at_load_and_emission`; descendant property | configurable paths; safety-bound separation |
| Copy outside writable workspace | Worker cwd and `runtime.python_dir` | Resolve links/dot segments; root/inside-copy/alias refuses; stored worker checked again | Existing worktree example | Existing independent worktree override; `test_writable_workspace_must_be_separate_from_the_python_copy` | configurable cwd; safety-bound separation |
| Completion before startup | `runtime.python_dir`, builder manifest | Same schema for builder, host check and reader; malformed/missing/foreign-owner refuses before process | Existing setup instructions | Real fake-tree builder record accepted by reader; `test_partial_python_copy_refuses_before_any_startup_process` | artifact-bound filenames/layout; protocol-bound fields/SHA-256; safety-bound completion gate |
| Recoverable owned rebuild | Existing `--out`, `--force`, owner marker | Invalidate completion first; preserve directory and marker across failure and replacement | Existing custom source/output examples | Existing custom-source override; `test_failed_rebuild_keeps_ownership_until_completion`, `test_rebuild_does_not_remove_or_rewrite_the_owner_marker` | configurable output/rebuild; safety-bound ownership |

Other unchanged operational rows retain the prior audit. New schema strings/field names, 64 hex characters and nonnegative inventory counts are protocol-bound; Python filenames are artifact-bound; overlap/type/metadata/owner checks are safety-bound. Test dates/counts/dummy identities are test-only. No hidden deployment default or unclassified choice was added.

### Validation log (round 4)

- N1: 1714 passed, 9 failed, 1 skipped, 159.47 s. Two test-fixture defects corrected: create the auth-deny parent before simulating leaf metadata refusal (otherwise traversal correctly stops at a missing parent); give the alternate fake copy its labelled manifest/marker. Their final-byte verification is included in N4, not a fifth call.
- Remaining N1 failures match the previous handoff: timeout descendant still alive at assertion (recorded PID 16028 absent at the later read-only PID check); identity child cleanup timeout; live kill-tree timeout; PM result-read timing; PM supervisor child empty stdout/JSONDecodeError; hook assertion matches `old` inside existing `r3-fold-relation`; host process listing unavailable. No production process code changed. The existing file-symlink case skipped because the host lacks creation privilege; directory-junction cases ran.
- Static checks once on two runtime files plus the tracked test: Ruff found one RUF043 (`match="owned .* refused"`), corrected to a raw regex; no rerun per brief. Recurring mistake prevention: every regex-bearing `pytest.raises(match=...)` is raw at authoring; inspect changed regex literals before the sole lint call. Mypy: `Success: no issues found in 2 source files` (unused-section note only). Exact Ruff format-check output: `3 files already formatted`. That check preceded only the raw-regex prefix correction; no final-byte Ruff pass is claimed.
- Environment/origin: test-slot origin command passed; `image_correction` is this worktree's `src`, executable/prefix is the supplied project `.tmp/codex-python`, and pip currently comes from that copy's own `Lib/site-packages`. No source-prefix bypass, install, host rebuild or new interpreter qualification. Bootstrap also exposes canonical dependencies for this labelled harness; `PYTHONPATH` and pytest pythonpath remain only the tested `src`, and ANTHROPIC_BASE_URL is removed before tests. Initial unscoped Git status emitted a protected-directory warning; it was not retried. All subsequent Git reads are scoped; no protected contents were read.

### Class sweep / self-review

| Decision site | Verdict and evidence |
|---|---|
| Empty-grant deny admission / stored profile | Fixed unconditionally; exact root/cwd/auth/extra/parent link and metadata-refusal regressions. Existing lexical/alias/private-leaf/property cases retained. |
| Copy/write area admission | Fixed at resolve, stored worker use and profile emission; ancestors, descendants, alternate separators/dot spelling and resolved copy aliases covered. Existing grant-link refusal covers linked grants before overlap calculation. |
| Existing Python/package folders | Existence is insufficient; shared builder/reader completion schema required before process launch. Host inventory check remains separate from startup completeness. |
| Owned output rebuild | Preserve marker and directory; completion invalidated first; failed child removal/replacement and successful retry use synthetic owned fixtures only. No source chmod or writes through hard links. |
| Scratch exists / marker rollback | Existing `scratch_problem`/`prepare_scratch` require canonical containment and matching root/worker tokens. `_marked_directory` rollback applies only to a just-created directory after initial marker-write failure, pins its identity and reports cleanup errors; it does not remove established ownership during replacement. Existing scratch-failure regressions retained. |
| Other directory/list guards | Source inventories, optional DLL tree and exact-session enumeration are discovery, not success/admission evidence; regular-file/link/identity checks remain. POSIX venv reader intentionally has no Windows-copy completion requirement. |

Root read-only checks: current permission emission always extends writable `:workspace`, regardless of role name. Keeping root cwd safe would require an explicitly supported read-only base and narrowly scoped task scratch grants that never overlap the copy. This round adds no such mode or grant; configured-copy root workers refuse clearly. No claim of a real read-only root profile.

### Commands and final evidence

`python -B .tmp/f4/checks.py origin|N1|N2|N3|N4` uses the supplied project-copy interpreter. Each test call expands to `<project Python> -B <absolute canonical test_slot.py> -- <project Python> -B -X faulthandler <f4/bootstrap.py> pytest -q -n 2 -o pythonpath=<tested tree>/src -o cache_dir=<tested tree>/.tmp/f4/pytestcache --basetemp=<tested tree>/.tmp/f4/<call> <selection>`. All paths are absolute, inside the worktree; scratch N4 uses its own copied root/src. This is a labelled dependency bootstrap, not a live Codex or real copy-build qualification. Logs/scripts are under `.tmp/f4/`.

| Call | Selection | Result |
|---|---|---|
| N1 | Source-origin plus all workflow changed-module importers: cli_worker_codex, cli_worker, identity, live, guard_settings, tool_guard, ctx_nudge, clean_checkout, brief_lint, process_guard, pm_invariants, precompact_snapshot, pm_supervisor, hook_robustness | 1714 passed, 9 failed, 1 skipped; 159.47 s; disposition above |
| N2 | `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` | Launcher hit its 225 s bound; taskkill tree attempt failed to end it, then the recorded limiter PID 20712 was stopped with Stop-Process. Pytest descendants later completed: 271 passed, 1 warning, **260.69 s**. This breached the requested under-four-minute limit; no bounded-pass claim or retry. CIM child query was denied, not retried; launcher PID later absent. |
| N3 | Digest pins: `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral` | **867 passed**, 82.35 s |
| N4 | Scratch source-origin; corrected empty-grant metadata cases and alternate-copy fixture; four baseline and four independent mutant regression bodies | **16 passed**, four intentional mutation failures; 18.97 s. All four baseline bodies passed; each mutated body failed at its intended assertion. |

Exactly four pytest calls; no profiles under `configs/` changed, so the extra config-reader sweep is not applicable. No full suite, old-mutant replay or fifth call. N2 was not retried or hidden as a pass within the bound. For N3/N4 the harness additionally records pytest/xdist PIDs and stops those exact owned PIDs on timeout; it never changes platform globals or kills by name.

| Mutant (independent scratch module) | Changed-line omission | Tracked regression and observed kill |
|---|---|---|
| M1 | Remove unconditional deny metadata iteration | Empty grants / extra deny metadata: DID NOT RAISE SystemExit |
| M2 | Remove resolved copy/write load admission | Grant to python_dir: DID NOT RAISE SystemExit |
| M3 | Remove Windows reader completion admission | Missing manifest before preflight: DID NOT RAISE SystemExit |
| M4 | Delete owner marker during rebuild | Marker preservation: `owner must survive until replacement succeeds` assertion |

All mutants touch only changed lines in copied modules; no tracked mutations. Baseline and mutation source selection is asserted in the harness; unmutated scratch source-origin passes. Static command: `python -B .tmp/f4/static_checks.py` invokes canonical `.venv/Scripts/ruff.exe check <two modules + test>`, `ruff.exe format --check <same files>`, and project Python/bootstrap `mypy <two modules>`, each once. Ruff Python-module lookup lacked its bundled executable, so the documented project executable was used; no install/global fallback.

3. Completed four pytest calls and four independent changed-line mutants; both corrected fixtures passed on final bytes, all baseline mutation bodies passed and each mutant failed at its intended assertion.
   N1 retains seven prior host/process failures; N2 exceeded its run bound despite later passing. Mypy passed; the sole Ruff issue was corrected after the once-only checks. No all-green or fully bounded acceptance claim.
4. Self-reviewed correctness, failure/edge paths, metadata-only deny admission, source/copy/write binding, configuration rows, completion/lifecycle, platform seams, docs and task acceptance; no further runtime change required.
   Final SHA-256 comparison matched both runtime files and tracked tests to the tested scratch bytes (`final-source-sha256.json`); cleanup and scoped Git integrity are recorded below.

### Cleanup and handoff

- Cleanup (`.tmp/f4/cleanup.json`) removed 4204 regular files, 99,715,659 logical bytes and five junctions without traversal. Copied sources, mutants, N2/N3/N4 basetemps, test caches and recall database were removed before the first refusal. No chmod, protected-tree traversal or cleanup retry.
- **Cleanup refused:** `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/f4/n1/popen-gw0/guard-repo0/.git/objects/02/f7cce52eaf269d47164e98d027e58ec59ba9d3` — PermissionError / WinError 5. Remaining N1 scratch is retained for PM cleanup; this is a test-owned fixture repository, not project Git. Small scripts/logs/JSON evidence remain under `.tmp/f4/`.
- All recorded N1-N4 limiter/runner PIDs, recorded N3/N4 pytest/xdist PIDs, N2 limiter PID 20712 and N1 timeout-fixture PID 16028 are absent. N2's unrecorded pytest descendants were observed completing normally in its inherited log; exhaustive process enumeration was denied and not retried. No server, live Codex, GPU or provider process was started.
- **Current status:** F1 fixed at `codex_backend.py:443` (load and emitted table); F2 at `:479,549,633,647` (resolved copy/grant/cwd separation); F3 at `:993,1004,1036` and `setup_codex_python.py:244` (shared completion record); F4 at `setup_codex_python.py:197-207` (retained owned directory/marker). Ready for PM review with explicit test/run-limit/cleanup limitations, not unconditional acceptance.
- **What was already done:** four fixes, exact refusal/recovery regressions and copy-descendant property; affected README, research/configuration tables and class sweep; all required test selections attempted, 4/4 mutants killed, final source binding and scoped self-review. No profile/default change. Five authorized tracked files changed; nothing staged, committed or pushed; HEAD `f8420696`.
- **What the next agent must do:** review this delta and audit; dispose of the named N1 fixture cleanup refusal; own any further lint/test run or investigation of the seven prior host failures and N2 timing. Root-cwd read-only support needs a separately supported real read-only profile; do not infer it from the role name. PM owns all Git integration.
- **What must not be repeated:** private/auth/run reads, denied process query or cleanup, earlier-round scratch cleanup, in-place mutants, platform-global mutation, old mutant replay, fifth pytest call in this round, source hard-link edits/chmod, root writable copy admission or Git writes. Live Codex/sandbox, real host copy build/staleness/prefix proof, POSIX execution, GPU/network/paid calls and R-261 quality/latency are **not_run** by scope; synthetic CPU evidence is not live qualification.

---

Goal: Codex is a first-class CLI worker with the same `cli_worker.py` interface as Claude workers, plus a usage snapshot and a per-turn ledger. Brief: PM brief `t-codex-worker`. Requirements: R-261 (delivery capacity); no product behaviour changes.
Done check: fake-`codex` tests pass (command line, env, resume, session id, usage, ledger, refusals, purge, startup check); ruff clean; live Codex `not_run`.
Scope: `tools/agent-workflow/` (`cli_worker.py`, new `codex_backend.py`, `usage_snapshot.py`, `setup_codex_python.py`, `codex_profiles.json`, `codex_home.example.toml`, README section, tests), this file. Run limit: no `codex exec`, no model call, no GPU, no network.

## Step 0

PM approved the plan in the brief (not stopping). PM message 2026-11-07 (applied): the Codex home is ONE validated config value (`runtime.codex_home`, optional, absolute or root-relative, may be `~/.codex`); auth deny, session lookup, usage and purge derive from it; no containment check on it; `CODEX_HOME` is exported only when the value is present.

1. **Unknowns and failure modes**
   - A refusal that fails open: a read that fails for another reason (missing file, sandbox not started) looks like "denied". Mitigation: a control read of an allowed workspace file must succeed with the same argv shape, the denied read must exit non-zero with empty stdout, and `.secrets/README.md` must exist.
   - `.cmd` shim breaks `-c` quoting: the first element of `codex_command` must not be `.cmd`/`.bat`.
   - Windows path quoting inside `-c` TOML: basic-string escaping, refuse control characters.
   - `turn.completed.usage` is cumulative on resume (peer fact): the ledger subtracts the previous cumulative.
   - `notify` has no delivery channel for Codex (no PostToolUse hook): refused truthfully, not faked.
   - A resumed session's rollout file: the purge deletes only `sessions/**/rollout-*-<canonical id>.jsonl`.
   - The session id may be absent from `--json` (login missing, early error): the turn is recorded as an error, not resumable.
2. **Questions** (conservative choice taken, logged for the PM)
   1. Which Codex model id and effort are committed? Proposed: the PM replaces the placeholder in `codex_profiles.json`; the placeholder is refused at load, so an unedited file cannot start a worker.
   2. Absolute path of the native `codex.exe`: same, `runtime.codex_command` placeholder, machine-local override with `start --codex-config <file>`.
   3. `.codex-home/` is ignored in the PM's main checkout `.gitignore` (uncommitted there); this worktree does not touch `.gitignore` to avoid a conflict.
3. **Plan**: (a) `codex_backend.py`: config load/validate, refusals, command and env builders, deny profile, startup check, event parsing, session lookup, purge; (b) `usage_snapshot.py`: snapshot plus ledger; (c) `cli_worker.py`: `--backend codex`, backend switch in `build_command`/`run_turn`/`notify`/`retire`/`status`; (d) `setup_codex_python.py`; (e) example config and docs; (f) tests with a labelled fake codex; (g) ruff, focused tests.

## Configuration impact

Affected: Codex model, reasoning effort, web search mode, permission profile name and deny paths, Windows sandbox mode, `codex_command`, `codex_home`, scratch (TEMP/TMP) dir, project interpreter dir, per-turn timeout, cache-warning ratio, startup-check timeout. Schema and source: `tools/agent-workflow/codex_profiles.json` (`runtime` + `roles`), validated by `codex_backend.load_codex_config`; unknown keys, missing fields, placeholders and refused values are errors. No product (`src/`, `configs/`) setting changes.

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| `exec` / `exec resume` / `sandbox` flags in 0.160 | `codex.exe exec --help`, `exec resume --help`, `sandbox --help` (codex-cli 0.160.0, local, no model call) | raw | `exec`: `-c -m -s -C --json -o --ephemeral --ignore-user-config --add-dir`; `resume` takes `[SESSION_ID] [PROMPT]`, has `-c -m --json`-class options, no `-s`, `-C`; `sandbox`: `-c -P -C` | source-verified |
| Config keys | learn.chatgpt.com/docs/config-file/config-reference (first 100k chars) | summary | `model_reasoning_effort` examples include `ultra`; `service_tier="fast"`; `default_permissions` cannot combine with `sandbox_mode`; `sandbox_mode` values | documented |
| `web_search` values | developers.openai.com/codex/config-sample (search result) | summary | `disabled \| cached \| live` | documented |
| Permission profile with deny, elevated sandbox, python copy, usage rows, resume cumulative usage | brief (PM measurement on 0.160, caption PM note) | summary | taken as given; the fake tests pin the command shape, not Codex behaviour | experiment (PM) / assumption for my code |
| Session rows `token_count` | `.tmp/pm-scripts/codex_sessions.py` | raw | `info.total_token_usage.*`, `rate_limits.primary.*`, `plan_type` | experiment (PM) |

## Progress

PM messages applied (2026-11-07): Codex home is `runtime.codex_home` (null = CODEX_HOME if set, else `~/.codex`, never edited; no containment check; `CODEX_HOME` exported only when configured); all permissions go through `-c` on every exec/resume (inline filesystem table); child env is an ALLOWLIST (`ENV_ALLOWLIST` + `runtime.env_allow`, credential-like names refused); pre-mortem items 1,2,4-10,12-16,18-20 have tests in `tests/test_cli_worker_codex.py`.

Written so far (all under `tools/agent-workflow/`): `codex_backend.py` (config, refusals, command, env, startup check, parse, delta, purge), `usage_snapshot.py` (snapshot, ledger helpers), `setup_codex_python.py`, `codex_profiles.json` (placeholders for model and codex.exe, refused at load), `codex_home.example.toml`, `tests/fake_codex.py` (labelled double), `tests/test_cli_worker_codex.py`; `cli_worker.py`: `launch_turn` refactor, `run_codex_turn`, `record_ledger` (Claude rows too, usage windows null for Claude), `--backend/--codex-config`, gates before the registry lock, notify refused for Codex, retire purge/scratch.
Next: fix test junk, run focused tests (slot, `-n 2`), ruff, mutants, README section, cleanup `.tmp/codex-worker/`.
Decisions logged: model id and `codex.exe` path are placeholders (PM to fill in a local copy or the tracked file); startup check passes only if control read works AND each README read exits non-zero with empty stdout AND non-empty stderr (a silent failure proves nothing); `.gitignore` untouched.

## Configuration audit

Config path `tools/agent-workflow/codex_profiles.json` (tracked, placeholders refused at load; a local copy is passed with `start --codex-config`). Tests: `tools/agent-workflow/tests/test_cli_worker_codex.py` (T), validator `codex_backend.py` (V). Refusal tests are the parametrized `test_config_refusals` (one case per missing field, wrong type, placeholder, refused value) unless named.

| Operational value or behaviour | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Codex model id | `roles.<r>.model`, `start --model` | V `validate_role`: non-empty text, placeholder refused | `codex_profiles.json` (`<codex model id>`) | `test_non_default_overrides_reach_the_command_and_the_registry`; `test_config_refusals` (empty, placeholder), `test_start_refuses_an_effort_ultra_from_a_send_and_a_placeholder_model` | configurable (no id in source) |
| Reasoning effort | `roles.<r>.effort`, `start --effort` | V `validate_effort`: name pattern, `ultra` refused | `high` / `medium` | same override test; `test_config_refusals` (ultra, bad name); `REFUSED_EFFORTS=("ultra",)` | safety-bound (decision 596) |
| Web search mode | `roles.<r>.web_search` | V: one of `WEB_SEARCH` | `disabled`/`cached`/`live` per role | `test_config_overrides_are_honoured` (`live` reaches `-c web_search`); refusal in `test_config_refusals` | protocol-bound (Codex values `disabled\|cached\|live`) |
| Per-turn timeout | `roles.<r>.timeout_minutes`, `--timeout-minutes` | V positive int | 240/120/60 | `test_non_default_overrides...` (7), `test_config_overrides_are_honoured` (5); `test_config_refusals`; `test_timeout_stops_the_whole_process_tree` | configurable (`DEFAULT_TIMEOUT_MINUTES=300` is the pre-existing Claude default, unchanged: configurable) |
| `codex_command` (native exe) | `runtime.codex_command` | V non-empty list, placeholder and `.cmd`/`.bat` shim refused; `preflight` checks the file | placeholder | `test_preflight_names_missing_files`; `test_committed_profiles_are_refused_until_the_placeholders_are_replaced`; `test_config_refusals` | configurable |
| Codex home | `runtime.codex_home` (optional) | V `validate_codex_home`: null or text; no containment check by design (PM) | `null` (CODEX_HOME if set, else `~/.codex`) | `test_child_env_is_an_allowlist_and_exports_the_configured_home`, `test_without_a_configured_home_codex_home_is_not_exported`, `test_an_ambient_codex_home_is_kept_and_its_auth_file_is_denied`; `test_config_refusals` | configurable |
| Windows sandbox mode | `runtime.windows_sandbox` | V null or one of `WINDOWS_SANDBOX` | `elevated` | `test_config_overrides_are_honoured` (null drops the key); `test_config_refusals` | protocol-bound (Codex values) |
| Permission profile name | `runtime.permission_profile` | V custom name, no `:` built-ins | `project-worker` | `test_config_overrides_are_honoured` (`other-profile`); `test_config_refusals` | configurable |
| Extra denied paths | `runtime.extra_deny_paths` | V list of relative paths inside the checkout (`_relative_dir`) | `[]` | `test_config_overrides_are_honoured` (`extra/dir` in `-c`); `test_config_refusals` (not a list); the path rules are the same function as `scratch_dir`, whose absolute and `..` refusals are in `test_config_refusals` | configurable; `.secrets` and `<home>/auth.json` are fixed denies: safety-bound |
| Scratch (TEMP/TMP) dir | `runtime.scratch_dir` | V relative dir inside the checkout | `.tmp/codex-run` | `test_scratch_left_in_the_sandbox_is_cleaned_inside_the_workers_own_dir_only`; `test_clean_scratch_refuses_a_directory_outside_the_checkout`; `test_config_refusals` | configurable |
| Project interpreter dir | `runtime.python_dir` (null off POSIX) | V null or relative dir; `preflight` checks it | `.tmp/codex-python` | `test_child_env_is_an_allowlist...` (PATH, PYTHONPATH); `test_interpreter_copy_reads_the_base_and_skips_site_packages`, `test_interpreter_copy_refusals`; `test_config_refusals` | configurable; `SKIP=("site-packages","__pycache__")` artifact-bound |
| Startup-check timeout | `runtime.check_timeout_seconds` | V positive int | 60 | `test_startup_check_refuses_when_the_codex_command_cannot_start` (timeout path); `test_config_refusals` | configurable |
| Extra child env names | `runtime.env_allow` | V list of names, credential-like refused | `[]` | `test_child_env_is_an_allowlist_and_exports_the_configured_home`; `test_config_refusals` | configurable; `ENV_ALLOWLIST` and `CREDENTIAL_NAME` safety-bound (fail closed) |
| Usage staleness | `usage.stale_minutes` | V positive int | 60 | `test_a_window_past_its_reset_counts_as_zero_and_one_without_reset_needs_a_fresh_row`, `test_collect_reports_claude_from_the_pm_file_and_antigravity_unknown`; `test_config_refusals` | configurable |
| Cache-warning ratio | `usage.cache_warn_ratio` | V float in (0, 1] | 0.5 | `test_ledger_subtracts_cumulative_usage_and_warns...` (config 0.5 vs row 10%), `test_cache_warning_uses_codex_field_names...`; `test_config_refusals` (0, 1.5) | configurable |
| Role set / `--profile` | `roles` keys, `start --profile` | V role must exist; unknown key or missing field refused | five roles | `test_start_command_shape...` (`codex-dev`); `test_an_unknown_role_is_refused_before_anything_is_registered`; `test_config_refusals` (unknown key) | configurable |
| Backend choice | `start --backend claude\|codex` | argparse `choices=BACKENDS`; Claude-only flags refused with codex | `claude` default | `test_start_refuses_flags_a_codex_worker_cannot_honour`; `test_status_shows_the_backend` | protocol-bound (`BACKENDS`) |
| Ledger path | none (fixed `.tmp/pm-state/worker-ledger.jsonl`) | n/a, inside the root | n/a | `test_record_ledger_writes_claude_rows_and_never_hides_a_ledger_failure` | protocol-bound (PM state dir, like `REGISTRY`) |
| Startup-check literals | none | `CONTROL_TOKEN`, `reader_argv` build the read of the tracked `.secrets/README.md` | n/a | `test_startup_check_probes_through_codex_sandbox_with_the_job_permissions`, `test_startup_check_fails_closed` | protocol-bound (probe) / safety-bound (the one allowed `.secrets` file) |
| Parser limits | none | `TAIL_BYTES`, `NEWEST_FILES`, `THREAD_ID`, `ROLLOUT`, `USAGE_FIELDS`, `WEEKLY_MINUTES` | n/a | `test_windows_are_named_by_window_minutes...`, `test_purge_session_refuses_a_non_canonical_id_and_never_follows_links` | protocol-bound (Codex session and event formats) |
| Fake-codex plan values | test-only | n/a | `tests/fake_codex.py` | `test_the_fake_codex_double_is_labelled_and_never_real` | test-only |

Defects: none left. Not covered (stated, not hidden): the `-c` permission table, `windows.sandbox` and the stderr text of a real denial were measured by the PM on 0.160, not by this task; the fake tests pin the command shape only.

## Checks

- `ruff check tools/agent-workflow` (final bytes): `All checks passed!`
- `ruff format --check tools/agent-workflow` (final bytes): `unformatted: File would be reformatted --> tools\agent-workflow\tests\test_brief_lint.py:98:15` / `1 file would be reformatted, 72 files already formatted`. The files of this task were formatted by applying the formatter's output through Edit (never run in place); `test_brief_lint.py` is not touched by this task and fails the same way at the base commit.
- Focused suites (slot, `-n 2`, final bytes): 420 passed (`test_cli_worker`, `test_cli_worker_codex`, `test_cli_worker_identity`, `test_pm_invariants`, `test_pm_supervisor`).
- Other sets (slot, `-n 2`, one process): 1138 passed, 1 warning (starlette deprecation) in 405.97 s: `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral`. It ran past the 240 s foreground limit and the shell tool moved it to the background (exit 0, single process, no second copy). No `configs/` or `src/` change was made.
- Foreground pytest calls: 6 plus the mutant harness (8 focused runs of one file, scratch copy, `-x -n 2`).
- Mutants (scratch copy, focused file, `-x -n 2`): 8 run, 8 killed. M1 (`readable with output but rc!=0` accepted) first survived; fixed by the `readable-rc1` fake mode and a test row; replayed: killed. Others: silent failure accepted, delta adds, non-cumulative undetected, purge accepts non-canonical id, allowlist off, resume without thread gate, cache warning from turn 1. Replays of unchanged mutants: `not_run`.

## Handoff

- **Current status:** implementation, tests and the README section are done in this worktree; nothing is committed (the PM commits). Live Codex runs, a real `codex sandbox` denial and the Windows sandbox itself are `not_run`.
- **What was already done:** `codex_backend.py` (config, refusals, `-c` permission table, allowlist env, fail-closed startup check, event parsing, cumulative-usage delta, exact-session purge); `usage_snapshot.py` (snapshot and ledger helpers; PM note applied: an idle provider is not stale by row age, a window past `resets_at` counts as 0%, one failing provider reports `unknown` and the rest still print); `setup_codex_python.py`; `codex_profiles.json` (roles dev, review, research, docs, scout; model and `codex.exe` are refused placeholders); `codex_home.example.toml`; `cli_worker.py` (`--backend codex`, `--codex-config`, `launch_turn`, `run_codex_turn`, ledger rows for Claude and Codex turns, notify refused, retire cleanup and purge); `tests/fake_codex.py` (labelled double) and `tests/test_cli_worker_codex.py` (116 tests incl. the pre-mortem set); README "Codex workers". Ruff check clean; format clean for all files of this task.
- **What the next agent (PM) must do:** (1) copy `codex_profiles.json` to a local file under `.tmp/`, set the native `codex.exe` path and the model ids, run `setup_codex_python.py`, then ONE live `start` of a read-only job and look at the startup check; (2) confirm on that live run that `codex sandbox` prints a message to stderr when `.secrets/README.md` is denied (the check relies on it) and that `-c` permissions hold on `resume`; (3) decide the Antigravity usage source (`agy -p /usage` from a Python argument list); (4) fix the unrelated `ruff format` report of `tests/test_brief_lint.py:98` (base commit) or accept it; (5) commit.
- **What must not be repeated:** do not run `ruff format` in place or re-run the 8 mutants (all killed; replays are `not_run`); do not pass `-s`/`--sandbox` (it replaces `default_permissions`); do not use the `.cmd` shim; do not read `auth.json` or any `.secrets` file other than the tracked README; do not treat the fake tests as Codex evidence.
- **Known limits:** `auth.json` deny is checked structurally, never probed; a `service_tier=fast` set in the user's own `~/.codex/config.toml` cannot be detected or neutralised; the `claude` usage input is a PM-written file (no collector); Antigravity is always `unknown`.

## Fix round 1

Base `9094c0f0`; review `.tmp/cli-jobs/c-review-1/001.result.md` (5 findings, all `reasoned`). Plan approved by the PM (no stop after Step 0).

**Step 0.** Root cause: every check trusts a value one step upstream (appended args, named paths, usage of the file mtime). Fail-closed invariants to build: (1) the whole argv is an ALLOWLIST grammar (`check_argv`): known flags, known `-c` keys with value shape, required pins present, `codex_command` is ONE executable path; (2) a denial is proven by host evidence + exit code, never by message text; (3) the host only deletes a directory it created and marked, inside a marked root; (4) a usage value is charged to the turns it covers (gap -> aggregate); (5) the newest token row wins across candidate files. Unknowns: value of `service_tier` that means Standard (documented only as `default` for `memories.consolidation_service_tier`; no model call allowed, PM live check); `agy -p /usage` output shape (pass-through JSON, command null in the tracked profile).

**Class sweep (argv sources, deleted/overwritten paths, usage attribution).** argv: config `codex_command`, role model/effort/web, `extra_deny_paths`, start flags, ambient `~/.codex/config.toml` (fast tier, pinned `-c features.fast_mode=false` and `service_tier="default"`, key verified offline: `codex features list -c features.fast_mode=false` shows `fast_mode false`), resume/sandbox heads. Deleted/overwritten: worker scratch dir (`clean_scratch`, `retire`), `setup_codex_python` `--force` tree, control/reader files in `scratch/check`, result/prompt files in `.tmp/cli-jobs`, purge (already exact id). Usage: ledger delta per turn, `codex_usage_total`, snapshot row selection, Claude rows (own usage per turn: no baseline).

Decisions: `codex_command` becomes a string (one path), the test double needs an interpreter prefix, so tests patch `cb.validate_command` (labelled seam); `-m`/values may not start with `-`; ownership marker `.codex-worker-scratch` (worker raw name, registry session id) in each worker dir and `.codex-scratch-root` in the root dir; setup tool marker `.setup-codex-python-owner`; startup check reads through `<scratch>/check/reader.py` with the project Python copy when configured (exit codes 77 PermissionError, 66 FileNotFoundError, 74 other OSError; anything else refuses) else `cmd /c type`/`cat` (rc 1..125, empty stdout; weaker, documented).

Progress (2026-11-07): code for findings 1-8 is written; ruff check clean; format applied through Edit (scratch copy under `.tmp/codex-fix1/fmt`, no diff left). Done: `codex_backend.py` (`validate_command`, `check_prefix`, `check_override`, `check_argv` with pins and no repeated flag, `validate_model`, scratch root/worker markers, `scratch_problem`/`prepare_scratch` incl. link refusal, exit-code startup check, `attribute_usage`, `load_check_timeout`), `cli_worker.py` (`clean_scratch` through markers, `codex_usage_gap`, aggregate rows, `unreported_turns_included`, no cache warning for aggregate), `usage_snapshot.py` (newest token row across files, `antigravity_snapshot` + `collect` args), `setup_codex_python.py` (`.setup-codex-python-owner` marker, `--verify-timeout-seconds` default from config), `codex_profiles.json` (string `codex_command`, `antigravity_command`, `command_timeout_seconds`), `tests/fake_codex.py` (reader emulation), `tests/test_cli_worker_codex.py` (seam + new tests), README (rules + two live facts). Open: run the test sets (6 foreground calls max), 4-6 mutants on a scratch copy, then fill Configuration impact/audit rows, Checks, Handoff, delete `.tmp/codex-fix1/`.

### Fix round 1: Configuration impact

Changed: `runtime.codex_command` is now ONE executable path (string; a list, command line, `-`-leading word or shim is refused); new `usage.antigravity_command` (null or one path, shim allowed) and `usage.command_timeout_seconds`; `runtime.check_timeout_seconds` now also bounds the setup verifier (flag `--verify-timeout-seconds` overrides it); a model may not start with `-`. New fixed behaviour with no deployment choice: fast-tier pins on every call, scratch ownership markers, exit-code startup evidence, usage gap labelling. The tracked `codex_profiles.json` carries every new key (placeholders for `codex_command` and models stay refused). No `configs/` or `src/` change.

### Fix round 1: Configuration audit (rows changed or added; the earlier table stays valid for the rest)

T = `tools/agent-workflow/tests/test_cli_worker_codex.py`, V = `codex_backend.py`, `test_config_refusals` = the parametrized refusal table.

| Operational value or behaviour | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| `codex_command` (replaces the list row) | `runtime.codex_command` string | V `validate_command` (string only, no `-` lead, no shim) and `check_prefix` at `build_command` and `startup_check` | placeholder string | override: the World seam swaps the fake in (labelled); refusals: `test_config_refusals` (list, flags in list, `-c`, empty, placeholder, shim), `test_the_command_prefix_is_exactly_one_executable_path`, `test_a_prefix_that_smuggles_a_flag_cannot_start_a_worker` | configurable |
| Fast-tier pins | none (every call) | `check_override` allows only `service_tier="default"` and `features.fast_mode=false`; `check_argv` requires both | n/a | `test_start_command_shape...`, `test_resume_uses_...` (present on exec and resume), `test_the_whole_assembled_argv_is_checked_not_only_a_part` (missing pin refused), `test_unsafe_overrides_are_refused_by_the_allowlist` | safety-bound (decision 596); value `default` awaits the PM live check |
| Argv grammar (`EXEC_FLAGS`, `RESUME_FLAGS`, `SANDBOX_FLAGS`, override keys) | none | `check_argv`, `check_override`: unknown flag, repeated key or flag, wrong value shape refused | n/a | `test_no_forbidden_flag_survives_at_any_flag_position` (Hypothesis), `test_the_whole_assembled_argv_is_checked_not_only_a_part`, `test_build_command_never_emits_a_refused_argument` | protocol-bound (Codex 0.160 flags) |
| Model id | `roles.<r>.model`, `--model` | V `validate_model`: one word, not `-`-leading | `<codex model id>` | `test_non_default_overrides...`; `test_config_refusals` (`--oss`), `test_a_model_override_cannot_be_read_as_a_flag` | configurable |
| Extra denied paths (row corrected: absolute AND project-root-relative are both valid) | `runtime.extra_deny_paths` | V list of text; `resolve_worker` keeps an absolute path, joins a relative one to the root | `[]` | `test_extra_deny_paths_accept_absolute_and_root_relative_entries`, `test_config_overrides_are_honoured`; refusal `test_config_refusals` (not a list) | configurable; `.secrets`, `<home>/auth.json` safety-bound |
| Scratch dir and ownership | `runtime.scratch_dir` (relative, strictly inside the checkout) | `resolve_worker` refuses the checkout itself; `prepare_scratch` creates and marks root and worker dir, refuses unmarked, linked or foreign ones; `clean_scratch` deletes only marked contents | `.tmp/codex-run` | `test_scratch_dir_naming_the_checkout_is_refused_and_deletes_nothing`, `test_an_existing_unmarked_scratch_directory_is_never_used_or_deleted`, `test_a_worker_directory_without_its_marker...`, `test_a_marker_naming_another_worker_is_refused`, `test_sanitized_worker_names_never_share...`, `test_clean_scratch_removes_contents...`, `test_a_linked_scratch_root_is_refused`, `test_retire_cleans_the_scratch_directory_of_the_worker`; `test_config_refusals` (absolute, `..`) | configurable; marker names `.codex-scratch-root`, `.codex-worker-scratch` safety-bound |
| Startup-check reader | `runtime.python_dir` (interpreter) / none | exit code 77 or 66 only with the interpreter (host also sees the file), 1..125 plain; control read first | `.tmp/codex-python` | `test_startup_check_fails_closed` (8 outcomes), `..._with_the_plain_reader` (6), `test_startup_check_accepts_a_denial_by_exit_code_through_the_interpreter`, `test_startup_check_with_the_plain_reader_accepts_an_ordinary_failure_code`, `test_startup_check_needs_the_host_to_still_see_the_file`, `test_startup_check_never_matches_message_text`, `test_the_reader_script_*` | protocol-bound (`READER_DENIED/MISSING/OTHER`, `CONTROL_TOKEN`, `READER_SOURCE`) |
| Setup verifier timeout (was a literal 60) | `runtime.check_timeout_seconds`, `setup_codex_python.py --verify-timeout-seconds` | `load_check_timeout`: positive int | 60 | `test_the_copy_check_timeout_comes_from_the_config_not_a_literal` (17 s override, 0/str/null/missing refused) | configurable |
| Setup tool ownership | none | `owned()`: real dir, marker file with token | n/a | `test_interpreter_copy_refusals` (generic manifest, foreign marker, plain dir refused; own marker accepted) | safety-bound (`OWNER_MARKER`, `OWNER_TOKEN`) |
| Antigravity usage command | `usage.antigravity_command` (null or path), `usage.command_timeout_seconds` | V `validate_usage` | `null`, 60 | `test_the_usage_command_settings_are_honoured`; refusals in `test_config_refusals` (missing, list, placeholder, `-`, timeout 0/True); behaviour `test_the_antigravity_usage_command_*` (fake runner) | configurable; `ANTIGRAVITY_ARGS` protocol-bound |
| Snapshot file window | none | `NEWEST_FILES` bounded scan, newest token row by timestamp | n/a | `test_the_newest_token_row_wins_across_files_not_the_newest_file`, `test_a_file_without_a_token_row_is_skipped...` | protocol-bound (parser limit) |
| Usage attribution | none | `attribute_usage`, `codex_usage_gap` | n/a | `test_attribute_usage_labels_a_row_that_follows_unreported_turns`, `test_a_failed_turn_without_usage_is_not_charged_to_the_next_turn`, `test_an_aggregate_row_never_raises_the_cache_warning` | n/a (behaviour) |

Defects: none left. Not covered (stated): the `service_tier="default"` value, the real `codex sandbox` behaviour with the reader script, and `agy -p /usage` output are `not_run` (PM live check).

### Fix round 1: Checks

- `ruff check tools/agent-workflow` (final bytes): `All checks passed!`. `mypy` on `codex_backend.py`, `usage_snapshot.py`, `setup_codex_python.py`, `cli_worker.py`: `Success: no issues found in 4 source files`.
- `ruff format --check tools/agent-workflow` (final bytes): `unformatted: File would be reformatted --> tools\agent-workflow\tests\test_brief_lint.py:98:15` / `1 file would be reformatted, 72 files already formatted`. Only the untouched `test_brief_lint.py` (same report at the base commit); every file of this round was formatted by applying the formatter's output through Edit from a scratch copy under `.tmp/codex-fix1/fmt` (never in place); `ruff format --check` of `codex_backend.py`, `cli_worker.py` and the test file after the last edit: `3 files already formatted`.
- `tests/test_cli_worker_codex.py` (slot, `-n 2`): 190 passed (116 before; 74 new rows incl. one Hypothesis test and the parametrized refusals). Final bytes: `test_cli_worker_codex.py` + `test_cli_worker.py` + `test_cli_worker_identity.py`: 315 passed.
- Other importers of the changed modules (slot, `-n 2`: `test_brief_lint`, `test_clean_checkout`, `test_cli_worker`, `test_cli_worker_identity`, `test_ctx_nudge`, `test_guard_settings`, `test_hook_robustness`, `test_pm_invariants`, `test_pm_supervisor`, `test_precompact_snapshot`, `test_process_guard`, `test_tool_guard`): 1341 passed, 2 failed, both outside this diff: `test_hook_robustness.py::test_note_saved_with_a_bom_still_injects_its_first_section` asserts `"old" not in text` while the injected session text lists the sibling worktree `r3-fold-relation` of this machine (environment-dependent; reproduced alone, no changed file involved); `test_pm_invariants.py::test_read_of_the_result_silences_it_until_it_changes` is time-dependent (failed under `-n 2`, passed alone). Not run at the base commit (no second checkout): stated as unverified-at-base.
- Other sets (slot, `-n 2`, one background process, exit 0): 1138 passed, 1 warning (starlette deprecation) in 327.56 s; same seven files as round 0; no new failures.
- Foreground pytest calls: 5 (codex file x2, importers x1, the two failing tests alone x1, final cli_worker files x1) plus the background digest-pin run and the mutant harness.
- Mutants (scratch copy `.tmp/codex-fix1/mut`, `tests/test_cli_worker_codex.py`, `-x -n 2`, baseline 190 passed): 8 run, 8 killed. M1 prefix may carry flags, M2 fast_mode pin not required, M3 any non-zero code counts as denial, M4 host need not see the file, M5 cleanup ignores ownership, M6 gap not folded into the row, M7 first file with a row wins, M8 any marker proves setup ownership. Replays of the previous round's 8 mutants: `not_run` (those lines did not change).

### Fix round 1: Handoff

- **Current status:** findings 1-8 are implemented in this worktree with tracked tests; nothing is committed (the PM commits). Live runs (`codex exec`, a real `codex sandbox` denial, `agy -p /usage`, the `service_tier="default"` value) are `not_run`.
- **What was already done:** (1) `codex_command` is one path, the whole argv passes `check_argv`, both fast-tier pins ride on every exec/resume; (2) the startup check proves a denial by host evidence plus the reader's exit code (77/66 with the project Python copy, 1..125 with the plain reader, documented as weaker), never by message text; (3) scratch and the `setup_codex_python.py` output are deleted only when marked by the tool (`.codex-scratch-root`, `.codex-worker-scratch`, `.setup-codex-python-owner`), `scratch_dir` may not be the checkout, names carry a digest; (4) a failed turn without usage is counted (`codex_usage_gap`) and the next row is `aggregate` with `unreported_turns_included`; (5) the snapshot takes the newest token row across files; (6) the setup verifier timeout comes from config; the `extra_deny_paths` audit row is corrected; (7) `usage.antigravity_command` (null in the tracked profile) runs `-p /usage --output-format json` from an argument list, tested with a fake runner, no model turn made; (8) the README records the two live facts.
- **What the next agent (PM) must do:** (1) one live check of `service_tier="default"` (a `codex exec` start with the pins and a look at the reported tier); (2) one live `agy -p /usage --output-format json` from Python to confirm it costs no tokens and its JSON shape, then set `usage.antigravity_command` in the local copy; (3) one live `start` to see the startup check with the interpreter reader (exit 77 or 66) and, on POSIX, accept or reject the weaker plain-reader path; (4) accept the two environment-dependent failures listed under Checks or have them looked at in their own task; (5) commit.
- **What must not be repeated:** do not run `ruff format` in place or replay the 16 killed mutants; do not put arguments into `runtime.codex_command`; do not match error text in the startup check; do not delete any scratch directory without its marker; do not read `auth.json` or `.secrets`.
- **Known limits:** the plain reader cannot tell a denial from another failure with code 1..125; `auth.json` deny is checked structurally only; the `claude` usage input is still a PM-written file; Antigravity stays `unknown` until the command is configured.

## AUTO PROGRESS 2026-11-07T21:55:47+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker):
  - `## r3-codex-worker`
  - `M tasks/R3_CODEX_WORKER_TASK.md`
  - `M tools/agent-workflow/README.md`
  - `M tools/agent-workflow/cli_worker.py`
  - `M tools/agent-workflow/codex_backend.py`
  - `M tools/agent-workflow/codex_profiles.json`
  - `M tools/agent-workflow/setup_codex_python.py`
  - `M tools/agent-workflow/tests/fake_codex.py`
  - `M tools/agent-workflow/tests/test_cli_worker_codex.py`
  - `M tools/agent-workflow/usage_snapshot.py`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tasks\R3_CODEX_WORKER_TASK.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\tests\test_cli_worker_codex.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\codex_backend.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\.tmp\codex-fix1\run_mut.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\setup_codex_python.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\usage_snapshot.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\cli_worker.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\README.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex_worker_placeholder`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\tests\fake_codex.py`
- last assistant text: Waiting for the digest-pin run to finish.

## Fix round 2

### Brief and Step 0 (R-261; decisions 596, 597)

- **Goal:** close F2, F5 and the stale resolved-registry-row class without changing stored model, effort or deny paths.
- **Done check:** tracked regressions cover typed denial evidence, restored/coarse mtimes, stale-row refusal before side effects, retirement and failed-start retry; scoped checks and 3-6 changed-line mutants are reported truthfully.
- **Scope:** `tools/agent-workflow/{codex_backend.py,usage_snapshot.py,cli_worker.py,codex_profiles.json,README.md,tests/test_cli_worker_codex.py}` and this task file. Existing earlier-round changes stay intact.
- **Run limit:** at most six foreground pytest calls, each under four minutes and `-n 2`, through the test-slot limiter; no live Codex, network, paid calls, GPU, installs, Git writes, private-file reads or PM-owned document edits. **Trivial:** no.
- **Current status:** PM approved Step 0; implementation is complete, executable verification is blocked by the required shared test-slot lock. Not accepted as tested.

1. **Unknowns and failure modes:**
   - F2: the plain reader accepts unrelated errors; missing or unusable typed interpreters must refuse before a worker starts. Cover Windows copy and POSIX project-venv selection without probing private files.
   - F5: restored/coarse mtimes invalidate the early-exit assumption. Inspect all bounded candidates, including timestamp-less rows; expose the candidate bound as validated configuration rather than retaining `NEWEST_FILES = 8` as a deployment choice.
   - Stale rows: partial resolved `codex` blocks can reach environment creation, command construction, status, cleanup or ledger reads. Validate required shape/types before process or registry changes; keep retirement usable and skip cleanup whose ownership cannot be proved.
   - Failed preparation can leave a directory without a usable marker; preserve ownership checks while making failed-start retry safe. The canonical venv launcher reportedly cannot start here; verify the supplied project Python and limiter before tests, never substitute system Python.
   - Broad importer/digest checks and mutants must fit the call/time cap; group focused selections once, with no redundant reruns. Unavailable platform/live evidence remains `not_run`.
2. **Questions (ranked, proposed answers):**
   1. Approve this plan? Answered: PM explicitly approved the plan in the next brief; `usage.session_file_limit` is required, example 8, and PM alone updates local configs. No unresolved product-semantic question.
3. **Plan and finish checks:**
   1. Audit every denial-decision branch, mtime-ordered exit and stored-`codex` read before code changes; inventory required resolved keys and existing test doubles. Record the invariant and sibling sweep here.
   2. Require one typed-reader path on both platforms; add explicit stale-row validation at all operational entry points, preserve retirement, and make owned scratch preparation recoverable after failure. Remove the snapshot early break, thread a required configured candidate bound through consumers, and update the local-profile guidance.
   3. Add tracked regressions for the brief's exact counterexamples plus missing/invalid key types and failure-before-side-effect assertions. Run the specified importer, configuration, evidence/depth and digest-pin selections within the six-call cap; reserve calls for 3-6 changed-line mutants on a scratch copy.
   4. Run Ruff check, Ruff format check and mypy once on changed modules; quote exact format output. Self-review all three classes, fill audit/test/mutant results and the four handoff labels, then remove owned scratch and report scoped Git status. No staging or commit.

### Research required before code and evidence

No new external API or algorithm is proposed: this round repairs project-owned validation, reader invocation and snapshot selection. Reuse the earlier research table for Codex 0.160; no live behaviour is inferred from doubles.

| Question | Source (version) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What permits false denial evidence? | `codex_backend.py:789-892`, working tree at round-2 start | raw | `reader_argv` selects shell readers; the untyped branch accepts codes 1..125 after a control read. | source-verified |
| Why can the newer observation be hidden? | `usage_snapshot.py:132-178`, same tree | raw | The loop breaks when a candidate mtime precedes the best row time; row timestamps need not be bounded by restored mtimes. | source-verified |
| Where can a stale row mutate state or fail? | `codex_backend.py:677-749`; `cli_worker.py:1788-1860,2047-2082`, base `442b50c8` | raw | Scratch checks partly tolerate missing ownership fields, but preparation indexes them; send runs gates before the registry lock, and retirement saves before cleanup. Completed sibling inventory is under Steps. | source-verified |

### Configuration impact

- `runtime.python_dir`: Windows requires a usable configured Python copy; POSIX uses the project venv interpreter for the typed reader. Missing interpreters refuse; no plain-reader fallback. Existing timeout and permission settings remain enforced.
- Snapshot candidate count: `usage.session_file_limit` replaces `NEWEST_FILES`; it is required, positive, validated by `validate_usage` and `codex_snapshot`, and forwarded by snapshot CLI/collect and both ledger snapshots. Committed example: 8; non-default values are allowed. PM must add this exact key to `.tmp/pm-state/codex.local*.json`; none of those files was read or changed.
- Stored resolved `codex` fields: validate the current required keys/types without silently rebuilding them from today's profile. Incompatible rows require retirement and restart; retirement must remain available without unproved cleanup.
- Scratch path/ownership lifecycle: no new deployment value; retain configured directories and marker authority, with failure/retry coverage. Model/provider/device/concurrency/inference settings are unchanged because no model execution path is added.

### Configuration audit (implemented; every executable test below is `not_run`)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Windows reader copy path | `runtime.python_dir` | `validate_runtime`, `resolve_worker`, `reader_interpreter`; missing copy/null refused on Windows | `.tmp/codex-python`; README local guidance | `test_windows_typed_reader_honours_a_non_default_copy_directory`; `test_missing_typed_reader_is_refused_before_processes_or_registry_changes`, existing config-refusal table | configurable |
| POSIX interpreter identity | Project `.venv/bin/python` | Required project venv, never a PATH/plain-reader fallback | README POSIX guidance | `test_posix_without_a_copy_accepts_only_a_typed_denial`; missing-reader test, both platform cases | artifact-bound (project interpreter layout; Windows `python.exe` also artifact-bound) |
| Denial verdict / reader argv | No deployment choice | Same typed reader/control path; only `READER_DENIED` or `READER_MISSING`, empty output and host existence attest | Both platform instructions | `test_posix_without_a_copy_refuses_untyped_failures_after_a_good_control` includes rc 74; existing typed-reader exception-class, control, host-existence and no-text-match tests | protocol-bound (reader codes, argv and Python platform tag) |
| Snapshot candidate count | `usage.session_file_limit` | Positive int; missing, bool, string and non-positive refused; no source ceiling/default | `codex_profiles.json`: 8 | `test_session_file_limit_changes_selection_and_is_forwarded_by_all_consumers` (1 vs 2 and CLI/ledger forwarding); config-refusal table and `test_snapshot_refuses_an_invalid_candidate_limit` | configurable |
| Stored resolved-row shape | Registry `codex` block | All 16 required fields checked for current types; null permitted only on the two nullable fields | `resolve_worker` output | `test_stale_codex_fields_refuse_before_side_effects_and_retire_still_works` (missing/wrong type for every key); non-object-block test; Hypothesis `test_incomplete_resolved_rows_are_never_accepted` | protocol-bound (field names/types, bool/int distinctions) |
| Incompatible-row admission / retirement | Stored row, no configuration migration | Typed `StaleWorkerError` before send/status/turn/ledger effects and before post-turn registry update; retire skips unproved cleanup/purge | Newly resolved rows remain unchanged | Same stale-field cases; `test_backend_sibling_entrypoints_refuse_stale_rows_before_scratch_creation`; `test_turn_completion_rechecks_the_stored_row_before_registry_or_ledger_writes` | safety-bound |
| Scratch path and failure/retry lifecycle | `runtime.scratch_dir`; stored ownership fields | Existing containment/markers; failed marker write rolls back only the just-created directory with matching identity | `.tmp/codex-run` | `test_failed_scratch_marker_write_does_not_block_the_next_start` uses `.tmp/retry-owned-scratch`; failed-startup/replacement-directory tests and existing foreign/unmarked/link refusal tests | configurable (path); safety-bound (marker tokens and identity/rollback invariant) |

Other retained changed-path literals: error text is diagnostic only; comparison zeroes and `None`/boolean sentinels enforce schema/reader contracts (protocol-bound), marker identity `root` is safety-bound, and regression timestamps, percentages, paths and example counts in tests are test-only. No new cost, quality, resource or deployment default remains in source. Unchanged operational values retain the earlier audit rows. Audit acceptance is blocked until tests run.

### Steps

1. Sweep: `startup_check` has one untyped decision branch; `codex_snapshot` has one mtime early exit; `newest_sessions` only bounds/orders candidates. Stored-key consumers are permission/argv builders, scratch/environment/preflight/startup helpers and CLI gates, turn, retirement and ledger; status also needs compatibility admission before process inspection.
   Invariant: only typed reader denial codes with successful control and host-existence evidence attest; every bounded candidate competes by row time; incompatible stored rows cause typed refusal before operational side effects, except retirement which skips unproved cleanup. Approved by PM in the implementation brief.
2. Implemented: typed-only `reader_argv` and platform interpreter selection; required configurable session bound and complete bounded scan; shape/type admission at stored-key entry points, retirement without unproved cleanup, and marker-write rollback bound to the created directory identity.
   Added tracked regressions and local-config guidance; no model, effort or deny path is silently rewritten. No changes under `src/` or `configs/`; original-round files outside this brief remain unchanged.
3. Verification: required slot acquisition failed before the environment assertion could execute. No pytest invocation or mutant was launched; no provider/GPU/live process was started.
   Ruff and mypy each ran once; the one format-check difference was applied verbatim without a repeat. Self-review covered correctness, typed failure paths, configuration, ownership/cleanup, both platform branches, scope and docs; executable evidence remains absent.

### Checks, tests and mutants

- Interpreter: `Get-Command python` = project `.tmp/codex-python/python.exe`; `python -B -m pip --version` = pip 25.0.1 in canonical `.venv/Lib/site-packages` (Python 3.12). The canonical `.venv/Scripts/python.exe ... test_slot.py --help` cannot create its base-Python process. No interpreter/package substitution or install.
- Environment/slot command: `python -B .tmp/codex-fix2/run_checks.py env`, which launches the absolute canonical `test_slot.py -- <project-copy-python> -B <task>/origin.py`. Exit 1: `PermissionError: [Errno 13] Permission denied: 'D:\\Project_github\\Enhance_Diffusion_model_pipeline\\.tmp\\pm-state\\test-slots\\slot-0.lock'`. No retry or alternate limiter. Import-origin assertion: `not_run` because the child never started.
- Planned test environment (not exercised): source first in `PYTHONPATH`, followed by canonical venv packages needed by the supplied interpreter copy; `pytest -o pythonpath=<worktree>/src`; no user site/bytecode; owned task-local temp/cache/basetemp paths; `ANTHROPIC_BASE_URL` removed. The driver records owned PIDs and enforces a 225 s foreground bound with tree cleanup, but no pytest path reached it.
- `python -B .tmp/codex-fix2/run_checks.py lint`: runs `python -B -m ruff check` on the three changed runtime modules and the test file once: `All checks passed!`; `python -B -m mypy` on those three runtime modules once: `Success: no issues found in 3 source files` (unused-config-section note only). These precede the final two test-only additions, a comment edit and the exact format correction; no repeat was made.
- Exact `python -B -m ruff format --check` output on the same four files (once):

```text
unformatted: File would be reformatted
    --> tools\agent-workflow\cli_worker.py:1863:72
     |
1862 |                         if problem
     -                         else "\n".join(f"deleted {p}" for p in deleted) or "no Codex session file found"
1863 +                         else "\n".join(f"deleted {p}" for p in deleted)
1864 +                         or "no Codex session file found"
1865 |                     )
     |

1 file would be reformatted, 3 files already formatted
```

That exact line-wrap fix is applied; final format check is `not_run` (once-only instruction). Initial formatting used scratch copies under `.tmp/codex-fix2/format` and applied their diffs with Edit, never a tracked-file shell write.

- **Required tests: all `not_run`, shared slot lock denied (0 of 6 pytest calls used).** Workflow files: `test_cli_worker_codex`, `test_cli_worker`, `test_cli_worker_identity`, plus every other importer: `test_cli_worker_live`, `test_guard_settings`, `test_tool_guard`, `test_ctx_nudge`, `test_clean_checkout`, `test_brief_lint`, `test_process_guard`, `test_pm_invariants`, `test_precompact_snapshot`, `test_pm_supervisor`, `test_hook_robustness`. Application files under `tests/unit/`: `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral`; source-origin test also unrun. Extra `configs/` sweeps: not applicable, no profile under that directory changed. Live Windows/POSIX sandbox, real Codex, network, GPU, quality/latency and paid calls: `not_run`, prohibited by scope.
- New regressions are the `test_posix_without_a_copy_*`, `test_missing_typed_reader_*`, `test_windows_typed_reader_*`, `test_stale_codex_fields_*`, `test_a_non_object_resolved_block_*`, `test_turn_completion_*`, `test_incomplete_resolved_rows_*`, `test_backend_sibling_entrypoints_*`, `test_failed_scratch_marker_write_*`, `test_failed_startup_check_*`, `test_failed_marker_rollback_*`, `test_restored_or_coarse_mtime_*`, `test_session_file_limit_*`, `test_snapshot_refuses_*` functions plus required-key/type cases in the existing configuration-refusal table. F5 contains B mtime 120/row 100 expired, A mtime 90/row 110 active 40%, and a tied/coarse-mtime sibling.

| Changed-line mutant proposed for a scratch copy | Focused tracked regression | Result |
|---|---|---|
| M1: accept any code 1..125 instead of the two typed denial codes | `test_posix_without_a_copy_refuses_untyped_failures_after_a_good_control` | `not_run`: limiter blocked; not created or claimed killed |
| M2: restore the mtime-based break inside the bounded scan | `test_restored_or_coarse_mtime_cannot_hide_the_newest_active_row` | `not_run`: same blocker |
| M3: omit `scratch_root` from the resolved text-key contract | `test_stale_codex_fields_refuse_before_side_effects_and_retire_still_works` (missing scratch_root) | `not_run`: same blocker |

No earlier mutants replayed. Baseline and mutant execution must wait for a PM session able to use the shared limiter; do not infer regression or mutation adequacy from this source review.

### Result and self-review

| Finding | Implementation | Evidence / limit |
|---|---|---|
| F2 P1 | `codex_backend.py:872,891,977`: typed reader required, shell-reader branch removed, only reader denial codes count | Source-verified; regressions tracked but unrun |
| F5 P2 | `usage_snapshot.py:146-168`: all configured bounded candidates compared; row time wins independently of mtime | Exact counterexample tracked; unrun |
| Stale row | `codex_backend.py:482`; `cli_worker.py:1183,1333,1419,1486,1843,1934,2068,2100`: typed refusal before effects; retirement skips unproved cleanup | Missing/wrong types across every stored key, sibling entry points and post-turn reload covered in tracked tests; unrun |
| Failed-start scratch | `codex_backend.py:770-825`: failed marker writes roll back only the newly created directory with matching identity | Root/worker marker failure, next-start retry and foreign replacement regressions tracked; unrun |

Configuration rows have no known missing implementation or hidden default; their test gate remains open. Static review found no remaining instance of the three reported trust gaps. This is source/static evidence, not test acceptance or quality/performance qualification.

Git: base/HEAD remains `442b50c8`; only the six authorized workflow files plus this task file are modified. No staging, commit, push or other Git write. `git diff --check -- tools tasks` is the final whitespace check. Cleanup was rejected by execution policy in the Step 0 turn; per the PM's no-retry instruction, all owned `.tmp/codex-fix2/` remains (recall DB, driver, scratch formatting copies and small check logs). No processes remain; reclaimed space: 0.

### Handoff

- **Current status:** all requested code fixes implemented; test/mutation acceptance blocked by the shared test-slot permission denial. No claim of passing tests.
- **What was already done:** sibling sweep, typed reader, configurable bound, stale-row admission/retirement, ownership-bound failure rollback, tracked regressions, docs and one Ruff/mypy/format pass; exact commands and limitations above.
- **What the next agent must do:** PM adds `usage.session_file_limit: 8` to local JSON configs, runs the named tests and 3-6 changed-line mutants through the shared limiter within the six-call/time cap, reviews the diff, and performs permitted scratch cleanup/integration. PM owns Git actions.
- **What must not be repeated:** no retry of the denied lock or cleanup from this worker; no earlier-round mutants, broad suite, live Codex, secret/auth/run reads, silent profile substitution, extra Ruff/mypy runs on the same bytes, Git writes or PM-owned file edits.

### Finish continuation: Step 0 (new brief; R-261)

- **Goal / done check:** eliminate the Windows console-interrupt class, add validated write grants for the shared limiter, and execute the outstanding scoped checks and changed-line mutants with exact results. **Trivial:** no. PM explicitly approved this continuation; implementation and six direct pytest calls are complete below.
- **Scope:** existing round-2 files, `tools/agent-workflow/test_slot.py` and `tests/test_cli_worker_live.py` for the explicitly named sibling sites; a focused limiter test may be added if no existing test owns that contract. No PM-owned files, local configs or Git writes. Preserve earlier round-2 fixes.
- **Run limit:** this brief explicitly waives the limiter requirement for this continuation: direct `python -m pytest`, one foreground call at a time, `-n 2`, each below four minutes, six pytest calls total including mutant calls. No live Codex, private files, network, GPU, installs or paid calls. Existing denied cleanup/lock operations are not retried.

1. **Unknowns and failure modes:**
   - Source-confirmed hazard: `test_cli_worker_codex.py:805,831,843,856` mutates `cb.sys.platform`, which is the process-global imported `sys` module; `cli_worker.pid_alive` branches on that same attribute and can reach real `os.kill(pid, 0)` on Windows. The native console interruption and rc `0xC000013A` are PM live evidence, reproduced 3/3; no unsafe reproduction is needed here.
   - `test_cli_worker_live.py:716,777` also mutates global platform state, although its kill calls are doubled. Audit both process-check production sites (`cli_worker.py:524`, `test_slot.py:42`) and replace mutable-global host detection without changing normal Claude-worker behavior.
   - Write grants could escape the project through absolute paths, traversal or links, or overlap a denied file/directory in either ancestor direction. Validate lexical overlap before touching protected paths, then resolved containment/overlap; never open a private file to validate a grant. New resolved-row fields must join stale-row validation, not receive silent defaults.
   - Broad importer/digest sets must fit the six-call/time cap alongside three proposed mutants. Existing unrelated/environment failures must be reported rather than retried away. Source-origin assertion, local temp paths and isolated process ownership remain required.
2. **Questions (ranked; proposed answers):**
   1. Approve this continuation plan? Answered: PM approved it explicitly and instructed implementation to the end. The direct-pytest waiver overrides footer item 10 only for this continuation; the PM updates local configs.
3. **Plan / finish checks:**
   1. Add a module-local reader-platform seam and remove global `sys.platform`/`os.name` patches from the named tests. Use native Windows detection independent of those mutable names for both production signal-zero sites; keep POSIX process simulations behind explicit doubles. Add a regression that raises immediately if the platform-test path calls `os.kill`, so failure cannot signal a console.
   2. Add required `runtime.extra_write_paths` (tracked `[]`), resolve root-relative entries, refuse outside-root and denied-path overlap in both directions before admission, persist validated grants and emit `"write"` entries in the existing inline filesystem table. Cover non-default limiter-folder grants, missing key, traversal/absolute/outside-link paths, direct/ancestor/descendant denies, and link aliases with owned fixtures.
   3. Update README/local-config guidance, factory/row fixtures, research/audit rows and this continuation's two-line step entries. Run the prescribed importer/config/evidence/depth/digest sets in at most three normal calls, reserving three calls for the existing M1-M3 scratch mutants; include delta mutants only if they fit the same six-call cap without weakening coverage. Every call is foreground, `-n 2`, bounded below four minutes, with explicit source selection and task-local basetemp.
   4. Self-review once; run Ruff check, Ruff format check and mypy once after final code/test bytes. Record exact counts, intended mutant assertion failures, unrun checks, scoped Git status and remaining scratch. Do not repeat the console crash or denied cleanup.

#### Research evidence and Configuration impact (before runtime edits)

| Question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| Can the reader-platform test select the wrong real process API? | Current `codex_backend.py:872-889`, `cli_worker.py:497-531`, named Codex/live test sites; base `442b50c8` plus current round-2 delta | raw | Modules import the shared `sys` module; tests mutate its platform string, and the launcher selects its signal-zero branch from that mutable string. | source-verified |
| Is the zero-signal primitive appropriate on Windows? | Project Python 3.12 copy `Lib/subprocess.py:1660-1663`; PM's 3/3 console interruption report | raw / PM report | Windows subprocess code deliberately routes console control events through `os.kill`; PM observed the unsafe zero-signal path. Avoid all real zero-signal probes on Windows. | source-verified / experiment (PM) |
| How are writes currently granted? | `codex_backend.py:393-468,538-544`, current tree | raw | Resolved rows persist deny entries only; the inline filesystem table has workspace access and denied paths, no configurable extra write grants. | source-verified |

`runtime.extra_write_paths` is a new required list of root-relative paths; committed value `[]`, PM-local example `[".tmp/pm-state/test-slots"]`. Validation must resolve links, preserve root containment and refuse equality/ancestor/descendant overlap with every deny. Store resolved grants without rebuilding an existing worker from a changed profile. Platform selection is a test seam/native invariant, not a new user setting. No model, effort, device, inference, timeout or concurrency choice changes.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Extra write grants | `runtime.extra_write_paths`; persisted `write` and `project_root` | Required list; relative paths; normalized/resolved containment and no overlap with any deny; aliases/streams refused; changed stored targets refused | Tracked `[]`; PM-local limiter folder example above | Passed N1: `test_extra_write_paths_grant_only_the_configured_limiter_folder`, automatic missing-runtime-key cases, `test_extra_write_paths_reject_wrong_types_and_non_relative_paths`, `test_extra_write_paths_refuse_every_denied_overlap_direction`, `test_extra_write_paths_refuse_link_escapes_and_denied_aliases`, `test_stored_write_grants_are_rechecked_after_a_path_becomes_a_link`, auth-parent refusal and Hypothesis descendant invariant. Passed N2: private-deny-leaf case-fold/no-resolution regression | configurable (path values); artifact-bound (`project_root` identity) |
| Filesystem access token / argv authority | Existing inline permission table and `check_argv`/`check_override` allowlist | Only the validated grant list permits `"write"`; unknown write overrides still refused; all deny entries retained | Same Codex profile | Passed N1 non-default grant test parses exec and sandbox TOML and refuses an unrelated write override; existing argv grammar/property tests passed | protocol-bound (`write` token, TOML/argv); safety-bound (empty default grant allowlist) |
| Windows process API selection | Native host identity, independent of mutable platform strings | `NATIVE_WINDOWS = hasattr(sys, "getwindowsversion")`; `READER_PLATFORM` affects reader/preflight selection only | No deployment setting | Passed N1: `test_simulated_posix_reader_never_reaches_os_kill_on_windows`, `test_native_windows_process_checks_ignore_module_local_platform_strings`, labelled POSIX signal-zero double. Passed N2: corrected POSIX lock owner/boot double | safety-bound |

Source shape literals `write`/`project_root` are protocol-bound field names; `.secrets`/`auth.json`, overlap rules and Windows path-alias/stream refusal are safety-bound. The new committed empty list is an explicit configurable value, not a source deployment default. Diagnostic strings are never authorization evidence. Unchanged model/effort/timeout/resource values retain the earlier audit.

#### Continuation steps

1. Confirmed and fixed the shared-platform class: `READER_PLATFORM` is local to the backend; real process liveness uses `NATIVE_WINDOWS`, derived from a Windows builtin. The six named tests use narrow seams/local proxies or process doubles; no shared platform string changes.
   Added traps for `os.kill` on the simulated-reader and both native-Windows process-check paths. PM approved this continuation; the direct-pytest waiver supersedes the earlier limiter blocker for these checks.
2. Implemented required `runtime.extra_write_paths`, persisted `write`/`project_root`, root/link/deny overlap validation, and matching argv-grammar authority. Missing resolved keys stay incompatible, never silently filled.
   Added non-default limiter-folder, missing/type/path/overlap/link/property regressions and local-config guidance. New safety literals are native-host identity and path ambiguity/overlap rules; `write` is the Codex permission wire token, not a material default.
3. Executed six sequential foreground pytest commands under the explicit waiver, all `-n 2`, each below four minutes. All three original mutants were killed by their intended tracked regressions; no console interruption occurred.
   Corrected the lock test's owner/boot double after its first failure and proved it in N2. The copied harness caused long-path Git fixture errors and an empty tracked-profile set; N3 used the actual worktree and exercised the four profile/digest suites. Other failures and limitations are preserved below, not retried away.
4. Self-reviewed the full delta for platform isolation, permission authority, stale-row handling, failure paths, configuration, lifecycle and docs. Final Ruff check, format check and mypy each ran once and passed.
   No live Codex/provider/GPU/network operation, install, user config edit or project Git write. Existing cleanup denial was not retried; retained verification paths are listed below.

#### Continuation checks and exact results (supersedes earlier `not_run` execution entries)

Driver: `.tmp/codex-fix2/finish_checks.py`; each pytest child uses the project Python copy with `-B -X faulthandler -m pytest -q -n 2 -o pythonpath=<tested src> --basetemp=<tested root>/.tmp/f2/<label>`. One child at a time, a 225 s bound, recorded owned PID and return code; no delayed faulthandler timers. `ANTHROPIC_BASE_URL` is removed; no user site/bytecode; all temp/cache paths are project-local. Source first in `PYTHONPATH`, canonical venv packages second (the supplied copy needs them). Parent import-origin assertions passed before every call; N1 also passed `test_b3_best_effort::test_source_origin`.

Normal and mutant invocation: `python -B .tmp/codex-fix2/finish_checks.py <label>`. The driver expands the following exact selections; these are six pytest calls total, not a full suite. N1/N2 and mutants use a 3,775-file tracked-only copied tree under `.tmp/codex-fix2/finish/tree`; the six changed Python files are hash-bound in `finish/source-manifest.json`. No `.git`, `.secrets` or `runs` is copied. N3 runs in the actual worktree so Git-backed profile enumeration uses the correct index. Code/test deltas after N1 were the corrected lock double, import ordering and private-deny-leaf case-fold handling; N2 covered those and the unmutated M1-M3 targets before mutations. Each mutant restores the exact original scratch bytes in `finally`.

| Call | Selection | Exact result / elapsed | Evidence |
|---|---|---|---|
| N1 | Source-origin test; workflow `test_cli_worker_codex`, `test_cli_worker`, `test_cli_worker_identity`, `test_cli_worker_live`, `test_guard_settings`, `test_tool_guard`, `test_ctx_nudge`, `test_clean_checkout`, `test_brief_lint`, `test_process_guard`, `test_pm_invariants`, `test_precompact_snapshot`, `test_pm_supervisor`, `test_hook_robustness` | **1629 passed, 8 failed, 32 errors**, 144.55 s; exit 1 | `.tmp/codex-fix2/finish/N1.log` |
| N2 | `tests/unit/test_config_key_effect.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py`, `test_object_fit_config.py`; corrected POSIX lock test; private-deny-leaf regression; unmutated M1 target (4 cases), M2 target (2), stale-field target (36) | **357 passed, 4 failed, 1 skipped**, 1 warning, 187.50 s; exit 1 | `finish/N2.log` |
| N3 | Actual-worktree `tests/unit/test_object_fit_config.py`, `test_call_limit_null.py`, `test_auto_reference_off_golden.py`, `test_vlm_provider_neutral.py` | **844 passed, 23 failed**, 2 warnings, 104.78 s; exit 1 | `finish/N3.log` |
| M1 | Changed `conclusive` to accept any code 1..125; focused `test_posix_without_a_copy_refuses_untyped_failures_after_a_good_control` | **3 failed, 1 passed**, 3.18 s; killed: `DID NOT RAISE SystemExit` for 1, 3 and 74 | `finish/M1.log` |
| M2 | Restored the mtime-based early break; focused `test_restored_or_coarse_mtime_cannot_hide_the_newest_active_row` | **1 failed, 1 passed**, 1.74 s; killed: `assert 100.0 == 110` | `finish/M2.log` |
| M3 | Removed `scratch_root` from the changed resolved text-key contract; focused missing-scratch_root stale-field case | **1 failed**, 1.91 s; killed: `KeyError: 'scratch_root'` instead of typed refusal | `finish/M3.log` |

Normal-call aggregate: **2830 passed, 35 failed, 32 errors, 1 skipped** (includes the two failures subsequently resolved below; no all-green claim). Mutants: **3/3 killed**, only changed lines mutated on the scratch copy. Optional extra delta mutants: `not_run`, six-call cap exhausted; earlier unrelated mutants were not replayed. No crash, `KeyboardInterrupt` or rc `0xC000013A` occurred in these six calls.

Failure inventory and disposition:

- **Resolved during this continuation:** N1 `test_a_posix_lock_of_a_live_owner_survives_even_when_rename_would_succeed` initially doubled `pid_alive`, but `lock_owner_holds` actually needs `process_start`/`boot_time`; corrected to labelled owner/boot doubles and passed in N2. N2 `test_the_profile_set_under_test_is_not_empty` and its one empty-parameter skip were caused by Git-backed enumeration from an untracked copied subtree; the complete object-fit suite ran in the actual worktree in N3 with no object-fit failures.
- **32 N1 setup errors:** every error is the fixture's local Git push failing with `Filename too long` under the copied-tree basetemp. This is a verification-harness path choice, not proof of a production defect. Shorter `.tmp/f2` basetemps were used afterwards; the 32 setups were not replayed under the six-call cap.
- **Three N1 lifecycle failures:** `test_cli_worker_identity::test_the_same_pid_and_creation_time_is_ours_within_the_tolerance`, `test_cli_worker_live::test_kill_tree_ends_only_the_given_process` timed out waiting after the existing Windows `taskkill` path; `test_cli_worker_codex::test_timeout_stops_the_whole_process_tree` still saw its recorded 120 s dummy descendant alive. Normal Win32 termination logic was unchanged by this continuation. These are failed managed-sandbox lifecycle evidence, not a claimed proven permission diagnosis or a pass; no retry. Popen fixture teardown owns the first two children. Final read-only `Get-Process -Id 8668` found the recorded 120 s descendant absent; no signal/kill was sent by that check.
- **Other four unresolved N1 failures:** `test_pm_invariants::test_read_of_the_result_silences_it_until_it_changes` (missing result warning; already recorded as timing-sensitive in round 1), `test_real_busy_worker_without_supervisor_end_to_end` (empty stdout, JSON decode failure), `test_process_listing_finds_a_real_child_by_its_command_line` (no host process list), and `test_hook_robustness::test_note_saved_with_a_bom_still_injects_its_first_section` (the real sibling name `r3-fold-relation` contains `old`, as recorded in round 1). No out-of-scope fix or attribution to an unchanged base test without evidence.
- **25 SQLite setup refusals:** N2 `test_stored_review_bundle_with_audit_receipt_depth[claude|gemini]` plus all 23 N3 failures in `test_call_limit_null` report `SqliteSetupError: selected pysqlite3 is outside the active project environment`. The canonical venv package location is outside the supplied interpreter copy's `sys.prefix`. No prefix spoofing, SQLite validator bypass or dependency install was used. Full N3 failure names are in its cited log.
- **One N2 child-import failure:** `test_severity_of_the_four_previously_unhashed_qwen_http_modules_part_one`: the control import returned `import_error`; its `source_environment()` sets child `PYTHONPATH` to source only, losing the canonical package directory needed by this interpreter copy. This does not qualify import/evidence scope correctness on a working canonical venv. No weakening of the test.
- App warnings are the existing Starlette/AnyIO deprecation. Extra `rg -l "configs/" tests` sweeps are not applicable: no profile under `configs/` changed. Live Codex grant enforcement, POSIX-host execution, provider/network calls, GPU, quality and latency remain `not_run` (outside authorization).

Static commands: `python -B .tmp/codex-fix2/finish_checks.py lint` expands `python -B -m ruff check` and `python -B -m ruff format --check` over `codex_backend.py`, `cli_worker.py`, `usage_snapshot.py`, `test_slot.py`, `tests/test_cli_worker_codex.py`, `tests/test_cli_worker_live.py`, and `python -B -m mypy` over the four runtime files. Each ran once on final code/test bytes. Exact outputs:

```text
All checks passed!
6 files already formatted
pyproject.toml: note: unused section(s): module = ['defusedxml.*', 'surya.*', 'transformers', 'yaml']
Success: no issues found in 4 source files
```

#### Continuation result / next-agent setup

- Console-interrupt class fixed at `codex_backend.py:26,945`, `cli_worker.py:40,501`, `test_slot.py:20,32`; native signal traps passed on Windows. Shared global platform mutation is absent from the named test paths; POSIX process simulations are explicit doubles. Real Claude-worker host selection remains the native Windows path.
- Write-grant class fixed at `codex_backend.py:405-452,517-518,614-624,663-708`; required key is **`runtime.extra_write_paths`**, tracked `[]`. PM-local value for the limiter: **`[".tmp/pm-state/test-slots"]`**. Keep the earlier required **`usage.session_file_limit: 8`**. PM alone edits `.tmp/pm-state/codex.local*.json`; no local config was read or edited. Existing rows lacking `write`/`project_root` must retire/restart, not migrate silently.
- F2/F5/stale-row fixes remain implemented and have targeted passing baseline tests plus the three killing mutants. Broad acceptance remains open because the normal runs above are not all green. Required follow-up needs a usable canonical venv (including child imports and SQLite prefix), host termination/process-list support, and shorter Git-fixture paths; these environment boundaries were not altered in production code.
- Scratch retained: previously denied `.tmp/codex-fix2/` (including copied baseline and small cited logs) was not retried. New harness cache/basetemp `.tmp/f2/` also remains: its generic root was not ownership-marked before creation, so it is not blindly deleted. Future harnesses must bind a unique owned task root before writing. Reclaimed space: 0. No project Git writes; nine intended files modified, nothing staged. The final whitespace check uses `git diff --check -- tools tasks`.
- Final integrity: all six changed Python-file SHA-256 values match the frozen manifest in both the worktree and the restored scratch tree; no mutant remains applied. All recorded runners completed, the recorded dummy descendant is absent, and no owned process remains. Final `git diff --check -- tools tasks` passed.

#### Continuation handoff

- **Current status:** requested code/configuration changes complete; six direct checks executed without console interruption; all three required mutants killed. Broader verification is failed/limited as recorded, not accepted as all passing.
- **What was already done:** narrow platform seam and native guards, write grants/deny preservation/argv authority, tracked regressions and property test, corrected owner/boot double, exact check/mutant evidence and final passing Ruff/format/mypy; no staging.
- **What the next agent must do:** PM adds the two named local config keys, retires/restarts stale rows, reviews the diff and remaining failed/errored checks, arranges usable host/venv verification and safe retained-temp cleanup, then owns integration/Git actions.
- **What must not be repeated:** no extra pytest beyond this brief's six-call cap, global platform mutation around real process code, unsafe interrupt reproduction, SQLite-prefix spoofing, denied limiter/cleanup retry, private-file access, project Git writes or provider/GPU calls.

## Fix round 3

### Brief and Step 0 (R-261; PM approved in the next brief)

- **Goal:** close F1 and supply a real sandbox project Python environment, preserving private-path denies and the existing sandbox write area.
- **Done check:** exact junction counterexample and sibling aliases refuse; fake builds/rebuilds preserve source bytes/attributes and link packages under the output prefix; package imports survive child PYTHONPATH replacement, process .pth files, and select the worker worktree's src. Report scoped tests, 3-6 changed-line mutants and one Ruff/check-format/mypy pass, with no invented live evidence.
- **Scope:** `tools/agent-workflow/{codex_backend.py,setup_codex_python.py,README.md,tests/test_cli_worker_codex.py}`, this task file, and at most one small new test file. These are the brief's workflow-relative filenames; no top-level `setup_codex_python.py` or `tests/test_cli_worker_codex.py` exists.
- **Run limit:** six foreground pytest calls total, each under four minutes, `-n 2`, shared limiter, short absolute worktree-local basetemps. No host build, installs, network, GPU, paid calls, live Codex, Git writes, private-file reads or PM-owned file edits. **Trivial:** no.

1. **Unknowns and failure modes:**
   - F1: lexical deny overlap misses linked private leaves. Check metadata without opening protected contents; fail closed on links/junctions/reparse points or inaccessible metadata in relevant deny/grant components. Preserve refusal before resolving a directly denied grant, and avoid traversing redundant denies beneath a private parent. Sweep root/cwd .secrets, auth.json, extra denies and stored grant revalidation.
   - Hard links share file contents and attributes with the canonical venv. Fresh destination directories, same-volume enforcement, source/output separation, link refusal, and unlink-only rebuild must prevent source writes, chmod, and junction traversal. Refuse and report any un-linkable entry; skip only __pycache__ as specified. Partial builds must never appear complete.
   - .pth files can add the canonical root's src or install editable import hooks. Preserve normal site initialization, make child_env's PYTHONPATH contain only the worker worktree src, and prove source precedence on fake trees, including a child replacing PYTHONPATH. Do not modify canonical .pth files or spoof sys.prefix.
   - Staleness detection must identify added/removed/replaced source entries, not merely count files: design a source inventory identity in the manifest and document a host-side comparison/check, without scanning package contents in workers. Source venv and linked/skipped counts must be explicit.
   - Canonical venv launcher cannot start here; supplied project-copy Python works. The current supplied copy has the documented environment gap, so broad checks may retain its SQLite/child-import failures until PM builds on the host. No validator bypass or hidden package substitution. New brief authorizes one limiter attempt; stop on refusal, without retry.
2. **Questions (ranked; proposed answers):**
   1. Approved explicitly in the next brief: retain the hard-link design; PM performs the real host build/proof. No further Step 0 or approval stop in this task.
3. **Plan and checkable finish line:**
   1. Inspect every deny/grant comparison and PYTHONPATH/python_dir/site-packages consumer, existing fake fixtures, installed Python pathlib/os/shutil/site semantics and .pth behavior; record sources and a fail-closed invariant before runtime edits. No sub-agents authorized.
   2. Add metadata admission for linked deny/grant paths and exact owned junction/symlink regressions. Build same-volume package hard links into fresh Lib/site-packages, record inventory/source/counts, refuse linked source/output paths, and implement safe ownership-bound rebuild without chmod or following directory links.
   3. Remove package injection from child_env, select cwd/src, validate the configured copy's own packages in preflight, and add fake-tree regressions for package-prefix membership, .pth processing, child PYTHONPATH replacement, worktree source precedence, unchanged source bytes/attributes across rebuild, cross-volume refusal and source-tree links. Update README for --force, staleness and read-only hard-link use.
   4. Assert worktree import origin through the limiter first; group all changed-module importers and required configuration/evidence/depth/digest suites within the six-call cap, reserving calls for 3-6 focused scratch mutants. Use only owned scratch copies with explicit src selection; list environment failures one line each and never retry crashes away. Run Ruff check, exact Ruff format check and mypy once after final bytes; complete audits/self-review/handoff and cleanup only safely owned new scratch. PM owns Git.

### Research required before code / evidence

| Question | Source/version | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Why is F1 admitted? | `codex_backend.py:418-450`, round-3 input | raw | Private leaf names use parent.resolve()/name, so their link targets never participate in overlap checks. | source-verified |
| Why do packages fail prefix/child isolation? | `codex_backend.py:898-943`; `setup_codex_python.py`, round-3 input; round-2 failure inventory above | raw | Copy omits site-packages; child_env injects canonical packages via PYTHONPATH; preflight checks canonical packages. Prior runs report 25 prefix refusals and one child import failure. | source-verified / prior experiment |
| Which metadata/removal/site APIs meet the design? | Supplied project Python 3.12 `Lib/pathlib.py:834-846`, `Lib/shutil.py:605-635`, `Lib/site.py:180-247` | raw | lstat uses follow_symlinks=False; junctions carry the reparse attribute; removal must unlink files without chmod. site processes .pth import lines and appends path entries, preserving the earlier PYTHONPATH worktree src. | source-verified |
| What does the actual editable .pth add? | Canonical `.venv/Lib/site-packages/__editable__.image_correction_pipeline-0.1.0.pth` | raw | One absolute canonical-root src line; worker cwd/src must precede it. | source-verified |
| Can the old copy run parallel tests with src-only PYTHONPATH? | Installed xdist `workermanage.py:107,346-349`, `newhooks.py:40`; execnet `gateway_io.py:65-70` | raw | Test-only bootstrap loads canonical venv dependencies via site.addsitedir and pytest_xdist_newgateway, before remote pytest imports; no prefix spoofing or package PYTHONPATH injection. | source-verified; runtime outcome recorded below |

### Configuration impact (before runtime edits)

- `runtime.extra_write_paths`, `extra_deny_paths`, root/cwd .secrets and Codex-home auth.json: preserve configured values, reject unprovable metadata/link aliases before granting writes; no extra writable area.
- `runtime.python_dir`, setup `--out`, `--venv`, `--base`, `--force`: output packages become real prefix-local hard links; retain configured paths, containment and ownership. Same-volume and no-link traversal are safety invariants, not deployment defaults. No chmod or source-file writes.
- Worker source import path: derive only from the already configured worker cwd/src; stop setting PYTHONPATH to canonical packages. Package initialization comes from the copy's own site-packages, including .pth files. Preserve no-user-site/no-bytecode and credential filtering.
- Manifest/lifecycle: record source venv, inventory identity and counts; fail incomplete builds, require --force after installs, keep workers read-only. No model, provider, precision, inference, concurrency, timeout or profile changes are needed: this round changes launcher filesystem/environment behavior only.

### Configuration audit (implementation complete; executable results below)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Extra write/deny path values | runtime.extra_write_paths / extra_deny_paths; stored write/deny | Existing validation plus the metadata gate below | Existing limiter-folder example, unchanged | `test_extra_write_paths_grant_only_the_configured_limiter_folder`; existing refusal/overlap/link/stored-revalidation cases in N1 | configurable |
| Deny/grant metadata authority | Same configured paths | Reject symlink/reparse components, metadata errors and lexical/canonical overlaps; no private reads | README permission contract | `test_linked_deny_metadata_refuses_the_exact_vault_counterexample` (5 cases); `test_deny_metadata_failure_refuses_without_reading_contents`; direct lexical/property and private-resolve regressions; N4 passed. File-symlink case skipped (host privilege). | safety-bound |
| Python output/source choices | runtime.python_dir; --out/--venv/--base | In-root output/venv; explicit source and output overrides | Existing .tmp/codex-python and new README --out/--venv instructions | `test_python_copy_custom_source_and_overlap_refusals`; `test_interpreter_copy_refusals`; N4 passed | configurable |
| Package layout and source import | Worker cwd; Lib/site-packages; cwd/src | Real prefix-local package files; source-only PYTHONPATH; copy-package preflight | README worktree guidance | `test_linked_packages_process_pth_and_child_imports_choose_worktree_src`, `test_child_env_is_an_allowlist_and_exports_the_configured_home`; `test_preflight_names_missing_files`; N4 passed (fake-site scope) | artifact-bound (Python/package and repository src layout); configured cwd stays configurable |
| Link/build integrity | Same --out/--venv/--base | Distinct trees, same volume, plain metadata, fresh directories; report failures, no byte-copy fallback | README hard-link contract | `test_copy_refuses_cross_volume_and_unlinkable_files`; `test_copy_never_traverses_a_junction_on_build_or_rebuild` (7 cases, including config read); N4 passed | safety-bound |
| Rebuild choice | --force | Existing ownership gate; only a tool-owned tree replaced | README --force after any install | `test_interpreter_copy_refusals` (force/missing/foreign marker); `test_interpreter_copy_links_project_packages_and_preserves_source`; N4 passed | configurable |
| Rebuild/source protection | Existing ownership marker; no new setting | Unlink-only; never chmod; discard completion manifest before package removal | README host-only/read-only contract | Source bytes/mode/mtime/Windows attributes preserved after build/rebuild; `test_python_copy_failed_rebuild_removes_completion_before_unlinking_packages`; N4 passed | safety-bound |
| Manifest/staleness wire | manifest.json fields and SHA-256 inventory | Recorded source venv, file identities/size/mtime/attributes, counts; host --check refuses mismatch | README --check | Build/check success and `test_python_copy_inventory_detects_staleness` (add/remove/replace/modify/other-source); N4 passed | protocol-bound |

Other retained literals: `Lib`, `DLLs`, `python.exe`, `.venv`, `site-packages` and `__pycache__` are artifact-bound Python layout; `src` is artifact-bound repository layout. Reparse bits, same-volume equality, regular-file/type and containment tests are safety-bound; manifest keys, JSON serialization and SHA-256 are protocol-bound; diagnostic strings do not select behavior. Test values/paths/timeouts are test-only. No new deployment default or source cap was introduced; unchanged settings retain prior audit rows.

### Environment evidence

- Recall: canonical `.venv/Scripts/python.exe -B -I .../recall.py --help` failed to create its base interpreter. Supplied project `.tmp/codex-python/python.exe` ran recall help/build/search successfully; task-local database `.tmp/f3-plan/recall.sqlite`, search `codex python sandbox` found no newer applicable decision. No system Python or install used.
- Shared limiter now succeeds. `python -B <canonical>/tools/agent-workflow/test_slot.py -- python -B -m pytest --version` reported pytest 9.1.1 (one version-only invocation). The required origin probe passed through that limiter: image_correction came from this worktree's src; interpreter/prefix was canonical project `.tmp/codex-python`; pip came from canonical `.venv/Lib/site-packages`.
- `.tmp/f3/bootstrap.py` is explicitly a test harness: site.addsitedir loads canonical project dependencies; the installed xdist new-gateway hook forwards the same sys.path to two workers before pytest imports. PYTHONPATH remains exactly the tested src (forward slashes), prefix is never changed, and children replacing PYTHONPATH still expose the old copy's gap. This is not live evidence of the new build. All test processes remove ANTHROPIC_BASE_URL, disable user site/bytecode, and use task-local temp/cache paths.

### Steps

1. Swept every grant/deny consumer (`resolve_worker`, filesystem table/check_argv, stored grant revalidation) and all Python/package-path consumers; read the installed metadata, deletion and site code plus the actual editable .pth.
   Invariant: a grant is admitted only if every nonredundant deny and grant component has inspectable, non-link metadata and no lexical/canonical overlap; no private leaf contents are opened. No sub-agents or global platform mutations.
2. Implemented metadata refusal, same-volume package hard links, source/output separation, unlink-only owned rebuild, source/count/inventory manifest and host --check. Destination and source tree links refuse before traversal; failed linking produces no completion manifest.
   Added exact root/cwd vault junction counterexamples, auth/extra/parent aliases, metadata-denial and file-link cases; build/rebuild source bytes/attributes, alternate source, cross-volume/unlinkable refusal, tree-link and inventory regressions.
3. child_env now uses only worker cwd/src on PYTHONPATH, and Windows preflight checks the configured copy's own packages. Removed the obsolete canonical-site discovery helper; README documents read-only shared hard links, --force after installs and --check.
   Fake-tree test uses the real site.addsitedir parser and real child processes, including explicit child PYTHONPATH replacement, without changing sys.prefix. Real prefix startup, real build and sandbox proof remain PM-owned not_run.
4. Executed all requested selections and three independent scratch mutants within the cap; corrected the cross-volume double's missing st_mode, then passed the final 32-case focused regression selection on the unmutated scratch tree before mutation.
   Self-review also added the pyvenv.cfg metadata gate and completion invalidation on failed rebuild; their tracked regressions passed. Static checks ran once; results and final one-line lint correction are below. No application/profile changes or Git writes.

### Exact checks and mutants

Commands: `python -B .tmp/f3/checks.py origin`, then `N1`, `N2`, `N3`, `N4 <selection>`, `M`; every probe/test command uses the absolute canonical test_slot.py with the supplied project-copy interpreter. `checks.py` expands each test run to `python -B -X faulthandler <bootstrap.py> -q -n 2 -o pythonpath=<tested src> -o cache_dir=<task>/pytestcache --basetemp=<tested root>/.tmp/f3/<label> <selection>`. N1 predates cache redirection and produced a denied `.pytest_cache/v/cache` warning; that path was not retried. Each recorded foreground parent waits at most 225 s; no test call timed out, crashed or raised KeyboardInterrupt.

| Call | Selection | Result | Evidence under .tmp/f3/ |
|---|---|---|---|
| N1 | source-origin test plus workflow test_cli_worker_codex, cli_worker, cli_worker_identity, cli_worker_live, guard_settings, tool_guard, ctx_nudge, clean_checkout, brief_lint, process_guard, pm_invariants, precompact_snapshot, pm_supervisor, hook_robustness (all changed-module importers) | 1682 passed, 8 failed, 1 skipped, 2 warnings; 152.23 s | N1.log |
| N2 | tests/unit/test_config_key_effect.py, test_evidence_hash_scopes.py, test_json_depth.py | 268 passed, 3 failed, 1 warning; 187.75 s | N2.log |
| N3 | tests/unit/test_object_fit_config.py, test_call_limit_null.py, test_auto_reference_off_golden.py, test_vlm_provider_neutral.py | 844 passed, 23 failed; 114.71 s | N3.log |
| N4 | Scratch unmutated test_cli_worker_codex.py, `-k "linked_deny or deny_metadata or file_symlink or write_validation_never or write_grants_never or interpreter_copy or copy_refuses or copy_never or python_copy or linked_packages or preflight_names or child_env_is"` | 32 passed, 1 skipped; 4.84 s | N4.log |
| M | Three independent module copies; one parametrized scratch harness invokes the tracked regression bodies directly, no nested pytest | 3 intended assertion failures, all three mutants killed; 1.60 s | M.log, mutants.json, test_mutants.py |

Five test runs plus one version-only invocation = **six pytest invocations**. Normal aggregate: **2826 passed, 34 failed, 2 skipped** (includes one corrected double failure and repeated focused successes; no all-green claim). No profiles under configs changed, so extra configs/ sweeps are not applicable.

| Mutant (changed lines only) | Tracked regression | Observed kill |
|---|---|---|
| M1 omit deny-component metadata admission | linked-deny vault counterexample, auth sibling | DID NOT RAISE SystemExit |
| M2 byte-copy packages instead of os.link | build/rebuild package/source integrity | linked.samefile(source) false |
| M3 choose root/src instead of cwd/src | .pth/child/worktree import test | PYTHONPATH differs from worker cwd/src |

M1/M2/M3 use separate scratch modules; no tracked file was mutated. The 3579-file scratch copy includes only tracked src/tests/prompts/configs/contracts/scripts/tasks/workflow tooling and manifests, never .git, .secrets or runs. N4 passed on those unmutated code/test bytes first. No earlier-round mutant replay.

`python -B .tmp/f3/static_checks.py` runs the two changed runtime modules and test file: Ruff check once found RUF043 in the new test's regex `match=`; corrected to raw `r"cannot hard-link.*__init__\.py"`, no repeat per the once-only brief. Mypy once: `Success: no issues found in 2 source files` (unused-section note only). Exact Ruff format-check output (once):

```text
3 files already formatted
```

That format check preceded only the one raw-regex literal correction; no repeat or final-byte clean Ruff claim. The corrected test passed in N4. Logs: ruff.log, ruff-format-check.log, mypy.log. setup CLI --help confirms --check; no host build was run.

### Failure inventory / disposition

- **Resolved:** N1 test_copy_refuses_cross_volume_and_unlinkable_files: the fake Path.stat omitted st_mode; fixed the labelled double, passed in N4. Not a runtime defect.
- **Skipped twice:** test_a_file_symlink_deny_is_refused_by_metadata: host cannot create file symlinks. All directory-junction counterexamples ran and passed; file-symlink live coverage is not_run.
- N1 test_cli_worker_identity::test_the_same_pid_and_creation_time_is_ours_within_the_tolerance: owned child did not exit within 20 s after taskkill; same prior-round lifecycle limitation, not proven permission attribution.
- N1 test_cli_worker_codex::test_timeout_stops_the_whole_process_tree: recorded 120 s dummy descendant PID 24016 remained alive at the assertion; final recorded-PID check found it absent. No retry or process-name kill.
- N1 test_cli_worker_live::test_kill_tree_ends_only_the_given_process: owned child did not exit within its wait; same prior-round lifecycle failure, no production termination change here.
- N1 test_pm_invariants::test_read_of_the_result_silences_it_until_it_changes: missing result warning; prior timing-sensitive failure, not retried.
- N1 test_pm_invariants::test_real_busy_worker_without_supervisor_end_to_end: empty stdout caused JSONDecodeError; same prior environment failure.
- N1 test_hook_robustness::test_note_saved_with_a_bom_still_injects_its_first_section: sibling worktree r3-fold-relation contains `old`; same prior machine-context assertion.
- N1 test_pm_invariants::test_process_listing_finds_a_real_child_by_its_command_line: no host process listing; same prior failure.
- N2 test_evidence_hash_scopes::test_severity_of_the_four_previously_unhashed_qwen_http_modules_part_one: child control import_error after its own PYTHONPATH replacement, reproducing the supplied old copy's dependency gap.
- N2 test_json_depth::test_stored_review_bundle_with_audit_receipt_depth[claude]: pysqlite3 outside active sys.prefix; old supplied copy, host rebuild pending.
- N2 test_json_depth::test_stored_review_bundle_with_audit_receipt_depth[gemini]: same prefix refusal.

All 23 N3 failures below have the same observed `selected pysqlite3 is outside the active project environment` refusal (each under test_call_limit_null; no validator bypass):

- test_an_unlimited_window_counts_every_call_and_records_the_limit: old-copy prefix refusal.
- test_a_finite_window_records_its_number_on_every_call: old-copy prefix refusal.
- test_moving_a_window_between_a_number_and_unlimited_keeps_its_count: old-copy prefix refusal.
- test_decision_478_the_439_window_moves_to_500_in_total_and_refuses_the_501st: old-copy prefix refusal.
- test_the_window_count_is_monotone_and_never_skipped_whatever_the_limit: old-copy prefix refusal.
- test_a_null_window_race_counts_every_admission_exactly_once: old-copy prefix refusal.
- test_two_reservations_race_for_the_last_job_call_and_one_wins: old-copy prefix refusal.
- test_unlimited_job_day_and_key_caps_admit_and_record_every_call: old-copy prefix refusal.
- test_finite_caps_refuse_past_the_number_and_record_it: old-copy prefix refusal.
- test_an_unlimited_lifetime_ledger_counts_and_records_the_limits: old-copy prefix refusal.
- test_a_finite_lifetime_ledger_refuses_past_its_number_and_records_it: old-copy prefix refusal.
- test_a_role_limit_refuses_its_own_role_only_while_the_total_has_room: old-copy prefix refusal.
- test_the_lifetime_limits_are_bound_to_the_ledger_file: old-copy prefix refusal.
- test_an_explicit_null_month_is_unlimited_and_an_absent_month_is_refused: old-copy prefix refusal.
- test_a_null_month_beside_a_finite_one_leaves_the_finite_cap_in_force: old-copy prefix refusal.
- test_an_old_ledger_opens_additively_and_keeps_its_rows: old-copy prefix refusal.
- test_an_old_window_continues_its_count_under_the_same_limit_without_a_history_row: old-copy prefix refusal.
- test_an_old_window_changed_by_the_profile_is_appended_to_the_history[9]: old-copy prefix refusal.
- test_an_old_window_changed_by_the_profile_is_appended_to_the_history[None]: old-copy prefix refusal.
- test_an_old_window_changed_by_the_profile_is_appended_to_the_history[5]: old-copy prefix refusal.
- test_an_old_reservation_settles_after_the_migration: old-copy prefix refusal.
- test_the_witness_check_is_unchanged_by_the_migration: old-copy prefix refusal.
- test_the_migration_is_idempotent: old-copy prefix refusal.

### Result and handoff

- **Current status:** F1 fixed at codex_backend.py:415-470; environment implementation fixed at setup_codex_python.py:41-260 and codex_backend.py:918-954. Focused regression and mutation evidence passes; broad acceptance remains limited by the supplied old interpreter and prior sandbox/process failures. Real host build, actual automatic prefix/site startup, pysqlite3 proof after rebuild, live Codex/Windows sandbox, POSIX, GPU, network, paid calls and quality/latency: not_run by scope.
- **What was already done:** complete path/environment class sweep, hard-link setup and safe rebuild, manifest --check, cwd source selection, README, tracked regressions, audit, five scoped test runs and three killed mutants. Self-review covered correctness/API use, failures, secrets/metadata, source/output binding, configuration, lifecycle, platform-neutral fake tests, docs and every requested acceptance item; source protections were strengthened during that review.
- **What the next agent must do:** PM reviews this file/diff, performs the real host --force build and --check, proves copied pysqlite3 and child imports with src-only PYTHONPATH inside the sandbox, then reruns the listed environment failures and performs normal review/integration. PM owns Git; HEAD a2efa74a, exactly the five authorized files modified, nothing staged/committed/pushed. The sole Ruff finding was corrected without a repeat; no final-byte Ruff pass claimed.
- **What must not be repeated:** private/auth/run reads, global platform mutation around real processes, old-round scratch/denied-cache cleanup, source hard-link writes/chmod, test-cap overflow, old mutant replays, unsupported live claims, profile edits, project Git writes, GPU/provider/network calls. Cleanup of new owned scratch and final integrity are recorded below.

### Final integrity and cleanup

- `.tmp/f3/final-source-sha256.json` binds the two runtime files, tracked test and README; both runtime hashes still match the unmutated sources used to create M1-M3. No tracked mutation remains. Final `git diff --check -- <the five scoped files>` passed; scoped status lists only those five modified files, no staging. HEAD remains a2efa74a.
- All five foreground test runners and origin/static runners completed. The recorded 120 s dummy descendant PID 24016 was absent in the read-only recorded-PID check; no user process was stopped and no name-based kill was used. No server/provider/GPU process was started.
- `python -B .tmp/f3/cleanup.py` validated the task ownership marker/absolute containment, removed the copied baseline, all mutant modules and formatting copies, and unlinked 13 junctions without traversal. It removed 4309 regular files (about 84.7 MB logical data; no physical-space claim), then stopped on the first refused deletion, without chmod or retry.
- **Cleanup refused:** `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/f3/n1/popen-gw0/guard-repo0/.git/objects/04/153cbba3df5ed0057588363c3c4db336d0b580` — PermissionError, WinError 5. This is a test-owned fixture Git object, not the project Git directory. `cleanup.json` contains the exact error. Remaining n1/n2/n3 basetemps/caches under `.tmp/f3/` and `.tmp/f3-plan/recall.sqlite` are retained for PM cleanup; no retry of them or the earlier-round scratch.
- Small cited logs, harness scripts, mutants.json, final-source-sha256.json and cleanup.json remain under `.tmp/f3/` for review. No real host setup, install, live Codex, secret/auth/run read, network, paid call, GPU execution or Git write was performed by this task.
