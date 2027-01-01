# R3 LMF-1 harness and the measured token fit (T-LANG-MODEL-FIRST part 4, decisions 563, 576-578)

Documentation release: 2026-11-06. Verification status: harness and scorer `offline-tested` (labelled doubles, no paid call except the one smoke call recorded in the task file); tokenizer `proven on 29 texts against a CPU llama-server`; the 27B tokenizer `unproven`.

## Harness

`scripts/lmf1_experiment.py` runs and records, `scripts/lmf1_scoring.py` scores T1-T8. Profile: `configs/evaluation/lmf1-experiment.example.yaml` (schema `lmf1-experiment-profile/1`; every pin, cap, seed, arm size and threshold is a profile value). Runtime: base `configs/evaluation/r3-gen-8gb.example.yaml` plus `configs/overlays/haiku-planner-lmf1.example.yaml` (Haiku 5.5 sole planner, `language_fields.mode: required`, own ledger `call-ledger-lmf1.sqlite3`, cap 150, `sdk_max_retries 0`). The harness refuses a runtime that departs from the profile (`check_runtime`), any pin mismatch and a manifest whose `status` is not `frozen`.

- Counter: the overlay's Claude call ledger file; a unit is never started past 150, past the stage limit (`--max-calls`, also enforced on provider calls by the recorder so a strict repair cannot cross it) or after 3 consecutive failures. Serial by design (reserve-before-call races are impossible).
- Arms: `h_real` (the production planner path, one call per prompt, the accepted reply is the completion whose digest the SUCCEEDED attempt names), enhancer rewrites (E, planned by the same call), `h_batch` (field-level answers, 6 prompts per call), `h_merged` (merged template, fixture concepts), `h_stab` (T8, only on a later go).
- Report: `runs/lmf1/lmf1-report.json`, `kind: lmf1-report`, accepted by `language_fields.verify_authority_entries` only when `passed`, not `report_only` and for the same identity. `passed` needs every gated threshold measured (`complete`) and met; an arm that did not run is `met: null`, never a pass.
- Scorer oracle test findings (production facts): the segmenter makes `2.` its own segment, so an image item must be anchored on the segment holding the image quote; a cue repeated inside one segment is refused `quote_ambiguous` (review).

## Measured token fit

Decision 637 (2026-11-09) adds independently agreed `count.noun_quote` gold fields to dev and
heldout, with exact unique NFC binding, four widened primary excerpts, and unchanged count
values/verdict labels. The historical offline baseline was regenerated and the three LMF
example profiles re-pinned; heldout has gained a field. Construction input and live stamps
remain unchanged. Baseline construction output loses four pre-existing duplicate results;
its480 unique results are identical. Details, hashes and CPU verification are in the
[application report](../../tasks/archive/closed-20261231/R3_LABELS_637_TASK.md).

`scripts/gguf_token_counter.py` rebuilds the Qwen3.5 byte-level BPE from the 2B GGUF metadata (`tokenizer.ggml.pre = qwen35`, vocab 248 320, 247 587 merges, the pre-tokenizer regex of `llama-vocab.cpp`, whole-word vocabulary lookup before merges), offline. Proof: canonical `llama-server.exe` b10883, CPU only (`-ngl 0`, `CUDA_VISIBLE_DEVICES=-1`), loopback, no projector; `POST /tokenize` against the counter on 20 LMF-1 rows (mixed scripts) and the three probe prompts with their rendered V23 system and user texts: 29 of 29 identical id lists. The V23 prompt is 1 120 system tokens; the worst of the probes and the 84 frozen prompts is 2 429 tokens (system + user), against 6 144 tokens of input room in the committed 14 336-token slot (8 192 output tokens): slack 3 715. The byte bound (-2 890) overstated the use about 3.7 times. Profiles with the 2B file (14 of 15) therefore fit `required`; `configs/linux-h200.yaml` (27B) has no local tokenizer and keeps the byte bound (does not fit by it; unproven by tokens). No profile key was added: nothing in production reads a token count, the test keys the counter by the profile's existing `vision.gguf_sha256`.

Part 6 update (run 3): the planner prompt is V24 (one sentence more than V23: a number or position that only names a reference image is not a count), 5 254 system bytes, 1 166 system tokens, worst probe prompt 2 826 tokens, margin 3 318 tokens in the committed 2B slot (GGUF counter, offline). The local `required` schema converts with the pinned llama `json_schema_to_grammar.py` (106 rules) only after `LANGUAGE_TAG_PATTERN` dropped its `(?:` group (the old pattern failed with `Unsupported pattern syntax "?"`). Run 3 uses `configs/evaluation/lmf3-experiment.example.yaml` (schema `/3`, no effort arm, cap 150, repair budget 25). Verification status: counts measured offline; the pinned test file was not re-run in this part (slot cap).
