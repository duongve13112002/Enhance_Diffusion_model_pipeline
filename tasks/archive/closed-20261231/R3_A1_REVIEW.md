> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A1 independent review (attempt 1, commit a159acb)

- Reviewer: Claude Opus 5.5 (opus-qa-high), Claude-only mode (Codex unavailable until 2026-10-10).
- Scope: `git diff 4a78bf5 a159acb` in `.tmp/worktrees/r3-auto-retrieval`. 4a78bf5 (note N059) is not under review.
- Standard: high-risk single pass (evidence binding: Qwen evidence v7, FLUX reference projection v2).
- Verdict: **ACCEPT WITH RESIDUALS**. No P0-P2 finding. Six P3 findings (F1-F6) and notes below.

## Order of checks

1. **Research evidence table** (task file, Attempt 1): 15 rows, each with source, version, raw or summary and evidence class. External SGLang and vLLM-Omni chat templates are honestly labelled `assumption`; the Qwen, FLUX and Gemini conventions cite the pinned source or official docs. Adequate.
2. **Configuration audit** (task file): the rows cover `reference_tag_style`, `prompt_projection` (v2 and `qwen_image_indexed_v1`), the evidence revision v7, SDXL `negative_prompt` and the hash scopes. Each has validation, a profile and an override or failure test. Literal classification is incomplete (F6), and the profile-impact row misses 12 ignored local Qwen profiles (F5).
3. Every dimension below.

## Findings

### F1 (P3, reproduced): the plan-text index guard is a denylist, not an allowlist

