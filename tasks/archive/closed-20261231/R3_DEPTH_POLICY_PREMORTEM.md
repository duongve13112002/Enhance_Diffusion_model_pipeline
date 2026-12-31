> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-D depth policy pre-mortem: attack catalogue (decision 130)

Author: fresh Claude Opus 5.5 (`opus-qa-high`), read-only, 2026-10-06, worktree `r3-depth-20261006` at `d6f3171`. Rows marked (R) were reproduced by a CPU probe; the others are reasoned. Environment: canonical `.venv`, Python 3.12.10, pydantic 2.13.5, pydantic-core 2.46.5, PyYAML 6.0.3. PM rulings are in `tasks/R3_DEPTH_POLICY_TASK.md`.

## Fail-closed allowlist invariant (proposed)

Inside `src/image_correction`, external bytes or text become Python containers only through one shared, stdlib-only bounded-decode module.

- Its entry points take the payload, an explicit named `max_depth` and the parser's own options. Examples: `loads_bounded(data, *, max_depth, **json_kwargs)` and `validate_json_bounded(model, data, *, max_depth, **kw)`.
- Each entry point scans the exact object it then parses.
- A tracked AST test lists every call that can turn bytes into containers:
  - `json.loads`, `json.load`, `JSONDecoder.decode` and `JSONDecoder.raw_decode`;
  - `*.model_validate_json`, `TypeAdapter.validate_json` and `pydantic_core.from_json`;
  - `.json()` on HTTP responses, and `yaml.*load*`;
  - FastAPI handlers that take a body model.
- The test fails unless each call goes through the bounded module or matches a closed allowlist entry `{file, function, parser, class, reason}`. The allowed classes are:
  - `GENERATED-from-bounded-source`;
  - `STRING-TOKEN`;
  - `LIBRARY-INTERNAL` (the entry names its byte cap);
  - `YAML-separate`;
  - `DEFERRED-B3`.

  An unknown call fails the test.
- A depth refusal always raises. It never becomes `None`, `False`, a default value or a "not JSON" classification.

## 1. Scanner correctness

