> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 review 2 (independent, Claude-only mode)

- **Reviewer:** Claude Code, Opus 5.5 (`claude-opus-5-5`), reviewer 2 of 2, agent review under user delegation. Reviewer 1's file was not read.
- **Candidate:** worktree `.tmp/worktrees/r3-a3`, branch `r3-a3-20261007`, commit `8cfd721` against `6eb159b` (45 files, +8308/-18).
- **Emphasis (PM):** an adversarial view of the network client and of prompt safety, with every other dimension covered once.
- **Verdict:** **FAIL, one blocking finding (F1, P2)**. F2-F5 are P3 and do not block. The client, the cloud boundary, I5 byte binding, the off-mode seam and lifecycle held under every probe I ran.

## Findings

### F1 (P2, reproduced): the I3 plan-text check is a denylist, so plan text can still name an image next to automatic references

- **Class:** Unicode and spelling; identity and binding.
- **Location:** `src/image_correction/auto_reference_safety.py:123-284` (`_TOKEN`, `_IMAGE_NOUNS`, `_NUMBER_WORDS`, `text_names_image`), used by `auto_references.py:296` and `:365` (`plan_names_image`, then `prompt_names_image`).
- **Root cause:**
  - The invariant is stated as an allowlist (task file I3; criterion 11 says "names an image by any form ... never mis-bound"). For plan text, though, it is implemented as a denylist:
    - nine English image nouns;
    - ASCII `[0-9]` digit runs;
    - number words up to twenty and Roman numerals up to `x`;
    - a two-token window.
  - Any other noun, language, numeral system or separator passes.
  - The A1 compiler guard (`reference_prompt_compiler.py:118-121`) is narrower still, so neither layer refuses these forms.
  - Named limit L4 says "other languages rely on the letters-only subject rule". That rule applies only to the subject, never to `change_instruction`, requirement, preservation or region text, so the stated limit is false for exactly the texts I3 must cover.
- **Reproduction:**
  1. `.tmp/a3-review2/probes/probe_compile.py` (deleted after the review; recreate from this text). It calls `compile_for(editor, build_request(subjects=("hat", "scarf"), change_instruction=form))` from `tests/unit/test_reference_prompt_compiler.py` for `qwen_angle`, `picture_n`, `flux` and `gemini`, and also calls `text_names_image(form)`.
  2. Run it with the canonical `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1` and `PYTHONPATH=<worktree>/src;<worktree>/tests/unit`. The import origin was asserted in the probe.
