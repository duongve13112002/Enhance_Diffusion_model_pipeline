> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-E2 PM delta review 4

Date: 2026-10-07. Reviewer assignment: fresh GPT-6.1 Sol, high effort, cross-family review. Scope: `98edf97..e8c5672`; reviewed HEAD `e8c5672b68a8f20daba056c96d9520f9226545b5`, branch `r3-embedding-gemma2-20261007`.

No new findings. P2 no longer reproduces in any of the four requested client/model combinations. F1 kills the echo-from-request mutant. This is Windows CPU/mock-contract and source-review acceptance of the two PM deltas, not live model, deployment, quality or performance acceptance. Cleanup remains blocked by automatic approval review, separately from the code verdict.

## Scope and research evidence

Read the task's last two sections, `R3_E2_REVIEW_2_SOL.md`, `R3_E2_REVIEW_3_OPUS.md`, both changed code/test paths, the shared validator/evidence builders, embedding client callers, relevant configuration mapping and examples, and repository/parent instructions and onboarding documents.

**Research required before code:** no implementation is assigned. Verify that the reused input validator bounds the snapshot, that both clients use it before their role loops, and that scripted response headers are independent of request headers. Reuse the recorded SDK research; no network research or new external API is needed.

| Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|
| Task handoff, Attempt 2 research table; N060 integration note | Recorded summary reused | SDK 3.13.0 raw responses expose headers and synchronous `parse()` in both transport paths; model research is unchanged | Recorded research, not newly executed SDK/model qualification |
| `openai_embeddings.py`, HEAD e8c5672 | Raw source | Lines 690-692 and 868-869 snapshot once; lines 896-929 enforce bounded iteration, batch size, input validity and aggregate character budget | Code inspection |
| `test_embedding_role_header.py`, HEAD e8c5672 | Raw source and tests | Lines 582-588 script raw-response headers independently; lines 665-666 assert the distinct sync echo and absent async echo | Code inspection; mock_contract |
| Canonical read-only `.venv`, session assertions | Runtime metadata | Python 3.12.10, pip 25.0.1, pytest 9.1.1, openai 3.13.0, pydantic 2.13.5; worktree/copied-source import origins verified inside pytest | Environment observation |

## Findings and closure evidence

### Previous P2: closed, reproduced verification

**Original severity/class:** P2, mutable-input evidence binding / caller sequence re-read. **Locations:** `src/image_correction/openai_embeddings.py:690` and `:868`; tracked regression `tests/unit/test_embedding_role_header.py:506`.

**Steps:** configure the role policy with Qwen/768 or Gemma/512; pass `['lake']`; use a labelled text-only endpoint double that echoes the requested role and returns a vector whose first axis depends only on text. Between requests, replace the caller entry with `river`. The async reproduction uses a separate task and events: the first request waits until that task mutates the list. Repeat synchronously, mutating during the first transport call.

**Observed/expected:** every combination sends `('lake',)` twice and raises `embedding_role_not_processed`; no evidence is returned. This is the expected refusal, rather than the earlier false qualification from different texts. Role-applying positive controls return valid evidence for all four combinations, still using the original snapshot.

**Why it matters/minimal fix:** text differences must not impersonate role processing. The applied fix takes one validated immutable tuple before both requests. Re-reading the caller in either role loop is killed by the tracked regression, independently for each client.

**Sibling sweep:** replacing, growing beyond the configured batch bound, clearing, introducing a non-string, and introducing over-budget text between requests all leave the second request unchanged (20 cases). A custom sequence that changes on its second iteration is read once in each combination (4 cases). Four role-applying positive controls pass. Both clients' single-request `embed` and plain `probe` paths validate once before transport; official transports convert that tuple to a request list. `probe_roles` is the only embedding-client multi-request path over one input batch. `_embedding_role_probe_evidence` reads only results/acknowledgements. The production knowledge adapter prepares a tuple and makes one client request; the B3 caller uses a fixed tuple for one plain probe. No other caller-sequence re-read across embedding requests was found in this sweep.

