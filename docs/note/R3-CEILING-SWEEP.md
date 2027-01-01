# R3-CEILING-SWEEP: source ceilings become profile values (decision 315 / N088)

Evidence for the sweep that removed `le`/`lt` ceilings from user and deployment choices (CLAUDE.md section 5). Task file with the inventory, counts and audit rows: [tasks/archive/closed-20261231/R3_CEILING_SWEEP_TASK.md](../../tasks/archive/closed-20261231/R3_CEILING_SWEEP_TASK.md). Three commits: C-A floats and wait sinks, C-B integers and readers, C-C wire constants, pins, docs.

## Rule applied

- A user or deployment choice keeps its floor (`ge`/`gt`), loses its ceiling, and a missing value stays refused. Today's value stays in every committed profile, so no profile digest moves.
- A limit stays in source only with a mechanism: protocol-bound (wire format, platform call width, versioned contract), artifact-bound (pinned model or one-shot loop), safety-bound. The mechanism is written next to the constant.
- Removing a ceiling must not open an overflow, so each runtime sink caps at the platform limit (below) and the profile value stays unclamped.

## Platform limits measured (Windows 11, CPython 3.12.10; Ubuntu CI is the Linux verifier)

| Sink | Observed | Source cap |
|---|---|---|
| `Event.wait`, `Queue.get`, `Thread.join`, `Lock.acquire`, `time.sleep` | `OverflowError` above `threading.TIMEOUT_MAX` (4,294,967 s) | `wait_limits.WAIT_PLATFORM_MAX_SECONDS` |
| `socket.settimeout` | `OverflowError` at 4,294,967 s (C timeval) | same (the minimum of both) |
| SQLite `PRAGMA busy_timeout` | above 2^31 - 1 ms reads back 0, so the busy handler stops waiting | `milliseconds_to_seconds`, `bounded_int32` |
| `datetime` arithmetic | `now +/- offset` leaves the year 1..9999 range | `bounded_offset` (about 1002 years, valid for clock years 1003 to 8997) |
| `float(10**400)`, `monotonic() + 10**400` | `OverflowError` | `bounded_wait` and `Fraction` at the use site |
| `read(n)` on a buffered reader | preallocates `n` (`MemoryError`/`OverflowError`) | `safe_artifact_io.read_at_most` (1 MiB chunks) |
| `limit + 1` bound into SQLite | `OverflowError` at 2^63 | `SQLITE_COUNT_LIMIT_MAX = 2**62` |
| `islice(it, stop)`, `ZipExtFile.read(n)` with `limit + 1` | `ValueError` / `OverflowError` above `sys.maxsize` (measured, fix round 2) | `wait_limits.bounded_ssize` |
| `torch.set_num_threads(n)` | `OverflowError` for a Python int beyond C `int` | `wait_limits.bounded_int32`. Decision 681 adds [OCR load-time refusal](R3-ocr-readers.md#runtime-layout) before the shared native conversion. |
| wait-style float fields (DINO and OCR batch windows and timeouts, OCR lease timeout) | `inf` and NaN refused (R3-CONFIG-CLEANUP A3: `allow_inf_nan=False` on every timeout-like float; an infinite timeout is a hang) | a finite value above the platform limit is capped by `bounded_wait`; "no limit" is `None` where the field allows it |
| worker frame `!I` length prefix | 32-bit unsigned | `UINT32_MAX` (editor and SAM protocols); the OCR wire keeps the same `2**32 - 1` literal because it is stdlib-only (reader venvs hold no package), pinned by a test |
| worker frame read | a declared size of up to 4 GiB must not become one `read(n)` allocation | all three protocols read in 1 MiB chunks (OCR fixed in fix round 1) |

## Decisions of this commit (C-C)

- **Wire constants stay protocol-bound with the mechanism written next to them** (PM answer to Q2): `MAX_REFERENCES` (editor schema 0.1), `SamQuery.max_candidates` 128 (so `SAM_COUNT_MAX` = 127), knowledge-v1 page size and record parsers, `KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS`. The profile follows the wire bound, never the reverse.
- **Made configurable:** `MAX_EDITS_PER_EDITOR_REQUEST` (no wire field limits the edit count; the route set size cap is a collection cap, Sweep-2) and `PIN_MIN_LENGTH_CEILING`, whose upper end is now the vault's own parser bound `PIN_MAX_CHARS` (128; a longer minimum could never be satisfied). `pin_max_attempts` stays safety-bound.
- **One-shot retry and repair caps stay artifact-bound** (Q3); each comment names the code that runs exactly one repair. Counts that drive a generic loop are configurable.
- **`placement_semantic_guard.supported_languages`** is a unique list of language codes checked against `configs/languages/keyword_gate.json` whenever the profile loader configured the language data root (a bare constructor call without the root checks only the code shape). Profile value stays `[en]`. The English script allowlist of the clause checklist is a separate safety-bound gate.
- Residuals: the SDXL setup error names the failure class; the listener digest comment says what holds.

## R3-CONFIG-CLEANUP A4 (decisions 315, 457, 462; R-265)

- **Scope widened and inventoried.** Besides the `le=` caps ([inventory](../../tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md), 294 rows, 0 configurable) the AST scanner `tests/support/bound_scan.py` covers `lt=` in the runtime source, `le=`/`lt=` in `scripts/` and numeric `Field(default=N)`: 56 retained rows, each with a class and a reason ([inventory](../../tasks/R3_CONFIG_CLEANUP_BOUND_SCOPE.md)); a new bound or numeric default without a row fails `test_bound_scope_ratchet.py`.
- **Dropped in A4:** the count-reseed `max_rounds`, the concept-selection `max_reason_characters`, `reference_send.max_pixels` (FLUX.2 generators are held to `FLUX_REFERENCE_MAX_PIXELS` by a pipeline validator), the Gemini token figures, the phase caps, worker slot evidence, every `scripts/r3_e2e` count, size, retry and rate cap (and the hard-wired 60 and 20 ledger ceilings of the reference reviewer, now `review.max_ledger_*`), and the dead source defaults of the planner service block, `SamRequest.timeout_seconds` and the technical-verifier pixel threshold.
- **Sinks capped for the dropped caps:** `collect_references` back-off exponent (`MAX_BACKOFF_EXPONENT`, float overflow at `2.0 ** 1024`) and `generate_count_sets` waits (`wait_limits.bounded_wait`).
- **Finiteness sweep (A3 review P3):** `test_service_bounds_table.py` walks all 817 pydantic models of the package, container elements included, under each model's own config. It found 123 float fields that accepted `inf`/`nan` (timeouts, deadlines, scales, budgets, scores) and 25 that accepted a bool; all are fixed by `allow_inf_nan=False` in the model config or `StrictFloat`, except seven models whose `mode="before"` validator already refuses both (listed in the test, validator run by a test). The name regex test stays as the table of timeout rows.
- **`max_seed_draws`** is a synchronous loop that returns on the first free start; it runs to its full count only when every draw collides, then the round stops `seed_range_exhausted` (no model call). A very large value blocks the event loop of the serving process for that many draws (documented in `configs/README.md`).
- **Not decided here (flag to the PM):** `CorrectionPolicy.max_extra_vlm_calls` defaults to 1 as a request-contract default; a deployment cap of 0 refuses a default request. `ReviewConfig.model_id` is a single-value `Literal["claude-haiku-5-5"]` pin in `scripts/` (outside the `le`/`lt` scope).

## Verification status

Source and CPU tests only (focused files through `test_slot`); no live GPU or Linux run. Mutants and the Configuration audit rows are in the task file. Open items: R3-CEILING-SWEEP-2 (collection and length caps, raised floors, untied hand-written validator ceilings).

### Runtime configuration collection bounds (C13 slice 1, R-261)

Managed and external Images Edit extension lists derive their size limit from the form-field vocabulary. Knowledge import media types and embedding modalities and image media types derive theirs from the corresponding protocol vocabularies. Existing validators enforce uniqueness, membership and required values. The bounds apply while parsing the collection. The focused profile test checks a different valid ordering or subset, plus refusal of missing, invalid and oversized values. Installed Pydantic 2.13.5 declares `Field(max_length=...)` as a constraint on iterable inputs. See [profile schema](../../src/image_correction/config.py) and [profile test](../../tests/unit/test_runtime_config_protocol_collections.py).

### Correction HTTP origin (C13 slice 2, R-261)

The required correction client `url` follows the canonical origin validator and HTTPX parser. The profile loader bounds the YAML bytes. Remote origins still require HTTPS, explicit approval, and a credential. The offline test covers parser admission past the former field width and refusal for deletion of the field, a missing opt-in, and an origin with a path. See [client schema](../../src/image_correction/correction_http_client.py) and [profile test](../../tests/unit/test_correction_http_origin_profile.py).

### Profile limits and replay (C13/C25 slice 3, decision 889)

[Profile declarations](../../configs/README.md#explicit-settings-in-every-profile-r-255-r3-explicit-config) cover the vision temperature, SDXL negative prompt and placement proposal limits. Existing effective values preserve the old settings hashes and canonical proposal bytes. A proposal authored with a different configured limit carries that limit in its hashed record, and replay checks it against the trusted store budget. The C13 forwarding registry records the required profile producer and observed call operand separately from the source-cap ceiling. C25 audit retrieval notes can mention credentials in any language. The typed review gate requires review and the text grants no execution authority. See the [sampling tests](../../tests/unit/test_decision889_sampling_limits.py), [proposal tests](../../tests/unit/test_decision889_placement_limit.py), and [audit tests](../../tests/unit/test_audit_plan.py).

The stopped-evidence reader has a separate required service setting. CPU replay verifies refusal at the historical setting and admission of the same 1.5 MiB record with a 2 MiB override. The proposal budget remains 1 MiB in both cases. [Replay test](../../tests/unit/test_decision889_placement_limit.py)

SDXL qualification config hashes omit the historical negative-prompt limit and bind any override. Qualification still checks implementation identity separately. The gateway float-table census retires its `temperature` entry after the request validator takes the bound from the selected vision profile. [SDXL digest test](../../tests/unit/test_r3a1_prompt_settings.py) · [Previous gateway table witness](../../tasks/archive/closed-20261231/R3_T93_RATCHET_EVIDENCE_4C-existing-09.md#L123)