- **Observed:** on all 4 editors, I3 returns False and the A1 compiler compiles a two-reference prompt that contains the form verbatim:
  - `Replace the hat with the one shown in attachment 3`
  - `Give the hat the colour from the second upload`
  - `Thay mu bang mu trong ảnh 3` (Vietnamese, the user's language)
  - `Use the hat from imagen 3`

  For example: `1. Replace the hat with the one shown in attachment 3 For: ...`. Image 3 is the scarf reference, while the compiler's `Use` clause binds the hat to image 2.
- **Sibling sweep:** `probe_safety.py` ran 70 forms through `text_names_image` and A1 `prompt_image_indexes`:
  - **Controls:** the A1 23-form sweep is all refused by I3.
  - **Pass both checks:**
    - other nouns: `attachment 2`, `the second attachment`, `upload 2`, `the second upload`, `frame 2`, `panel 2`, `shot 2`, `view 2`, `file 2`, `exhibit 2`, `snapshot 2`, `render 2`, `sample 2`;
    - other languages: `ảnh 2`, `hình 2`, `hình ảnh thứ hai`, `imagen 2`, `Bild 2`, `画像2`, `изображение 2`, `foto 2`, `immagine 2`;
    - numerals outside the lists: `image Ⅻ`, `image xii`, `image thirty`;
    - separator and markup forms: `i m a g e 2`, `im-age 2`, `image<br>2`, `image&nbsp;2`, `<img src=2>`.
  - **Refused only by A1:** `image ٢` and `image २`. I3's skeleton is ASCII-digit only, so A1 refuses the whole route compile instead of I3 producing text-only with a recorded reason. This is fail-closed, and A1 also refuses the text-only compile, so it has no A3-specific wrong outcome. It is the same class.
  - **Subject:** `subject_is_safe` refuses punctuation, so F1b is closed for punctuation, but it accepts `imagen` and any letters-only phrase.
  - **Transfer text:** `transfer_text_is_safe` accepts `colour, see attachment 2` and `pattern from upload 2`, which are curator-controlled.
- **Observed versus expected:** these texts are sent to the editor beside automatic references, with a valid index set. Expected: under criterion 11 the reference edit is refused (text-only, `prompt_names_image`, capped) whenever plan text can name an image.
- **Why it matters:**
  - Criterion 11 is the A3 closure of A1 F1. The A1 triage kept F1 at P3 because no automatic path existed; A3 now sends retrieved references automatically.
  - The concrete wrong result is an editor request whose text points the hat edit at the scarf image. The 2B identity judge is the only remaining guard against a wrong PASSED result.
  - Plan text is reviewed before execution, and the identity judgement usually catches a wrong identity. If the PM applies the A1 precedent, this may be triaged down to P3; I keep P2 because the stated invariant and limit L4 are false.
- **Minimal fix:**
  - Make the plan-text rule a true allowlist in auto mode. When any text that reaches the prompt contains a numeral token, refuse the reference edit (text-only, `prompt_names_image`, capped). A numeral token is any Unicode `Nd`/`Nl`/`No` run (or `unicodedata.digit`/`numeric`), an ordinal word or suffix, a number word or a Roman-numeral token, whatever noun is nearby.
  - Leave reference words as they are.
  - This over-approximates in the same way L4 already accepts (`two cats` becomes text-only plus a cap).
  - Correct the L4 and D8 wording.
  - Extend the Hypothesis property to random nouns crossed with Unicode numerals and with other scripts.

### F2 (P3, reproduced): cancellation of a stalled transfer waits for the whole read timeout

- **Class:** concurrency and lifecycle.
- **Location:** `auto_reference_client.py:290-300` and `:336-343`. `cancelled()` is polled only between chunks. `correction_gate.py` `_run_auto_references` waits for the thread through `wait_non_abandonable_task`.
- **Reproduction:** `probe_client_net.py`, mode `stall`. A real loopback `ThreadingHTTPServer` sends 200 headers and then no body. The settings are `read_timeout_seconds=3.0` and `total_deadline_seconds=30`, and the cancel flag is set at 0.2 s.
- **Observed:** `cancelled` after 3.14 s, which is the read timeout. With the example profile (30 s), or up to the schema maximum of 600 s, a job cancellation stays unacknowledged that long, and the connection stays open after cancel. The `drip` mode, where bytes keep arriving, cancels in 0.77 s, as designed.
- **Expected:** cancellation aborts the transfer promptly (criterion 14, ATK-CON-04 "mid-transfer"), or the bound is documented.
- **Why P3:** the delay is bounded by `read_timeout_seconds` and the total deadline, and nothing leaks once the read returns.
- **Fix:** close the active `httpx` response from a cancel watcher (an `Event` wait plus `response.close()`), or document `read_timeout_seconds` as the cancellation bound and pin it with a test.

### F3 (P3, reproduced by mutant): the D17 audit-reference disjunct is untested, and the execution side does not back it up

- **Class:** identity and binding (explicit references against automatic ones).
- **Location:**
  - `correction_gate.py`, the `_run_auto_references` argument `explicit_references=bool(request.explicit_reference_ids or invocation.audit.reference_images)`;
  - `auto_reference_execution.py:80-86`, which refuses only an id or image-key overlap with reviewed references, not their presence.
- **Reproduction:** reviewer mutant MR1 changed that argument to `bool(request.explicit_reference_ids)`. It was run on copied source with `-o pythonpath=<copy>` and the parent and child origin assertion, with the focused tests `test_auto_reference_stage.py` and `test_correction_gate.py` at `-n 2`. The control passed 48 of 48, and the mutant also passed 48 of 48, so it **survived**.
- **Why it matters:**
  - D2 says "an auto overlay never mixes with client-bundle references". That rests on this one planning-time expression, and execution would append automatic bindings beside reviewed client references.
  - The CLI and evaluation invocations (`cli.py:1458`, `sprint4_evaluation.py:844`) are where `audit.reference_images` can be set.
- **Fix:**
  - Add a stage or gate test with audit reference images and no explicit ids.
  - In `prepare_auto_reference_support`, refuse (integrity error) when `support.evidence.reference_bindings` is non-empty and the overlay sends any automatic reference.

### F4 (P3, reasoned): automatic audit and identity Qwen replies are bound only by digest; the raw bytes are never stored

- **Class:** evidence binding.
- **Location:**
  - `auto_reference_audit.py:98-122` (`qwen_inline_judge`);
  - `visual_composition.py:328-357` (`complete_inline` skips the `self._record(...)` call that `_execute` makes, and on `QwenClientError` it records no raw responses);
  - `auto_reference_stage.py:201-203`;
  - `auto_references.py:668-670`.
- **Code path:** `request_inline_completion` returns an `OwnedRawResponse`. Only `raw.content` and `raw.sha256` are kept. The verdicts and `*_response_sha256s` go into the evidence, but no artifact holds the reply, unlike the existing audit (`raw_response_artifacts`) and the visual verifier (`VisualEvidenceStore`).
- **Why it matters:**
  - The recorded digests cannot be re-verified.
  - A failed or unparseable Qwen reply, which makes a verdict `unsupported` or `unknown`, leaves no evidence (AGENTS section 10: "Keep the failed Qwen evidence").
- **Fix:** register each reply (and the raw responses on error) in the visual evidence store or as job artifacts, keyed by the recorded digest.

### F5 (P3, reproduced): configuration accepts port 0, and the audit table's literal class disagrees with the code

- **Configuration:** `validate_knowledge_client_url("http://127.0.0.1:0", ...)` returns a canonical value (`probe_url.py`). Retrieval then always fails as a transport error, which is capped, never silent. Fix: refuse port 0 at load.
- **Wording:** the task file's audit table classes the 16 KiB error-body bound as protocol-bound, while `auto_reference_client.py:66` says safety-bound. The PM can fix this at integration.

## Non-blocking notes

- **N1:** A server-chosen error code that matches `^[a-z][a-z0-9_]{0,63}$` is persisted verbatim as `retrieval_failure`. In the `error_echo_key` probe, a server put a key-derived string there. The server already holds the key, so this is not a credential leak, but the evidence vocabulary is server-controlled. Suggestion: map codes to a closed set and keep `knowledge_http_<status>` otherwise.
- **N2:** If the error body of a non-retryable status (403 or 422) times out while being read, the client retries it as a transport timeout. This is bounded.
- **N3:** `blob_raster_mismatch` compares sorted dimensions, so a swapped width and height is accepted. The digest still binds the bytes.
- **N4:** Curator transfer text may carry clauses through commas and parentheses. This is curator-controlled, and the brief allows it.
- **N5:** Stored `auto_reference_image` artifacts outlive `rights.expires_at` in the job store. **PM question:** do the rights terms require a purge?
- **N6:** The identity call is checked against the deadline before each call, but its duration is bounded only by the Qwen request timeout.

## Verified (no finding)

- **Client: HTTPS off loopback.**
  - `probe_url.py` ran 35 URLs. Only IP-literal loopback may use HTTP: `127.0.0.0/8`, `[::1]`, `[::ffff:7f00:1]` and `[::1%25lo]` all resolve to loopback.
  - Refused: `localhost`, `localhost.`, `127.1`, the decimal, hex and octal forms, `127.0.0.1.`, `0.0.0.0`, `[::]`, `nip.io`, fullwidth digits, the ideographic full stop, userinfo, `@` and `\@` tricks, path, query, fragment, missing port and `file:`.
  - Non-canonical forms fail the profile's canonical check.
- **Client: streaming bounds.**
  - A chunked flood with no Content-Length (about 128 MiB offered) gave `response_too_large` after 0.16 s, at most one 64 KiB read past the limit.
  - A 64 MiB gzip bomb with `Content-Encoding: gzip` gave `response_encoding_refused` before any decode.
  - An oversized Content-Length was refused before reading, and a longer blob was refused at its frozen size.
- **Client: redirects.** 302 and 307 to a second loopback server gave `redirect_refused`, with no request reaching the target.
- **Client: retries and deadline.**
  - Hang: 2 attempts, `deadline_exceeded` at 1.22 s against a 1.2 s deadline.
  - Drip: 1.67 s against 1.5 s, which is within one chunk.
  - 503 then 200: one retry.
  - 409 gives `idempotency_conflict` and 410 gives `bundle_expired`, both with no retry.
  - The Bearer header was present on every request.
  - The dummy key never appeared in `str`, `repr`, `__dict__`, `__cause__`, `__context__` or the formatted traceback in any mode.
- **Client: digests before use.** The blob digest and header are checked before the raster decode, and before any blob is kept. The bundle self-hash, request binding and keyword set are checked before any blob GET. A mismatch fails the whole retrieval.
- **Client: connections and disk.** No partial blob ever reaches disk: the bytes stay in memory until the whole stage result is persisted.
- **Cloud boundary (criterion 9):**
  - `route_uses_cloud_boundary` makes Gemini always `third_party`, and the OpenAI Images boundary is binary.
  - A cloud route drops the whole set (`dropped_cloud_destination`). Identity judgement goes only to Qwen (`visual_pipeline_verifier_from_settings`). I found no other blob path to Gemini.
  - Mutant MR2 (`cloud_route=False`) was killed.
  - Rights horizon: `now + remaining deadline`. A bundle or entry that expires at or before the horizon is dropped.
  - Mutant MR3 (an unsent reference not capped) was killed.
- **I5 binding and off mode:**
  - The registry rereads the bundle and blobs and rechecks the digest, member set, media type, job and ledger.
  - The review bundle validator rebinds the evidence to the ENTITY ids and the reviewed edits.
  - Off mode: no registry read, the field is excluded from dumps, and the stored authorization refuses an overlay.
  - `config_sha256` changes between `auto` and `off`, so a stale authorization is refused.
- **Concurrency:**
  - The audit judge leases per call from the auditor's factory, and identity uses the verification lease, so no lease is held during HTTP.
  - The stage thread is non-abandonable on cancel.
- **Prompt safety otherwise held:**
  - Indexes come only from the compiler.
  - Role phrases come from code.
  - The subject is letters only.
  - The A1 23-form sweep is refused.
- **Hypothesis `explore` profile** on the safety, keyword and allocation tests: 155 passed.

## Coverage

| Dimension | Checked how | Result |
|---|---|---|
| Correctness against criteria 1-14 | Code read of all 8 new modules and 12 wired modules; the A3 tests; 3 mutants | F1 (criterion 11), F3 (D17) |
| Client network edge cases | Real loopback-socket probe, 15 modes; URL probe, 35 forms | F2, F5, N1-N3 |
| Secrets | Key-leak scan of the error chain and traceback; repr; logging review (none in the client) | Clean |
| Cloud boundary and rights | Code path; MR2 and MR3 killed | Clean |
| Prompt safety | 70-form sweep through both guards; compile probe on 4 editors; explore profile | F1 |
| Evidence binding | Registry, material, review bundle and record validators; candidate summary key | F4 |
| Concurrency and lifecycle | Gate thread ownership; leases; client close; disk writes | F2 |
| Configuration audit | Profiles (10 of 10 declare `off`); validators; the commented client example; literal classes | F5 |
| Research evidence table | 7 rows, sources and classes present; Q1 slot arithmetic and Q3 httpx semantics checked against code | Adequate |
| Hash scope | `test_evidence_hash_scopes` passed 63 of 63 | Adequate; requalification is owed at the R3 merge |
| Tests | 332 A3 tests passed; the ATK table; MR1 survived | F3 |
| Docs | Docs are deferred to acceptance; L4 wording is wrong | F1 |

## Decisions and limits I consider unsafe as written

- **D8 / L4:** the false claim about other languages (F1).
- **D17:** a single untested expression with no execution-side guard (F3).
- **D10 / D12:** no raw-reply retention (F4). The decision itself is fine; the evidence is incomplete.
- **Not unsafe:** D1-D7, D9, D11, D13-D16, D18-D20, L1-L3, L5 and L6 are fail-closed.

## Tests and probes run

- **A3 test files:** `run_tests.ps1 -n 2` on the nine A3 test files: 332 passed (unit).
- **Explore profile:** `--hypothesis-profile=explore` on `test_auto_reference_safety.py`, `test_auto_reference_keywords.py` and `test_auto_references.py`: 155 passed.
- **Hash scopes:** `test_evidence_hash_scopes.py`: 63 passed. The reviewer origin test, rerun with its expected root, passed.
- **Mutants:**

  | Mutant | Control | Result |
  |---|---|---|
  | MR1 (D17 disjunct) | 48 of 48 passed | **survived** |
  | MR2 (cloud route) | 35 of 35 passed | killed |
  | MR3 (unsent cap) | 70 of 70 passed | killed |

- **Probes:** `probe_client_net.py` (loopback sockets, dummy key), `probe_url.py`, `probe_safety.py`, `probe_compile.py`.
- **not_run:**
  - the full suite (by rule);
  - the related existing suites, reused from the author's hash-identical run;
  - ruff, flake8 and mypy (no concrete suspicion);
  - live knowledge, Qwen, editors and GPU;
  - CI.
