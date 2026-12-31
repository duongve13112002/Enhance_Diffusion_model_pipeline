> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-REQUEST-V2 B1-B4 review (fresh reviewer, Opus 5.5 `claude-opus-5-5`; effort not stated to me)

Scope: `7b029f23` against `081f339b` (B1+B2 `cb5a9d86`, B3+B4 `7b029f23`); read-only apart from this file. R-258, R-260; decision 355 Phase A, F-13. Gemini reviews B3-B4 separately.

## Step 0 (read-only role: written here, then continued)

- **Unknowns:** whether the multipart part binding, the digest and resume verification fail closed on every variant the brief lists; whether purge covers `request_image` on every terminal write; whether the depth-inventory fixture change is honest.
- **Questions:** none blocking (Q5 reference cap is open by design and is not a finding).
- **Plan:** read the B3/B4 diff and its callers (`_read_multipart`, `image_headers`, store `add_artifact`/`read_artifact`/`finalize`/`_schedule_purge`, `_restore_run`); run the changed test files once through the limiter; 3 reviewer mutants on part binding order, resume refusal naming and stored ordinals; small probes; confirm or refute Gemini's three P3s.
- **Finish line:** this file with findings, Gemini status, coverage table and verdict; scratch deleted.

## Evidence

| Check | Command / input | Result |
|---|---|---|
| Import origin | `.venv` python, `PYTHONPATH=<worktree>/src` | `<worktree>/src/image_correction/__init__.py` |
| Changed tests once | `test_slot.py -- .venv python -m pytest -q -n 2 -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=<worktree>/.tmp/r3-review/reqv2/bt` on `test_generation_request_images.py`, `test_generation_request_v2.py`, `test_generation_jobs.py`, `test_json_depth.py`, `test_generation_resume_pipeline.py`, `test_generation_resume_documents.py`, `test_generation_jobs_api.py`, `test_generation_http_client.py`, `test_generation_registry.py`, `test_gemini_generator.py`, `test_generation_pipeline_gemini.py`, `test_generation_pipeline_runtime.py`, `test_r3_e2e_generation_http.py`, `test_config_key_effect.py` | `1225 passed, 1 warning in 171.46s` (warning: starlette/anyio deprecation, unrelated) |
| Reviewer mutants (scratch copy of `src` only, import origin asserted inside the copy, `-x -n 2`, `test_generation_request_images.py`) | control | exit 0, `63 passed` |
| | R1 `request_images()` returns references before the input image | killed (1 failed) |
| | R2 `_restore_request_images` no longer translates `GenerationJobStoreError` to `resume_request_image_unavailable` | killed (1 failed) |
| | R3 `_store_request` stores images under reversed ordinals | killed (1 failed) |
| Probe `probe_headers.py` (through the limiter) | two-frame MPO (Pillow `save_all`), declared `image/jpeg`; Content-Disposition parameter variants | see P3-1, P3-2 |
| Ruff / mypy | not_run: author ran them once on the same bytes (decision 111); no concrete suspicion | — |

## Findings

No P0, P1 or P2. All findings are P3 (nonblocking).

### P3-1 A two-frame MPO JPEG is refused as `request_image_invalid`, not `request_image_not_single_frame` (reproduced)

- **Where:** `src/image_correction/generation_jobs_api.py:303-314` (`request_image_parts` reads the header before the frame check); `src/image_correction/image_headers.py:189-195` (no `MPO` entry, so the header read raises "media type is unsupported").
- **Input:** `Image.save(format="MPO", save_all=True, append_images=[second])`, declared `image/jpeg`, sent as `input_image`.
- **Observed:** Pillow opens it as `MPO` with 2 frames; `read_encoded_image_header` raises `ValueError("image media type is unsupported")`, so the route answers 422 `request_image_invalid`. `require_single_frame_image` alone would name it `ImageFrameError`.
- **Expected:** 422 `request_image_not_single_frame` (AC-18 names animated or multi-frame inputs). Fail closed either way; only the reason name differs.
- **Minimal fix:** in `request_image_parts`, run `require_single_frame_image` before the media-type mapping, or map the `MPO` format to `ImageFrameError` in the header reader. Add an `mpo-two-frames` row to `REFUSALS`.
- **Bug class:** refusal-name precedence between two checks. **Siblings:** correction route `validate_encoded_image_header` users get the same `ValueError` (no frame name there, so no change); APNG/WebP animation rows are named correctly (tests pass).