### Previous F1: closed, reproduced verification

**Original severity/class:** P3, circular test oracle / request-derived response evidence. **Locations:** `tests/unit/test_embedding_role_header.py:582`, `:588`, `:665`, `:666`; exercised transport reads at `src/image_correction/openai_embeddings.py:393` and `:459`.

**Steps:** run the official-transport test with request header `document-v1`. The raw sync response independently contains `response-echo`; the raw async response has no role header. In one copied-source mutant, replace both `raw.headers.get(EMBEDDING_INPUT_KIND_HEADER)` reads with `kwargs['extra_headers'].get(EMBEDDING_INPUT_KIND_HEADER)`.

**Observed/expected:** production returns `response-echo` and `None` respectively; the baseline passes. The mutant returns the request's `document-v1` and fails at test line 665 with an acknowledgement mismatch (`document-v1` versus `response-echo`). Both transport calls completed before that assertion. Expected: a request echo cannot satisfy these independently scripted response expectations.

**Why it matters/minimal fix:** the earlier double could hide forged acknowledgement provenance. The applied test-only fix separates the response script from the request. **Sibling sweep:** both sync and async raw paths and both plain paths execute; parsed bodies remain equal, plain replies stay bare, role replies retain response headers, the sync request header is copied, and no extra body/query extension appears. Source inspection confirms both transports read the response. This combined mutant proves F1 catches the regression; it is not a separate isolated async-only mutation result.

**Accepted residual:** R-E2-1 (direct builder prompt binding) is explicitly accepted by the user and excluded from findings. Its old reproduction was not repeated. No new blocker is inferred from the unchanged Opus notes.

## Configuration impact and audit

No setting, schema, default, profile, dependency, backend identity or operational limit is added or changed by this delta. The new snapshot reuses existing configured limits. The review itself changes no runtime file.

| Configuration path / value | Validation | Example/profile | Override or failure evidence | Literal class |
|---|---|---|---|---|
| `knowledge.embedding.max_batch_inputs` -> `OpenAIEmbeddingConfig.max_batch_size` | Strict integer 1..2048; snapshot consumes at most configured limit + 1; rejects empty/oversized batches | `configs/external-knowledge.example.yaml`, `configs/services/embedding-gemma2.example.yaml` | Reviewer override 2: exact batch 2 passes; 3 fails; lying infinite sequence reads exactly 3 then fails; both clients. Tracked config override test also passed | configurable; existing validation ceiling and lookahead are safety-bound |
| `knowledge.embedding.max_input_characters` -> same client field | Strict bounded integer; aggregate snapshot character sum | Same profiles | Reviewer override 8: total 8 passes; total 9 and single text length 9 fail with `embedding_input_too_large`; both clients | configurable |
| `knowledge.embedding.backend_extension_policy` | Policy checked before snapshot; only role policy admits role probe; no new policy value | External example retains `forbid`; Gemma managed example retains its external fields inactive | Permitted role-header module's policy/refusal tests passed; all diagnostic role probes explicitly select `input_kind_header_v1` | configurable; existing role vocabulary and failure codes are protocol-bound |
| Retained literals in changed runtime lines | No new runtime literal; reuse configured validation and existing role order | No new profile/default needed | Both snapshot mutants killed; validation probes and tracked regression passed | configurable references; existing role order is protocol-bound |
| New regression fixtures and response script | Confined to labelled tests; fixed text/vectors, `response-echo`, absent header and assertion codes | Test-only, no deployment profile | 112 baseline tests; 3 targeted mutants killed | test-only |

No unclassified runtime literal, ignored setting or hidden material default was introduced. Model family/variant/task/format, provider/path/endpoint, device/dtype/RAM/VRAM, workers/concurrency, geometry/steps/guidance/strength/seed, retries/deadlines, directories and lifecycle settings are unchanged. Their live adequacy is not requalified by this delta review.

## Coverage