| ID | Input / state | Wrong result | Invariant | Test |
|---|---|---|---|---|
| S1 (R) | A `str` passed to `require_stored_json_depth` (`prompts.py:327`, bytes-only). | `AttributeError` escapes `except ValueError`; the refusal is untyped or a 500. About 20 NONE sites pass `str`. | Accept `str`, `bytes`, `bytearray` and `memoryview`; scan a `str` as given. | Input type × 64 accepted / 65 refused, and the refusal is a `ValueError` subclass. |
| S2 (R) | `memoryview` input. | Same as S1. | Same. | Same. |
| S3 (R) | UTF-16-LE frame with U+2200 and U+5D5D inside a string, then 1,300 levels of `[`, sent to the Linux `_decode_frame` (`linux_process_ownership.py:263-282`, byte scanner, `MAX_FRAME_NESTING = 2`). | The scanner leaves the string early; `json.loads(bytes)` auto-detects UTF-16 and decodes 1,301 levels. PRE2 is bypassed. | The scanner sees the parser's characters: the same `str`, or bytes decoded with `json.detect_encoding` as `json.loads` does. jiter sites refuse non-UTF-8 bytes. The Linux frame refuses non-ASCII. | Property over UTF-8, BOM, UTF-16 and UTF-32 with U+225B, U+5D5D and U+2200, per family. |
| S4 (R) | `b'["\xed\xa0\x80"]'` (UTF-8-encoded surrogate). | `json.loads` accepts (`surrogatepass`); the guard raises `UnicodeDecodeError` with the payload in `.object`. | Match the parser's decoding, or document and type the new refusal. | Guard result equals parser result per site. |
| S5 (R) | Escaped backslash before a quote, `\"`, `[`, `{`, `"` inside strings. | Hidden or invented nesting. The current scanner is correct. | String and escape state follow the JSON grammar. | 64/65 boundary property over `[]{}"\` and `\uXXXX`. |
| S6 (R) | JSONL scanned as one buffer: an unterminated string line, then a line 3,000 deep. | Whole-buffer guard passed; `json.loads` of line 2 raised `RecursionError`. | Scan exactly the unit the parser receives: one line (`knowledge_api.py:371`, `knowledge_import.py:170`), one frame, one artifact. | Deep line after an unterminated line is refused, and the parser stub is never called. |
| S7 | `raw_decode(raw, index)` (`prompt_segments.py:171`, `reviewed_ledger.py:663`). | Scanning from 0 gives the wrong string state. | Classify as STRING-TOKEN with the assertion `raw[index] == '"'`; if a container is ever decoded, scan `raw[index:]`. | A container at `index` is refused. |
| S8 | Empty, whitespace, scalar, `[]`, `{}`, `{"a":[{}]}`. | Off-by-one at the root. | The root container counts as 1; scalars count as 0. | Exact 64/65 for arrays, objects and alternating nesting. |
| S9 (R) | 500 × `]` then 65 × `[`; or `[]` then 5,000 × `[`. | A scanner without a floor at 0 lets leading closers buy extra depth. | Floor at 0, or refuse when depth would go negative; mapping unchanged for trailing data. | Underflow property. |
| S10 | UTF-8 BOM in bytes or `str`. | A BOM-stripping guard changes what is accepted. | The guard never alters what the parser receives. | BOM case per site. |

## 2. Coverage

| ID | Input / state | Wrong result | Invariant | Test |
|---|---|---|---|---|
| C1 | Call kinds missing from the inventory: `raw_decode`; httpx `.json()` (`flux2_private_http.py:2063` and `2106`, `qwen21_qualification.py:2838`, `b3_cluster_smoke.py:1160`); FastAPI body models (`api.py:112`, `correction_api.py:372`, `knowledge_api.py:1488`, which call `await request.json()` with no cap; `fastapi/routing.py:469-473` maps `RecursionError` to 400). | Unguarded parses reported as "zero NONE". | The AST allowlist covers these kinds. Body models become bounded `request.stream()` plus `validate_json_bounded`, or are allowlisted with a byte cap. | AST test; a deep body to `/v1/reviewed-corrections/validate` gets the decided 4xx and never reaches the parser. |
| C2 (R) | About 30 `model_validate_json` sites. jiter refuses only above depth 200. | Depth 65-200 accepted. Patching `json.loads` in tests proves nothing here. | Guard before jiter. | Patch `Model.model_validate_json` or `pydantic_core` to raise; depth 65 is refused by the guard. |
| C3 | Helper aliases: `editor_smoke._validate_json` (`:1388`, also `editor_concurrency_smoke`), `_read_json`, `_read_model`, `load_strict_json`, `_strict_json`. | Missed or double-counted. | Guard inside the helper; the helper is the listed entry point. | One property per helper. |
| C4 | SQLite TEXT: `correction_jobs.py:2667`; `knowledge_store.py:524`, `1167`, `1168`, `1426`. | `str` hits S1; tampered or legacy rows are trusted. | Bounded decode of the `str`. | A deep row raises the store's own error. |
| C5 | Child launch files, stdout and argv: `editor_worker.py:159`, `sam3_worker.py:49`, `flux2_reference_smoke.py:115` and `271`, `editor_smoke.py:908`, `flux2_smoke.py:1021`, `linux_process_ownership.py:1247` and `1426`. | Unguarded, or heavy imports in the guardian. | Guard all; the Linux guardian stays stdlib-only. | Per-family property. |
| C6 | HTTP client responses: `editor_client.py:569`, `sam3_client.py:460`, `qwen_service.py:217` and `219`, `images_edit_qualification.py:1485`, `1498` and `2169`, `flux2_private_http.py:1368`. | A peer sends deep JSON. | Bounded decode of `response.content` after the size cap. | Mock transport with deep JSON; the parser stub is never called. |
| C7 | Parsing inside libraries: openai SDK, google-genai, Starlette/uvicorn. | Counted as guarded. | LIBRARY-INTERNAL with the byte cap named; never reported as covered. | Allowlist rows. |
| C8 (R) | YAML: `config.py:5800`, `host_service_set.py:154`, `vlm_diagnostic.py:1761`, `wp8_contracts.py:808`, `wp8_evaluation.py:1107`, `evaluation_cases.py:361`, `b3_cluster_smoke.py:739`. Flow nesting 2,000 raises `RecursionError`. | The JSON scanner misreads YAML quoting, comments and block nesting. | Never use the JSON scanner on YAML. Either declare YAML out of scope, or add a separate composer depth guard. | YAML allowlist entry, or a separate YAML test. |
| C9 | The guard and the parser read the artifact separately: `require(store.read_artifact(x)); json.loads(store.read_artifact(x))`. | TOCTOU: the guard checks different bytes. | One call takes one object for both scan and parse. | AST test: no bare parser next to a separate guard. |

## 3. Error mapping and state

| ID | Input / state | Wrong result | Invariant | Test |
|---|---|---|---|---|
| E1 | `correction_jobs.py:1432-1433` catches only `UnicodeDecodeError` and `JSONDecodeError`, then returns `None`. | Widening the clause to `ValueError` makes `_composite_link` return `None`. `record_candidate` then skips the composite binding checks (`:1503`) and records a candidate whose report was refused: fail-open. | Depth refusal raises `CorrectionJobConflictError` or `CorrectionJobStoreError`. | A deep final report makes `record_candidate` raise; no row is inserted. |
| E2 | `knowledge_import._is_valid_json` (`:445-466`) returns `False`, which classifies the content as `text/plain`. Family limit 128 (`:36`). | Changing to 64 silently reclassifies depth 65-128 documents, changing stored identity and hashes. | Keep 128, or make the change intentional and tested. | Depth 100 JSON keeps its classification. |
| E3 (R) | `RecursionError` and the module errors are all `RuntimeError` subclasses. | Wrapping a stored refusal in `CorrectionRuntimeError` gives 409 "conflict" at `correction_jobs_api.py:758`, `891`, `927`, and clients retry forever. | Stored-integrity refusal uses the route's existing integrity path (for example `candidate_coordinator.py:700-701`, COMPOSITE_EVIDENCE_UNBOUND). Admission uses the route's existing 422. Never a 500. | HTTP test per family: `execute` returns 422 `reviewed_execution_invalid` (`correction_api.py:461`); submission returns 422 `correction_submission_invalid` (`correction_jobs_api.py:662`); a deep stored artifact returns the route's existing code. |
| E4 | Order of checks. | Scanning before the size cap; depth before a hash check changes the tamper error. | Size cap, then hash or identity, then depth, then parse. | Oversized deep input gets the size error. |
| E5 | Payload echo. | `JSONDecodeError.doc` and `UnicodeDecodeError.object` carry the payload. | Constant guard message; HTTP codes only; logs never print exception arguments or `doc`. | `caplog` and the body contain no payload sentinel. |
| E6 | Partial state. | A deep record at line N commits N-1 records; a deep submission writes the store first. | Guard every unit before the first write. | Deep last record leaves zero rows and zero artifacts. |
| E7 | Framework-parsed endpoints. | 400 "error parsing the body" while hand-parsed siblings return 422. | One decided status, tested. | Per-endpoint status test. |

## 4. Performance and DoS

| ID | Input / state | Wrong result | Invariant | Test |
|---|---|---|---|---|
| D1 (R) | Large bodies through a pure-Python scan: a 16 MB string scans in 0.544 s against 0.017 s for `json.loads`; a flat 2 MiB array scans in 0.082 s. The VLM gateway `max_request_bytes` can be up to 1 GiB (`config.py:709`) with base64 images. | The event loop stalls and throughput collapses. | Fast path: if the count of `[` plus `{` is at most the maximum, skip the scan. On bytes this is a sound bound for every JSON encoding. The slow path runs at C speed (regex or `find` loop) and is property-equal to the reference scanner. Scan after the byte cap, and move very large bodies off the event loop. | Equivalence property; a labelled performance test. |
| D2 | Megabytes of `[` inside a string. | Defeats the fast path. | Slow path O(n) time, O(1) extra memory. | Timing on a 2 MiB adversarial string. |
| D3 | `stream.read(MAX + 1)` at `gemini_reference_smoke.py:1269`, `1573`, `2003`. | A truncated deep prefix recurses. | Length check first, then the guard. | Deep input of MAX + 1 bytes is refused. |
| D4 | Decoding bytes to `str`. | Memory grows 2-4 times. | Scan UTF-8 bytes directly; decode only UTF-16/32. | Encoding equivalence property. |

## 5. Policy

| ID | Input / state | Wrong result | Invariant | Test |
|---|---|---|---|---|
| P1 | Admission limit equal to the stored limit. | A request admitted at 64 is stored inside a wrapper that adds k levels and can never be re-read; the job is stuck. | A separate `MAX_REQUEST_JSON_DEPTH` no greater than `MAX_STORED_JSON_DEPTH` minus the deepest wrapping. Real data peaks at 9: 4,212 evidence files under `runs/` (max 9) and 64 model metadata files (max 7). | Round trip at the admission limit on every read-back path. |
| P2 | Existing family limits: Linux frame 2 (`linux_process_ownership.py:34`); WP8 64, checked after parsing (`wp8_contracts.py:104`); knowledge import 128; prompt nesting 32, up to 256 (`prompts.py:160`); VLM schema depth 2-64, measured from the schema root at body depth 4 (`config.py:720`, `vlm_gateway.py:530`). | A single limit silently changes them. A body limit of 64 makes schema depths 62-64 unreachable and changes `json_schema_too_deep` into `invalid_request`. | One scanner with named limits per family. Gateway body limit ≥ maximum schema depth + 3, or a cross-field validator. | `max_json_schema_depth=64` with a depth-64 schema is accepted with the expected code. |
| P3 | New constants. | Unclassified literal. | Classified as `protocol-bound` or `safety-bound` with a reason; no user setting unless it is a deployment choice. | Audit table. |
| P4 | GENERATED, REPARSE or PROJECTED sites (`qwen21_qualification.py:3029`, `images_edit_served_evidence.py:695` and `932`, `editor_safetensors.py:149`). | The source may itself be unbounded; `json.dumps` also recurses. | Allowed only when the source was bounded upstream; the allowlist entry names that source. | Allowlist schema requires an `upstream` field. |
| P5 | The guard lives in `prompts.py`, which imports pydantic. | Stdlib-only modules (Linux guardian, worker protocols) gain heavy imports and cycle risk; function-local imports such as `reviewed_placement.py:278` already hint at a cycle. | Move the guard to a leaf, stdlib-only module. | Import-closure test. |

## 6. Regression risk

| ID | Input / state | Wrong result | Invariant | Test |
|---|---|---|---|---|
| R1 | Hash-scoped files: `correction_api`, `correction_jobs`, `correction_jobs_api`, `correction_runtime`, `candidate_coordinator`, `prompts` and others (`flux2_private_http.py:183-282`, `gemini_reference_smoke.py:174-320`, `images_edit_served_evidence.py:190-283`, `qwen21_qualification.py:269-362`). The scope-list modules also contain NONE sites. | The new guard module is missing from a binding scope. | Add it to every scope that includes a caller. | `tests/unit/test_evidence_hash_scopes.py`, including the closure test at `:308`; list every changed scoped file in the handoff. |
| R2 | Historic evidence loaders (Gemini reference evidence, Qwen and FLUX bindings). | Old reports stop loading. | Every existing artifact (depth ≤ 9) still decodes. | Real-depth fixture per loader. |
| R3 | Changed error class (trailing data now reports depth instead of `JSONDecodeError`). | Existing tests or clients see a different error. | The mapped code is unchanged. | Existing tests of each touched module. |
| R4 | Hypothesis cost: about 30 families × 4 encodings × depths up to 600. | Slow CI profile. | Bounded examples per family; the derandomized `ci` profile. | Report runtime per test module. |

## Brief issues raised

1. The inventory is stale and incomplete: 131 occurrences now against 129, moved line numbers, and the selector misses C1 and C8. Regenerate it at the base commit.
2. `b3_cluster_smoke.py` has four deferred sites, not two: `:1547`, `:2362`, `.json()` at `:1160`, and YAML at `:739`. `:2127` is GENERATED.
3. "One shared guard" conflicts with the per-family limits (P2).
4. "Existing typed error class" does not exist where malformed JSON maps to `None` or `False` (E1, E2).
5. Patching only `json.loads` (`test_ci_failure_invariants.py:203`) does not cover jiter, `raw_decode` or `.json()`.
6. "Configuration impact: None" does not hold for the VLM gateway if a body guard is added (P2).
7. `require_stored_json_depth` as it is fails on `str` and `memoryview` (S1), and it sits in a module that imports pydantic (P5).
8. YAML is not mentioned (C8).