### P3-2 A duplicate Content-Disposition parameter is resolved last-wins (reproduced at the parser)

- **Where:** `src/image_correction/correction_api.py:555-569` (`parse_options_header` result; the check is `set(parameters) == {name, filename}`).
- **Input:** `Content-Disposition: form-data; name="input_image"; name="user_reference-0"; filename="x"`.
- **Observed:** `python_multipart.parse_options_header` returns `{name: user_reference-0, filename: x}` (dict, last wins); the part is admitted as `user_reference-0`. `name*=` is ignored by the library (plain key authoritative), and an upper-case `NAME` is lower-cased.
- **Expected:** an ambiguous part identity is refused (`generation_multipart_invalid`). No wrong result today: this server is the only parser of the body and every part is bound to its declaration by digest and media type, so a smuggled name cannot substitute content.
- **Minimal fix:** refuse a Content-Disposition whose raw parameter segments repeat a key (count `name`/`filename` segments before `parse_options_header`), in the shared `_read_multipart` so both routes get it.
- **Bug class:** parser differential on header parameters. **Siblings:** the correction route shares the reader (same behaviour); duplicate part headers are already refused (`on_header_end`), duplicate part names are refused (`name in payloads`).

### P3-3 `docs/generation-pipeline.md:107` still says service-info reports `generation-jobs/1` (reasoned)

- The code reports `generation-jobs/2` (`generation_entry.py`, B1). Docs are planned once at acceptance (B5); this line must change in that pass, together with the multipart submit and the `request_image` kind. Not a code defect.

### P3-4 Admitted request image bytes live in `_Run.request_images` for the whole job (reasoned; not reachable now)

- `generation_pipeline.py:1333` keeps the bytes in memory for each open job. With consumers enabled, memory is about (open jobs) x (max_parts - 1) x `max_image_bytes`, with no named budget. The production gate (`SUPPORTED_REQUEST_FIELDS`) refuses images, so nothing reaches this today. For the consumer tasks (P1/P5): add a budget or read from the store under `resume` (under `fail` the bytes have to stay in memory).

### P3-5 The HTTP client writes the declared media type into the part header unvalidated (reasoned)

- `generation_http_client.py:742-750`: a non-ASCII `media_type` raises a raw `UnicodeEncodeError` instead of a named `GenerationPipelineError`. A value with CR/LF changes the caller's own request headers, and the server refuses it (`max_header_count=2`, media type outside `REQUEST_IMAGE_MEDIA_TYPES`). Caller-owned input, no server impact. Fix: check each declared media type against `REQUEST_IMAGE_MEDIA_TYPES` in `_encode_multipart` and refuse it by name.

Open by design (not a finding): the resolver has no reference-count cap yet (Q5/B6). The transport admits at most `max_parts - 1` images.

## Gemini B1+B2 review (`reqv2-b12-rev-g.md`): status

| Item | Status | Note |
|---|---|---|
| G-1 Hypothesis `submissions` strategy omits `aspect_ratio` | **confirmed, P3**, still true at `7b029f23` (`tests/unit/test_generation_request_v2.py:534-546`) | aspect paths are covered by deterministic tests (AC-21, AC-32) and B2 mutants M1/M7 were killed; adding a `one_of(aspect, size, neither)` draw is a cheap fix |
| G-2 `_IMAGE_FIELDS` allows `label: str` on a stored `input_image` | **confirmed, P3** | fails closed twice: re-resolution refuses `input_image_invalid` (`_image_refusal(label_limit=None)`), which becomes `resume_request_unavailable`, and the row digest would not match a tampered document anyway. The wire model forbids the key (`GenerationRequestImage` has `extra="forbid"`). Only the refusal site differs |
| G-3 Non-object JSON body is 422, not 400 | **confirmed, not a defect** | `generation_jobs_api.py:245-252`: the contract pre-check applies to object bodies only, and a non-object body is a structural 422. Same in the multipart `metadata` part |

## Depth-inventory fixture (`tests/fixtures/r3_depth_inventory.json`): honest