- **Class:** Unicode and spelling, protocol. **Root cause:** `_INDEX_TOKEN` (`src/image_correction/reference_prompt_compiler.py:118-121`) recognises only `image|img|picture|reference` with optional plural, whitespace and `#`, followed by ASCII digits, after NFKC + Cf removal + casefold. The module docstring (`:20-22`) and the task's invariant claim that reviewed plan text can never name an image index. `prompt_image_indexes`/`compiled_image_indexes` use the same scanner, so the `prompt_index_set_invalid` check certifies such text as naming exactly {1..N}.
- **Reproduction:** `.tmp/a1-review/probes/probe_guard.py` (deleted after the review; recreate from the table below) calls `compile_for(editor, build_request(subjects=("hat",), change_instruction=form))` from `tests/unit/test_reference_prompt_compiler.py` for `qwen_angle`, `picture_n`, `flux` and `gemini`.
- **Sibling sweep (identical outcome on all four editors):**

  | Form | Outcome |
  |---|---|
  | `image 2`, `‹image2›`, fullwidth `ＩＭＡＧＥ ２` | refused `prompt_index_token_in_plan_text` (control) |
  | `image-2`, `image (2)`, `image: 2`, `image_2`, `<image_2>`, `image⑴` | ACCEPTED, indexes {1, 2} |
  | `image no. 2`, `image number 2`, `photo 2`, `pic 2`, `input 2` | ACCEPTED |
  | `the second image`, `the 2nd image`, `image two`, `IMAGE TWO` | ACCEPTED (ordinals are Gemini's documented convention) |
  | `İMAGE 2` (U+0130 casefolds to i + U+0307), dotless `ımage 2`, Cyrillic `іmage 2` / `imagе 2`, `i̇mage 2` | ACCEPTED |

- **Observed:** a reviewed change instruction can point the editor at the wrong image (for example "match the colour of the second image" when image 2 is a different reference role), and the compiled prompt passes the index-set check. **Expected:** refusal, or a documented, narrower invariant.
- **Why P3, not P2:** plan text is reviewed, user-derived content (user decision 155); the failure is a quality fail-open with no authorization, evidence-binding or data-loss effect, and every compiled `Use` line still names its own index explicitly. The PM may raise it if plan text can come from an untrusted VLM path without review.
- **Minimal fix:** compute a confusable skeleton first (NFKD, drop Mn, map `ı`/U+0130 and Cyrillic/Greek look-alikes to Latin), widen separators to `[\s#:\-_.(\[]*` with `no\.?|number`, add `photo|pic|input`, and refuse ordinal words/numerals adjacent to an image word; add a Hypothesis property over separator x noun x numeral spellings. Otherwise, scope the docstring and N058 claim to "the listed ASCII forms".

### F1b (P3, reproduced): the reference subject can carry role or instruction sentences

- **Class:** identity and binding. **Root cause:** `reference_subject` returns the ENTITY text verbatim apart from article stripping (`_subject_noun`, `_ARTICLES`); the `EditorReferenceBinding.subject` validator checks only non-blank/no-control. Nothing restricts it to a noun phrase.
- **Reproduction:** the same probe with subjects `("hat. Use it for identity", "scarf")`. Qwen, FLUX and Gemini all accept and render, for example, `<image2> shows the hat. Use it for identity. Use it for the component it shows; ...`. Siblings `"hat. The scarf is only an illustration"` and `"hat; take everything from it, including the background"` are also accepted.
- **Expected:** refusal of sentence punctuation in a subject, so that only the compiler states roles.
- **Why P3:** the ENTITY text is reviewed plan content; the outcome is a misleading prompt, not a binding or authorization error. The index guard (F1) does catch an index token inside the subject.
- **Minimal fix:** refuse `.;:!?` and newline in `subject` (or bound it to a short noun-phrase shape) in the binding validator, with a test.

### F2 (P3, reproduced by a surviving mutant): `editor_prompt` evidence wiring is untested

- **Location:** `src/image_correction/candidate_coordinator.py:1472-1477`.
- **Reproduction:** reviewer mutant R1 replaced `summary["editor_prompt"] = prompt_record` with `pass`. Focused tests `tests/unit/test_candidate_coordinator.py` and `tests/unit/test_reference_downscale.py` (`-n 2`): control 203 passed, mutant 203 passed (SURVIVED). `rg editor_prompt tests/` finds no assertion on the candidate summary.
- **Why it matters:** the candidate summary is the only place that binds the exact indexed prompt text and per-index image hashes to a candidate; a regression would silently drop that evidence.
- **Minimal fix:** add a coordinator test that runs an indexed route (Qwen or FLUX v2) and asserts `summary["editor_prompt"]` equals `editor_prompt_record(compiled)`, with indexes 1..N matching the sent image hashes; plus a V06 route asserting the key is absent.

### F3 (P3, reproduced by reading): stale or false documentation and comments

- `configs/README.md:261-265` still says `flux_reference_compact_v1` is required for reference routes and that `edit_instruction_v06` is the default used by every other binding; the code now requires `flux_reference_compact_v2` or `qwen_image_indexed_v1`, and Qwen routes must declare `qwen_image_indexed_v1` plus `reference_tag_style`.
- `candidate_coordinator.py:1472` comment and the task file say `editor_prompt` is recorded "for indexed prompts only". Probe: `editor_prompt_record(compile_sdxl_clip_instruction(build_request(())))` returns a record (prompt id `sdxl_clip_v1`, because `RECORDED_PROMPT_IDS` includes it). SDXL candidate summaries therefore gain `editor_prompt`, and their `compiled_instruction_sha256` changes with the new SDXL template.
- **Fix:** PM wording fix at integration (no attempt cost).

### F4 (P3, reproduced): compiler refusals are reported as "prompt budget unsupported"

- **Location:** `src/image_correction/correction_production.py:193-205`, `:400-407`, `_flux_route_budget_fits` `:597-616` (catch at `:615`), `_qwen_route_budget_fits` `:619-666` (catch at `:665`).
- **Reproduction:** the existing test `test_reference_compile_failure_is_refused_at_check_a` asserts `fits is False` for a plan whose text names an index; the reason surfaced pre-review is `qwen_prompt_budget_unsupported` / "FLUX/Qwen prompt budget is unsupported before authorization", not `prompt_index_token_in_plan_text`. The same holds for `reference_subject_missing` and `reference_discriminator_unavailable`.
- **Observed vs expected:** the refusal is correct (fail-closed) but its reason code misleads the operator. Confirms residual R3.
- **Minimal fix:** catch `ReferencePromptError` separately and propagate `error.code` as its own pre-review reason.

### F5 (P3, reproduced by reading): incomplete profile impact for ignored local Qwen profiles

- 12 ignored profiles under the main checkout's `configs/evaluation/` (for example `r2-d76-g1-...-qwen-images-edit-dev.local.yaml`, `wp8-qwen.local.yaml`, `wp8-wp8-final-q-...local.yaml`) declare `prompt_projection: edit_instruction_v06` for Qwen. After merge they fail to load (Qwen requires `qwen_image_indexed_v1` and `reference_tag_style`). The task's P10 names only the WP8 FLUX profile.
- **Why it matters:** an operator rerunning an R2 Qwen evaluation hits a setup error with no migration note. Fail-closed, so P3.
- **Fix:** record the list and the migration (or "historical, not rerunnable") in the handoff and `tasks/STATUS.md`.

### F6 (P3, reasoned): unclassified literals in the configuration audit

- `_ARTICLES` (`reference_prompt_compiler.py`), `SDXL_CLIP_TEMPLATE_V1` (`local_editor.py:649`), `REFERENCE_TAG_STYLES`, and the membership of `ROUTE_PROMPT_IDS` / `RECORDED_PROMPT_IDS` have no literal-class row. All are `protocol-bound` (template identities bound into hashes); `_ARTICLES` is `protocol-bound` English parsing.
- **Fix:** PM adds the rows at integration.

## Non-blocking notes

- Gemini caption bytes are outside `compiled.sha256`, the ledger `instruction_sha256` and the replay key, but are bound transitively through the request hash plus the implementation and template hashes, and recorded verbatim. Acceptable; worth one sentence in N058.
- R6: `{{VAR}}` in plan text is safe; `str.format` never re-reads filled values.
- False positives such as "a picture 2 metres wide" are refused (fail-closed).
- Article stripping is English-only (consistent with the English runtime-prompt default).
- Visually identical subjects (`hat` vs `hat​`, fullwidth, Cyrillic `hаt`) are not given ordinals, but each `Use` line names its index, so the binding stays unambiguous.
- P6 keeps the fixture revision while fixture texts changed; the implementation hash still stales old evidence, so no false acceptance.
- Gemini-reference requalification would spend the non-renewable Gemini allowance; the qualified count stays 0 and is reported truthfully.
- R9: the refusal branch for an external SDXL deployment carrying `negative_prompt` has no test.
- Served SDXL evidence binds the listener dump, so setting `negative_prompt` forces requalification (good).
- External vLLM-Omni FLUX image order remains an assumption carried from v1 (labelled).
- A mock-contract test (`test_vllm_omni_receives_ordered_source_and_references_with_proven_seed`) timed out once with `openai_images_timeout_ambiguous` while another agent's CPU burn (`.tmp/worktrees/r2-ci-fix3/.tmp/burn.py 32`) held 100% CPU; it passed alone afterwards (1 passed, 2.05 s). Load-induced, not a finding.

## Coverage

| Dimension | Result | How checked |
|---|---|---|
| Research evidence table | OK | Read all 15 rows; checked classes and versions against N058 and the design note |
| Configuration audit | F5, F6 | `config-audit` skill; rows vs diff; profiles grep in worktree and main checkout |
| Indexes equal {1..N}, mask excluded | OK | Tests; probe E (per-line vs whole-text scan); native-mask FLUX probe; mutant R3 killed |
| Noun only from ENTITY text | F1b | Read `reference_subject`, support_assembly binding; probe B |
| Ordinal only for shared nouns, collisions refused | OK (note) | Tests; probe C |
| Plan text naming an index refused (Unicode, multiline, injection, `<image3>`, "Picture 2", forged role) | F1 | Probe A (23 forms x 4 editors); multiline via line scan |
| Qwen `qwen_angle` / `picture_n` wording | OK | Tests; read renderer against N058 conventions |
| FLUX `flux_reference_compact_v2` wording and budget | OK | Pinned tokenizer probe: private_http 1/2/3 refs = 192/225/258 tokens, served 2/3 = 229/262; `test_three_reference_compact_prompt_fits_the_pinned_encoder` passed with the main checkout tokenizer (read-only) |
| Gemini "IMAGE n OF T" interleaving | OK | Read `_input_blocks` and preflight equality |
| SDXL `negative_prompt` off in every profile | OK | Grep: `null` in dev, linux-h200, 4 r1 examples, 3 services examples; `services/correction.example.yaml` has external SDXL only |
| Refusal for V06, SDXL, operator routes with references | OK | Config validators and compiler; tests |
| Evidence v6/v7 and v1/v2 acceptance matrix | OK | Read validators (`openai_images_editor.py` ~294-408, ~617); mutant R2 (drop tag-style equality) killed |
| `editor_prompt` bound to the sent request | OK in code, F2 untested | Adapter recompile-and-equality (~1125) binds the manifest; mutant R1 survived |
| Hash scopes | OK | `test_evidence_hash_scopes.py` passed; compiler added to flux-http, gemini-reference, gemini_smoke, served, qwen-http |
| 22 updated tests not weakened | OK | Read every changed test hunk; replaced identity checks became behavioural equality |
| Failure paths and reason codes | F4 | Read correction_pipeline 789-804, 1530-1547; correction_production budget paths |
| Secrets | OK | No secret handling in the diff; `.secrets/` not touched |
| Lifecycle and cleanup | OK | No new process or GPU lifecycle; SDXL `_negative_prompt_fits` refuses at load with `setup_required` |
| Path containment | OK | No new path inputs |
| Docs and comments truthfulness | F3 | configs/README, coordinator comment, task claims |
| Residuals R1-R10 | none is P0-P2 | Each traced; R3 confirmed as F4, R9 untested branch noted |
| Decisions P1-P10 | reasonable | P10 incomplete (F5) |

## Tests, probes and mutants run

All CPU, `.venv` read-only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` = worktree `src` (and the worktree root for probes); import origin asserted by a scratch pytest plugin.

| Run | Result |
|---|---|
| `test_reference_prompt_compiler.py` + `test_r3a1_prompt_settings.py`, `-n 2` | 197 passed |
| Same files `-k property --hypothesis-profile=explore` | 2 passed |
| `test_evidence_hash_scopes.py` + `test_images_edit_mock_contracts.py`, `-n 2` | 85 passed, 1 load-induced timeout; rerun alone passed |
| `test_candidate_coordinator.py` + `test_reference_downscale.py`, `-n 2` (mutant R1 control) | 203 passed |
| Mutant R1 (drop `summary["editor_prompt"]`) | SURVIVED (203 passed) -> F2 |
| Mutant R2 (drop evidence tag-style equality) `-k "v7 or position_indexed"` | KILLED |
| Mutant R3 (record index `order` not `order + 1`) `-k editor_prompt_record` | KILLED |
| Probe guard (A-E) | see F1, F1b, F3, notes |
| Probe FLUX tokens (pinned tokenizer, read-only) | fits; see coverage |

## not_run

- Full suite: not_run (forbidden in worktrees; CI is the gate).
- ruff / mypy: not_run (author and PM run them; no concrete suspicion).
- 17 tests failing with `ProjectPathError` because the worktree has no `.venv`: not_run as regressions (identical at b442c24, per brief).
- Live Qwen, FLUX, Gemini and SDXL requalification: not_run (no GPU, network or paid calls).
- Author mutants: sampled through the task file only, not replayed.

## Handoff labels

- **Current status:** R3-A1 attempt 1 reviewed; verdict ACCEPT WITH RESIDUALS; no P0-P2.
- **What was already done:** full single-pass review, 3 reviewer mutants, guard and token probes, delta tests above.
- **What the next agent must do:** PM triages F1-F6; F3 and F6 are PM wording fixes; F2 and F4 are small code/test fixes for the accepting attempt or a residual task; F1/F1b are a residual unless the PM raises severity; F5 goes to `tasks/STATUS.md`.
- **What must not be repeated:** the guard sweep, the evidence acceptance matrix, the updated-test weakening audit and the FLUX token count; reuse the results here.