| Dimension | Result / evidence boundary |
|---|---|
| Correctness and evidence binding | P2 closed in sync/async Qwen/768 and Gemma/512; one snapshot before both requests |
| Mutable-input sibling forms | Replace/grow/clear/invalid/oversize: 20 refusals with identical original requests; 4 single-read sequence checks |
| Positive behavior | 4 role-applying model/client controls qualify; exact batch/character boundary passes in both clients |
| Input edge cases and bounds | Both clients: str, bytes, iterator, None -> TypeError; empty/oversized batch -> `embedding_batch_size_invalid`; empty/non-string/unreadable entries -> `embedding_input_invalid`; aggregate/single-text overflow -> `embedding_input_too_large`; zero transport calls on all 24 invalid cases |
| Other multi-request paths | Embedding client, knowledge adapter and B3 caller sweep described above; no sibling re-read found |
| Wire/protocol and response provenance | F1 response script independent; mismatch and absent echo observed; request-copy mutant killed |
| Response validation and evidence schema | Permitted modules' model/dimension/index/vector/size/role/schema tests pass; no schema change |
| Failure paths and redaction | Existing typed failure/timeout/input/echo refusals pass; diagnostic refusals emit fixed codes |
| Concurrency, cancellation and lifecycle | Existing overlap/capacity/cancel/close tests in OpenAI module pass; all 54 diagnostic clients close once with active count zero, no detached async operation |
| Security and secrets | Dummy in-memory credentials only; no real `.secrets/` access; no provider/network call or dependency installation |
| Configuration and literals | Row-by-row audit above; explicit non-default batch and character limits exercised |
| Backend identity, topology and resources | Model/dimension identity controls exercised as doubles; device/dtype/RAM/VRAM/worker deployment controls unchanged, live qualification not_run |
| Geometry/inference budgets/directories | No geometry, seed or inference-default change; test temp/Hypothesis paths project-local; runtime settings unchanged |
| Tests and mutation sensitivity | Only the two allowed modules, 112 passed; 54 separate diagnostic cases; exactly 3 source mutants killed; no collection/setup failures counted as kills |
| Research, docs and handoff | Existing research reused; task's two PM sections match reviewed changes; report supplies four labels |
| Platforms, integration and quality | Windows CPU/mock-contract only; Linux/GPU/model/provider integration, semantic quality and performance not_run |
| Git and scope | HEAD unchanged; tracked diff clean before report; only new untracked task report intended; no commit/push |
| Cleanup | Attempt rejected by automatic approval review; exact owned scratch inventory below; no source restored because tracked source was never edited |

## Commands and results

All paths below are relative to this worktree unless absolute. The scratch runner asserts `image_correction.__file__` and `openai_embeddings.__file__` against the selected source inside `pytest_sessionstart` and before every test. Mutant subprocesses receive their own source root and the same guard. No xdist workers were requested (`-n 0`, below the limit of two).

```powershell
$reviewScratch = Join-Path (Get-Location) '.tmp\sol-review4'
$env:TMP = Join-Path $reviewScratch 'temp'
$env:TEMP = $env:TMP
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$env:REVIEW_SOURCE = $env:PYTHONPATH
$env:REVIEW_PROBES = '1'
$env:HYPOTHESIS_STORAGE_DIRECTORY = Join-Path $reviewScratch 'hypothesis'
& 'D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe' .tmp\sol-review4\runner.py tests/unit/test_embedding_role_header.py tests/unit/test_openai_embeddings.py -o "pythonpath=$env:REVIEW_SOURCE" -n 0 -p no:cacheprovider --basetemp="$reviewScratch\baseline" --hypothesis-profile=explore -q
& 'D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe' .tmp\sol-review4\mutate.py
git diff 98edf97..e8c5672 -- src tests
git diff --exit-code
git status --short
git rev-parse HEAD
git branch --show-current
```

Baseline: **112 passed**, no failures/skips; one installed Starlette/AnyIO deprecation warning; pytest 6.54 seconds. The 54 review diagnostic cases execute in the runner's session-finish hook, separately from the pytest test count. Full log: `.tmp/sol-review4/baseline.log`; diagnostic observations: `probe-results.json`.