The three row changes match the code at `7b029f23` and none widens anything:
- The Gemini `_one_call` call text now carries `aspect_ratio` (`gemini_generator.py:571-572`). Class and reason are unchanged.
- `_json_body` became `_parse_json` (B3 split). Same bound (`max_metadata_bytes`, which is also the `_read_multipart` metadata bound) and same class.
- A new `decode_request` row (`generation_resume.py:130`, added in B1 and missed there). It is a second `loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH)` over the same store-re-hashed bytes, used only to name a retired schema. `BOUNDED` is accurate.

No row was removed, and no class or bound was loosened. `test_json_depth.py` passed in the run above.

## Coverage

| Dimension | Result |
|---|---|
| Field accepted but not consumed | clean: `text_check`, `input_image`, `user_references` are refused by name in production (`SUPPORTED_REQUEST_FIELDS`); `test_the_production_gate_refuses_images_before_any_header_is_read` |
| Consumed but not digested | clean: image bytes are bound by declared sha256 (`bind_request_images`); the part media type must equal the digested declaration; labels are digested raw |
| Changeable after admission | clean: frozen dataclasses, `tuple[bytes, ...]`, `type(data) is bytes` (no bytearray/memoryview) |
| Digest collisions (key order, None/absent, order, duplicates, lookalikes, fullwidth) | clean (B1 tests plus Gemini review); explicit `null` and absent wire values are the same request by design; ASCII patterns plus `fullmatch`; `user_reference-<i>` decoded as ASCII, canonical index (12 refused names incl. Arabic-Indic digit) |
| Multipart: undeclared / duplicate / missing / reordered parts | clean: set equality to the declarations, duplicates refused while reading, reordered parts bound by name (AC-08), swapped bytes fail the digest |
| Part name case / Unicode variants | clean (case-sensitive fullmatch, ASCII decode); P3-2 duplicate parameter |
| Header vs sniffed media type | clean: both checked; P3-1 MPO naming |
| Bombs, animated frames | clean: Pillow bomb gives `ImagePixelBoundError` (413) at open, the listener `max_image_pixels` is checked from the header, APNG/WebP structure walks; P3-1 |
| Boundary collisions | clean: client redraws while the bare boundary occurs in any part (stricter than the CRLF delimiter); server boundary grammar unchanged |
| Refusals before any image header is read | clean: auth, then body bounds, then contract, then `validate_submission`, then headers (`asyncio.to_thread`) |
| Memory bounds while streaming | clean: per-part and total bounds while streaming (`MultipartLimitError` gives 413); P3-4 for future consumers |
| Resume rebuilds the admitted submission | clean: document + row digest equality, then per-ordinal artifact sha256 + media type; tampered, missing, rebound and media-type cases tested; R2/R3 mutants killed |
| Purge on every terminal path | clean: `request_image` is in `PURGED_KINDS`; every terminal write (`finalize`, `_recover_one`, `claim_resume`) calls `_schedule_purge`; images are stored before the runner starts, so no image row can appear after a terminal write; nothing is stored under `fail` (tested) |
| Geometry bypasses (bounds, measured-pixel rule, allowlist) | clean: explicit size goes through `normalize_generation` and `size_exceeds_measured_capacity`; aspect only from the profile table or the Gemini allowlist; load-time checks |
| Decision 315 | clean: no single-value Literal or source cap on a deployment choice in B3/B4; part-name index digits are a parser bound, counts come from `max_parts`; `MAX_ARTIFACT_BYTES` predates this change |
| Config-effect allowlist | clean: B1-B4 only remove the stale `GeneratorBatchSettings.status` exemption (status is read at admission); `test_config_key_effect.py` passed |
| Hypothesis oracles | clean: the B3 part-binding property builds its expected names and bytes independently of the implementation; G-1 confirmed for the B1 property |
| Security / secrets | clean: no secret access, no logging of bytes or labels (store failures log the type only) |
| Docs | P3-3 (B5 pass) |

## Verdict

**ACCEPT** (B1-B4). No P0-P2 finding. P3-1, P3-2, P3-5 and G-1 are cheap fixes the implementer may batch into B5. P3-3 is due in the B5 docs pass. P3-4 belongs to the consumer tasks.

Scratch `.tmp/r3-review/reqv2/` (mutant and probe scripts, basetemp) deleted after the run.