Mutation driver copied only `src`, excluding bytecode, and asserted replacement counts. Each child ran the named test with `-o pythonpath=<mutant>/src -n 0 -p no:cacheprovider --basetemp=<mutant>/pytest -q`; environment `PYTHONPATH` and `REVIEW_SOURCE` also named that exact copy. Import-origin assertions passed inside every pytest child.

| Mutant | Focused node in `tests/unit/test_embedding_role_header.py` | Result |
|---|---|---|
| M1-async-reread: role loop uses `input_texts`, one replacement | `test_role_probe_binds_both_roles_to_one_input_snapshot` | Killed: `DID NOT RAISE OpenAIEmbeddingError`, line 514; exit 1, one failed |
| M2-sync-reread: role loop uses `input_texts`, one replacement | Same node | Killed: `DID NOT RAISE OpenAIEmbeddingError`, line 520; exit 1, one failed |
| M3-request-echo: both response header reads replaced with request header reads, two replacements | `test_official_transports_forward_only_a_copy_of_the_role_header` | Killed: acknowledgement assertion at line 665; exit 1, one failed |

Commands, exact substitutions and raw failures remain in `.tmp/sol-review4/mutant-results.json`, `mutate.py` and `M1-async-reread.log`, `M2-sync-reread.log`, `M3-request-echo.log` because cleanup was rejected. The M1/M2 tests are deliberately the same tracked regression used by the PM: these are independent copied-source checks of the risky changed lines, not a broad mutant replay.

**not_run:** full suite and all other test modules (explicit scope); GPU/hardware probing, model loading/downloads, provider/network calls, Linux/H200, real serving sockets, live quality/performance, SDK raw-source re-inspection and earlier attempt live checks (unchanged/reused); ruff/mypy (already checked by author/PM, no concrete suspicion); accepted direct-builder residual reproduction; extra mutants beyond the three; commit/push. No package was installed or canonical environment file intentionally written.

## Cleanup and handoff

Automatic approval review rejected the worktree-local `Remove-Item -LiteralPath <owned target> -Recurse -Force` cleanup command with **"blocked by policy"** before execution. A subsequent read-only, no-follow inventory verified containment and no links/junctions or credential directories in these targets: **17,449,272 bytes, 601 files, eight owned roots remain; 0 bytes reclaimed**. Seven test fixture roots were recorded as they were created by pytest, rather than inferred from other agents' scratch.

Remaining roots:

- `.tmp/sol-review4`
- `.tmp/tests/267c8eb801d8-78d076bf`
- `.tmp/tests/27c4399b94d3-b9739696`
- `.tmp/tests/5e37337b1ab1-b262db7b`
- `.tmp/tests/621f403e39c7-b7118488`
- `.tmp/tests/8e95531457c4-2f2b6362`
- `.tmp/tests/c6c075733cb0-8dbaaad8`
- `.tmp/tests/f8ca99084e6b-21249ba9`

All started pytest/mutant subprocesses completed and were reaped by their parent; no service, model worker or persistent server was started. Unrelated scratch was not removed. Cleanup is an operational blocker, not a code finding.

- **Current status:** READY for the scoped PM delta; cleanup blocked. Branch and HEAD unchanged. Only `tasks/R3_E2_REVIEW_4_SOL.md` is added as an untracked report; no tracked file edited, commit or push.
- **What was already done:** P2 closure and sibling sweep; F1 closure; 112 allowed tests, 54 diagnostic cases and three killed mutants; configuration/research/coverage audit and exact scratch inventory.
- **What the next agent must do:** PM may use this scoped acceptance with Opus review 3 for the local R3 integration; retain R-E2-1 as accepted. Remove only the eight owned roots above from a permitted environment; preserve any needed small logs first.
- **What must not be repeated:** unchanged model/SDK research, downloads, previous live checks, accepted R-E2-1 reproduction, full suite in this worktree, or these tests/mutants on unchanged bytes without a new concern. Never infer live role processing or deployment readiness from these doubles.

VERDICT: READY
