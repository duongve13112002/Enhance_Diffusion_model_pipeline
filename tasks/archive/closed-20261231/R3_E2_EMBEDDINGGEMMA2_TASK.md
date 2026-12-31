> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-E2: EmbeddingGemma 2 as a selectable embedding backend

## Task brief

- **Task name:** R3-E2, the EmbeddingGemma 2 backend, the multimodal OpenAI-compatible `/v1/embeddings` wire, a separate venv, and the download and verification of the pinned snapshot.
- **Responsible role:** AI Engineer and Developer.
- **Task difficulty and assigned model:** Hard. Host Claude Code, Opus 5.5, `.claude/agents/opus-implementer-xhigh.md`. Claude-only ladder, tier 3, attempt 1 of 4.
- **Reasoning effort and reason:** xhigh. This is a new model backend in shared embedding code that the qualified Qwen embedding path and the knowledge service also use.
- **Preloaded skills:** config-audit, handoff-report (from the agent definition).
- **Objective:** Add `google/embeddinggemma-2` as a second embedding family beside Qwen3-Embedding-0.6B, following user decision 160:
  - a separate `.venv-embedding-gemma2`;
  - a download pinned to a revision and verified by hash;
  - text and image only, with video and audio `unsupported`;
  - selectable per profile, with Qwen staying the default in every shipped profile.

  The service wire behaves like vLLM: `/v1/embeddings` with `input` strings and `messages` with `text` and `image_url` parts.
- **Current status:** E1 is complete. Research note `docs/note/N060-embeddinggemma2-integration.md` is the design source; read it before anything else.
- **What was already done:**
  - E1 established the model pin `914f7f89142e33e77833254d9c9b90c3cef7303b` with 14 files totalling 1,525,808,822 bytes and their SHA-256 values (N060 section 2).
  - The first transformers release with the model is 5.19.0 on PyPI (section 3), so no Git pin is needed and decision 161b is not used.
  - E1 also surveyed the vLLM and SGLang wires (section 6) and wrote the E2 design (section 12).
- **Scope and affected files:** N060 section 12.2. The `knowledge_auto_bundles.py` digest is out of scope (see PM decision 5 below).
- **Expected output:**
  - the code, configuration, manifest, requirements file, tests and venv;
  - the verified real snapshot under `models/embeddings/`;
  - a CPU load check of the real snapshot in the new venv;
  - a task-file handoff that follows the template.
- **Acceptance criteria:**
  1. Every profile loads, with `family: qwen3_embedding` on every shipped profile. The Qwen embedding behaviour, its wire and its evidence-bound bytes are unchanged; existing Qwen tests pass unmodified. A test proves that the legacy `input` request yields the same response bytes as before.
  2. Every new configuration field in N060 section 12.3 is validated, appears in an example profile (a new `configs/services/embedding-gemma2.example.yaml`) and has a non-default override test. Gemma rejects `float16`, the modalities `video` and `audio`, prompt names outside the closed set, and an identity mismatch.
  3. The artifact verifier for the 14-file manifest works offline, before any library import. Tests cover a mutated size, a mutated hash, an extra file, a missing file, a symlink and a wrong revision. Download happens only through the existing staged bootstrap and only when the profile allows network access.
  4. The backend does masked mean pooling, then the slice, then float32 L2 renormalisation, then validation of finite values and unit norm, for 128, 256, 512 and 768 dimensions. Prompts are read from the verified `config_sentence_transformers.json` and selected by role. The image role takes no prefix. The audio tower is never built (`audio_config=None`). Images are decoded with Pillow under byte, pixel and media-type bounds.
  5. The server accepts `messages` with `text` and `image_url` parts (`data:` URIs only, PNG, JPEG or WebP) and `encoding_format` `float` or `base64`. These are rejected with documented error codes: `video_url`, `input_audio` or `audio_url`, any unknown part, a non-`data:` URL, malformed base64, an oversized image and mixed text+image input. `/v1/service-info` reports the family, the modalities and the prompt hashes.
  6. Concurrency: image requests get their own batch key. The existing concurrent admission and micro-batching hold for Gemma text and image, tested on CPU with doubles. GPU use stays one worker per device, without sharding.
  7. The in-process managed composition used by the knowledge server refuses the Gemma family with a clear setup error, because Gemma runs only as `embed-serve` from its venv. The knowledge auto-bundle path (A2, when merged) refuses any non-Qwen family until a digest v2 exists (PM decision 5).
  8. The venv `.venv-embedding-gemma2` is created and installed per N060 section 12.4, with TEMP, TMP and the pip cache under the project. `pip check` is clean, and the import origin of `image_correction` is asserted in the new venv. It is git-ignored.
  9. The real snapshot is downloaded into `models/embeddings/embeddinggemma-2-914f7f89142e33e77833254d9c9b90c3cef7303b/` and every file is re-hashed against the manifest; a mismatch stops the task. Then, on CPU in the new venv, the real snapshot loads with `audio_config=None` and no unexpected-key failure. The processor output keys match the forward signature, and one text and one image embedding are finite and unit-norm. A tiny random-config CPU load runs as well. The parity check against sentence-transformers 6.1.0 runs only if it is installed in the new venv as a dev-only package, otherwise it is `not_run`.
  10. Lifecycle: model release follows the Qwen sequence, and close is idempotent. No server, worker or process is left running.
  11. Hypothesis properties cover the message-part and data-URI parsers (they fail closed), MRL output (unit norm and prefix consistency), and the base64 round trip. 3-10 targeted mutants cover pooling, slice order, normalisation, the dtype check, the data-URI check and the family identity check.

### PM decisions on the N060 open questions (PM decision pending user review)

1. **Prompt ownership.** Our server applies the Gemma prompts by role, using the input-kind header. The external client sends raw text plus the header for our own server (a new `backend_extension_policy` value). Client-side formatting is kept only for third-party servers. One owner per path; double prefixing must be impossible and tested.
2. **Text→image index.** E3 is comparison-only. No knowledge index of image vectors is built in E2.
3. **Mixed text+image input** is `unsupported` (`mixed_input_unsupported`) in E2.
4. **Gemma record text.** The baseline is `title: none | text:`, plus one labelled titled arm in E3.
5. **A2 digest.** A2 is accepted and is not reopened. Instead, E2 makes the auto-bundle and threshold path refuse any family other than `qwen3_embedding`, until a digest v2 adds the fields in N060 section 7. That v2 work starts only if the user switches the default after E3. The refusal is fail-closed and reversible.
6. **License.** The download and the evaluation use are approved by decision 160b. The Gemma Prohibited Use Policy acknowledgement is recorded in the manifest notes as "pending user acknowledgement". It is not a PM acceptance on the user's behalf.
7. **H200 driver.** Unknown; Linux and H200 stay `not_run`.
8. **`max_request_bytes`.** The Gemma example profile sets a larger bound sized for base64 images within `max_image_bytes`, and validation ties the two together. The Qwen profiles are unchanged.

### Research required before code

Answered in N060. Re-verify only what E1 left unexecuted (N060 section 14): Auto-class resolution in 5.19.0, the processor output keys, `audio_config=None` loading, and the masked-mean parity. Record each check as a row in `Research evidence`.

### Configuration impact

- **Settings:** N060 section 12.3 lists them: `family`, `model`, `revision`, `dimensions`, `instruction`, `query_prompt_name`, `document_prompt_name`, `dtype`, `attention_implementation`, `max_length_tokens`, `modalities`, `image_max_soft_tokens`, `max_images_per_input`, `max_image_bytes`, `max_image_pixels`, `allowed_image_media_types`, `max_ram_bytes`, `max_vram_bytes_per_worker`, the service `max_request_bytes`, and the external client `backend_extension_policy` and prompt owner. Every existing embedding field needs a Gemma override test.
- **Schema:** `src/image_correction/config.py` (`KnowledgeEmbeddingSettings`, `ManagedEmbeddingSettings`, and the embedding service settings).
- **Profiles:** every shipped profile gains `family: qwen3_embedding` plus the new fields with their Qwen values. `require_explicit_profile` means each field must be present in every profile. There is a new `configs/services/embedding-gemma2.example.yaml`.
- **Artifact:** `configs/artifacts/embeddinggemma-2-914f7f89142e33e77833254d9c9b90c3cef7303b.json`.
- **Environment:** `requirements-embedding-gemma2.txt`, a dev-only parity requirements file, and `.gitignore`.
- **Hash scopes:** if a module in an evidence hash scope changes, `test_evidence_hash_scopes` must stay green and the change is reported for requalification at the R3 merge. Never regenerate existing evidence.

### Constraints and security cautions

- The work happens in this worktree only: `.tmp/worktrees/r3-embedding-gemma2`, branch `r3-embedding-gemma2-20261007`. Tests use the canonical `.venv` read-only, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` set to the worktree `src` and forward slashes in `-o pythonpath=`. Assert the import origin. Use at most 2 pytest workers and never the full suite.
- The new venv is the only approved install target (decision 160a). It lives at the project root as `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv-embedding-gemma2`, beside `.venv`. Never modify `.venv`. Verify cache and temp settings before each pip call.
- The download is approved by 160b: about 1.5 GB, pinned revision only, into `models/embeddings/`. No other model download.
- No GPU work: E3 does the GPU runs later. Never open or list `.secrets/`; tests use dummy keys. Never push. Commit in the worktree with English messages and no Co-Authored-By or attribution trailer.
- Delete your `.tmp` scratch before handoff. Keep the venv and the model.

### What must not be repeated

E1's version archaeology, the wire survey and the remote hash inventory. Re-hash only the local files.

## Completion report

Implementer: Claude Code, Opus 5.5 (`opus-implementer-xhigh`), attempt 1 of 4, 2026-10-07. The PM update of 2026-10-07 (decisions 162a and 162c) is applied: PM decision 6 is replaced by 162a, the A2 refusal of acceptance criterion 7 is dropped by 162c, and the in-process refusal stays.

### Current status

`REVIEWING`, ready for independent review. The work is committed in the worktree on branch `r3-embedding-gemma2-20261007`; nothing is pushed or merged. The PM owns Git delivery, the R3 merge and the hash-scope requalification.

### Work completed, by acceptance criterion

1. **Qwen unchanged.** Every tracked profile declares `family: qwen3_embedding` plus the new keys with their Qwen values, and the Gemma example is the only non-Qwen profile (`test_every_tracked_profile_declares_its_embedding_family`). The existing Qwen tests pass unmodified. `test_legacy_input_wire_is_byte_identical` pins 15 legacy `input` cases (single, query and document batches, every refusal, and the new `messages` and `base64` fields refused on a Qwen service). Their response digests were captured from an export of HEAD `e538fb6` and from the worktree, and all 15 matched. `/v1/service-info` changes additively for both families (schema `0.1` to `0.2`, plus `family`, `modalities`, `encoding_formats` and `identity`). This is required by 162c. Its only in-tree reader (`b3_cluster_smoke`) reads only the `gpu_lease` snapshot, and its tests pass.
2. **Configuration.** Every N060 §12.3 field is in `KnowledgeEmbeddingSettings`, validated by one shared `validate_embedding_family_contract`, and present in `configs/services/embedding-gemma2.example.yaml`. The Configuration audit below has one row per field, with its override test. Gemma rejects `float16`, `video`, `audio`, prompt names outside the closed sets, and any identity mismatch.
3. **Artifacts.** `configs/artifacts/embeddinggemma-2-914f7f89….json` is a 14-file manifest whose SHA-256 is pinned in `embedding_gemma2_artifacts.py`.
   - The offline verifier imports no model library (`test_verification_imports_no_model_library`).
   - It rejects a mutated size or hash, an extra file, a missing file, a symlink, a wrong revision and a manifest that is not the approved one.
   - Download runs only through the staged `ArtifactBootstrapper` under an enabled policy (`test_bootstrap_downloads_only_under_an_enabled_policy`), and `embedding-bootstrap` dispatches per family (`test_embedding_bootstrap_dispatches_to_the_family_manifest`).
4. **Backend** (`embedding_gemma2_backend.py`):
   - **Pooling:** masked mean in float32, then the slice, then float32 L2 renormalisation, then a finite and unit-norm check, for 128, 256, 512 and 768.
   - **Prompts:** read from the verified `config_sentence_transformers.json`. The query role uses the configured query prompt, the document role uses the document prompt, and the image role takes no prefix.
   - **Load:** the config is loaded with `audio_config=None`, plus `vision_config=None` for a text-only profile, and the model is built from that config. The audio tower is therefore never built, and a config that keeps it is refused.
   - **Inputs:** processor outputs outside the forward signature, or outside the per-role key allowlist, fail closed.
   - **Images:** Pillow decodes under byte, pixel (`DecompressionBombWarning` raised as an error) and media-type bounds.
5. **Server wire** (`embedding_server.py`, `embedding_inputs.py`):
   - **Accepted:** `messages` with `text` or `image_url` parts (`data:` PNG, JPEG or WebP only, with a structural signature check), and `encoding_format` `float` or `base64` (little-endian float32).
   - **Refusal codes:** `invalid_request`, `modality_not_supported` (`video_url`, `input_audio`, `audio_url`, any unknown part, a non-`data:` URL), `image_invalid` (malformed base64, a bad signature, a media type outside the configured list), `image_too_large` and `mixed_input_unsupported`.
   - **Qwen:** a Qwen service refuses `messages` and `base64` byte-identically to before.
   - **Service-info:** reports the family, modalities, encoding formats and the 162c identity.
6. **Concurrency.** Images use their own batch key (`image-v1`), separate from the text roles. Concurrent admission and micro-batching of Gemma text and image are tested on CPU with labelled doubles (`test_images_and_text_micro_batch_under_separate_batch_keys`). There is one worker per device and no sharding; worker count must equal the device count.
7. **In-process refusal.** The in-process managed composition used by the knowledge server refuses `embeddinggemma2` (`test_in_process_managed_embedding_refuses_embeddinggemma2`). Gemma is served only by `embed-serve` from its venv: `_require_embedding_environment` checks `sys.prefix`, and the live smoke refuses Gemma before verification. The A2 refusal is not implemented (162c).
8. **Venv.** `.venv-embedding-gemma2` follows N060 §12.4 (versions under Checks). It is git-ignored and excluded in `.dockerignore`, `.flake8` and mypy. `pip check` is clean, and the import origin is asserted on every run.
9. **Real snapshot.** All 14 files were downloaded and re-hashed, and the CPU live loads, the tiny random-config tests and sentence-transformers 6.1.0 parity all ran (see the evidence sections).
10. **Lifecycle.** `close` follows the Qwen release sequence and is idempotent (`test_close_follows_the_qwen_release_sequence`, `test_cleanup_failure_still_shuts_down_the_owned_executor`). A partial load is released (`test_unexpected_model_components_release_the_partial_load`). No server or worker was started outside tests, and no process is left.
11. **Properties and mutants.** Hypothesis properties cover the message-part parser, the data-URI parser (now also over the configured media-type subset), base64 length and the round trip, MRL unit norm and prefix consistency, and the Qwen prefix. Nine targeted mutants ran (see Mutants).

**PM decision 1 (one prompt owner per path).** External knowledge profiles declare `prompt_owner`.
- `client` requires `qwen3_embedding`, an instruction and `backend_extension_policy: forbid`; the call shape is unchanged.
- `server` requires `input_kind_header_v1` and no instruction. The client then sends raw text plus `X-Image-Correction-Input-Kind: query-v1|document-v1`, and our `embed-serve` applies the prompt by role.
- The schema, the runtime record (`ExternalEmbeddingRuntime.__post_init__`) and the adapter each refuse a second owner.
- End-to-end CPU chains (client, then HTTP, then `embed-serve`, then a recording backend) prove that Gemma texts arrive raw with their role, and that the Qwen instruction is applied once and only to queries.

### 162c interface for the A2 digest v2

Field names are exactly those of `EmbeddingPromptIdentity.as_dict()` in `src/image_correction/embedding_families.py`. They appear under `identity` in `/v1/service-info`, and `family` and `modalities` are also repeated at top level.

| Field | Derivation |
|---|---|
| `family` | The profile `knowledge.embedding.family`: `qwen3_embedding` or `embeddinggemma2`. |
| `model`, `revision` | The approved identity of the family (`APPROVED_EMBEDDING_IDENTITIES`). |
| `dtype` | The profile `dtype`, exactly as configured (`bfloat16` or `float32` for Gemma). |
| `max_length_tokens` | The profile `max_length_tokens`. |
| `dimensions` | The profile `dimensions`, the served output width. |
| `modalities` | The profile `modalities` in profile order. Qwen is always `["text"]`. |
| `prompt_template_id` | `qwen3-instruct-envelope-v1` or `embeddinggemma2-prompt-v1`. |
| `query_prompt_sha256` | Qwen: `sha256(utf8("Instruct: " + instruction.strip() + "\nQuery:"))`, the exact prefix `format_qwen_embedding_query` puts before a query; a property test keeps them in lockstep. Gemma: `sha256(utf8(prompts[query_prompt_name]))`, read from the verified `config_sentence_transformers.json`. |
| `document_prompt_sha256` | Qwen: `sha256(b"")`, because documents take no prefix. Gemma: `sha256(utf8(prompts[document_prompt_name]))`. |

- **Gemma values for the example profile:**
  - `SearchQuery` = `task: search result | query: ` gives `0b4b90d5762100122b845ab9906074f49eef17834ddf0e2a254c1d08bf3fa2de`.
  - `Document` = `title: none | text: ` gives `34669e562a148b826653c82ac764045d20825de62a18a609377e3c552ebe8b75`.
- **Tests:** `test_qwen_identity_derivation_is_exact`, `test_gemma_identity_derivation_is_exact`, `test_qwen_prefix_identity_tracks_the_runtime_envelope` and `test_service_info_reports_the_family_modalities_and_prompt_identity`.

### Important changes

| Area | Files |
|---|---|
| **New modules** | `embedding_families.py` (identities, closed sets, family contract, 162c identity); `embedding_gemma2_artifacts.py` (manifest, verifier, bootstrap, prompt and pooling loaders); `embedding_gemma2_backend.py`; `embedding_inputs.py` (message and data-URI parsers, bounded decoder, base64). |
| **Changed modules** | `config.py`, `managed_embeddings.py` (role-aware image path, family fields), `embedding_server.py` (messages, base64, service-info 0.2, family composition), `openai_embeddings.py` (`input_kind_header_v1`), `knowledge_runtime.py`, `knowledge_production.py` (prompt owner), `cli.py` (per-family environment and bootstrap dispatch), `embedding_live_smoke.py` (refuses Gemma). |
| **Hash-scope lists** | `gemini_reference_smoke.py`, `flux2_private_http.py`, `qwen21_qualification.py`, `images_edit_served_evidence.py`, `embedding_live_smoke.py`. |
| **Configuration** | New: `configs/services/embedding-gemma2.example.yaml` and the artifact manifest. Updated with the new keys and Qwen values: the 14 other tracked profiles that carry an embedding block. |
| **Environment** | `requirements-embedding-gemma2.txt`, `requirements-embedding-gemma2-dev.txt` (sentence-transformers 6.1.0 parity oracle and test runner); `test_requirement_pins.py` (a separate environment pins one version within its own include closure); `.gitignore`, `.dockerignore`, `.flake8`, `pyproject.toml` (venv exclusions). |
| **Tests** | 9 new or extended modules: `test_embedding_families`, `_gemma2_artifacts`, `_gemma2_backend`, `_gemma2_config`, `_gemma2_runtime` (new venv only, skips cleanly in `.venv`), `_inputs`, `_role_header`, `_server_gemma2`, `_server_legacy_wire`. |

### Research evidence

| Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|
| N060 (E1), reused | Summary | Pin, file inventory, transformers 5.19.0 as the first release, wire survey and E2 design §12. Not repeated. | Documented and recorded research |
| transformers 5.19.0 installed source (`models/embedding_gemma2`, auto mappings), in `.venv-embedding-gemma2` | Raw read | `model_type` `embedding_gemma2` resolves through Auto classes to `EmbeddingGemma2Config`, `EmbeddingGemma2Model` and `EmbeddingGemma2Processor`. The default config has `audio_config=None`; the snapshot `config.json` declares an audio config, so the override is required. `last_hidden_state` width is `text_config.embedding_dim`. | Code inspection |
| Real snapshot, CPU, float32 and bf16 (`cpu-live-*.json`) | Raw | Loads with `audio_config=None`: `audio_tower` and `embed_audio` are None, there is no unexpected-key failure, and there are 438,760,448 parameters. Processor text keys are `{attention_mask, input_ids}`; image keys are `{attention_mask, image_position_ids, input_ids, pixel_values}`; all are inside the forward signature. `unused_input_names` is `(num_soft_tokens_per_image, num_soft_tokens_per_video)`. | Experiment (CPU live) |
| sentence-transformers 6.1.0 (dev-only) against our pooling, real snapshot | Raw | float32: query max abs diff 1.17e-7, document and image exact, and the same at 512, 256 and 128. bf16: minimum cosine 0.99997 (image), because ST pools in bf16 while we pool in float32. | Experiment (parity) |
| Pinned tokenizer and processor, tiny random config | Raw | An image sample is BOS, BOI, soft tokens, EOI, EOS, so the overhead is 4 (`EMBEDDINGGEMMA2_IMAGE_TOKEN_OVERHEAD`). Padding invariance and Matryoshka prefix consistency hold through the real forward. | Experiment (CPU, tiny config) |
| bf16 parameter bytes from the live load compared with the header constant | Raw | Live load: 877,520,896 bytes. `EMBEDDINGGEMMA2_TEXT_IMAGE_WEIGHT_BYTES` (safetensors header): 877,520,944. The 48-byte difference makes admission slightly conservative. | Experiment |
| openai 3.13.0 `Embeddings.create` and `AsyncEmbeddings.create` | Raw (`inspect.signature`) | `extra_headers` exists on both; the role header uses it. | Code inspection |
| Pillow 12.3.0 `Image.open(formats=...)`, `DecompressionBombWarning` and `DecompressionBombError` | Raw | The decoder restricts the format per media type, raises the bomb warning as an error, and checks pixels before `load()`. | Code inspection and tests |

### Configuration audit

Paths are under `knowledge.embedding` unless stated. Override and failure tests are in `tests/unit/test_embedding_gemma2_config.py` unless stated. `_OVERRIDES` is the 31-case table of `test_every_embedding_field_override_reaches_the_gemma_settings`, and "reject" is `test_gemma_profile_rejects_invalid_family_values` (34 cases).

| Setting | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|
| `family` | `Literal[qwen3_embedding, embeddinggemma2]`; the identity must match the family | Gemma example `embeddinggemma2`; the other 14 tracked profiles `qwen3_embedding` | Tracked-profile test; reject `family` (`gemma`, `qwen3_embedding`); M9 | configurable (closed set) |
| `model`, `revision` | Managed: equal to `approved_identity(family)`. External: model must match the family. | Gemma example pins `914f7f89…` | Reject `model`, `revision`; `test_invalid_family_contracts_fail_closed`; M6 | configurable; the identities are artifact-bound |
| `dimensions` | Gemma in {128, 256, 512, 768}; Qwen bounds unchanged | 768 | `_OVERRIDES` `dimensions_512` and `dimensions_128`; reject 1024 and 300 | configurable |
| `instruction` | Now `str \| None`. Required for managed Qwen and for client-owned prompts; null for Gemma and for server-owned prompts. | Gemma null; Qwen unchanged | Reject "takes no instruction"; `test_external_prompt_ownership_fails_closed` | configurable |
| `query_prompt_name` | Gemma managed: SearchQuery, QuestionAnswering, FactChecking or CodeRetrieval. Otherwise null. | SearchQuery; Qwen null | `_OVERRIDES` (QuestionAnswering, CodeRetrieval); reject (Document, `searchquery`, null) | configurable (closed set) |
| `document_prompt_name` | Gemma managed: `Document` only. Otherwise null. | Document; Qwen null | Reject (SearchQuery, null). A single legal value admits no non-default override. | configurable (closed set of one, PM decision 4) |
| `modalities` | Non-empty, unique, must include text; values from {text, image}; image requires managed Gemma; video and audio rejected | `[text, image]`; Qwen `[text]` | `_OVERRIDES` `text_only`; reject (video, audio, image only, duplicates, text with image bounds) | configurable |
| `image_max_soft_tokens` | In {70, 140, 280, 560, 1120}; plus 4 must fit within `max_length_tokens` | 280; Qwen null | `_OVERRIDES` 1120; reject 100, the 1120/1123 boundary and null | configurable |
| `max_images_per_input` | Must be 1 when images are enabled | 1; Qwen null | Reject 2 | configurable field, fixed by protocol (one image per input, PM decision 3) |
| `max_image_bytes` | 1 to 268,435,456; at most `import_limits.max_asset_bytes`; tied to `max_request_bytes` | 16,777,216 | `_OVERRIDES` 1,048,576; reject 0; `test_image_bounds_cannot_exceed_the_knowledge_import_limits` | configurable |
| `max_image_pixels` | 1 to 67,108,864; at most `import_limits.max_image_pixels` | 16,777,216 | `_OVERRIDES` 1,000,000; reject 67,108,865; import-limit test | configurable |
| `allowed_image_media_types` | Unique subset of PNG, JPEG and WebP, and of the import types | All three; Qwen `[]` | `_OVERRIDES` (PNG only); reject (gif, duplicate, empty); `test_a_supported_encoding_outside_the_configured_types_is_refused`; `test_an_encoding_outside_the_configured_types_never_reaches_the_backend`; M5 | configurable |
| `prompt_owner` | External only: `client` or `server`, with the rules of PM decision 1; null when managed | Gemma example null; `external-knowledge.example.yaml` `client` | `test_external_prompt_ownership_fails_closed` (15 rows); reject managed `server`; `test_external_runtime_*`; M8 | configurable |
| `backend_extension_policy` | Adds `input_kind_header_v1`; must agree with `prompt_owner` | External example `forbid` | `test_config_accepts_the_two_extension_policies`, `test_config_rejects_every_other_extension_policy`, `test_forbid_policy_keeps_the_plain_call_shape_and_refuses_a_role` (M7), `test_header_policy_*` | configurable |
| `dtype` | Gemma: `bfloat16` or `float32` (no float16) | bfloat16 | `_OVERRIDES` float32; reject float16 (M4) | configurable |
| `max_length_tokens` | Gemma at most 8192, and must hold the image tokens | 8192 | `_OVERRIDES` 2048; reject 8193 | configurable |
| `attention_implementation` | Existing validation | sdpa | `_OVERRIDES` eager | configurable |
| `device_ids`, `worker_count` | Unique; workers equal devices; a CPU device needs `gpu_sharing: null` | `[CUDA0]`, 1 | `_OVERRIDES` (two GPUs, cpu); reject (duplicate device, mismatched workers) | configurable |
| `gpu_sharing` (mode, lease timeout) | A CUDA device requires it; the lease timeout must be below the request deadline | host_lease, 30 s | `test_gpu_sharing_override_selects_the_lease_wrapper` (12.5 s reaches the lease manager; CPU skips the wrapper; 60 s rejected) | configurable |
| `snapshot_path`, `cache_path`, `temp_path` | Existing containment validation | Gemma-specific `./models/...`, `./.cache/embeddings-gemma2`, `./.tmp/embeddings-gemma2` | `_OVERRIDES` (all three) | configurable |
| `max_ram_bytes`, `max_vram_bytes_per_worker`, `idle_ram_tolerance_bytes` | Existing bounds; admission uses the per-modality weight bytes | 8 GiB, 3 GiB, 64 MiB | `_OVERRIDES` (all three); `test_admission_uses_the_per_modality_weight_bytes_before_any_load`; `test_text_only_admission_needs_only_the_text_weights` | configurable |
| Existing scalars: `max_batch_inputs`, `max_concurrent_requests`, `max_queue_requests`, `max_input_characters`, `max_total_characters`, `request_timeout_seconds`, `close_timeout_seconds`, `backend_close_timeout_seconds`, `batch_window_seconds`, `idle_timeout_seconds`, `resource_probe_timeout_seconds` | Existing bounds | Gemma example values | `_OVERRIDES`, one case each | configurable |
| `allow_download`, `unload_when_idle` | Existing invariant for managed use: `false` and `true` | false, true | Reject rows (`allow_download: true`, `unload_when_idle: false`) | safety-bound |
| External transport fields (`protocol_revision`, `backend_revision`, `endpoint_route`, `base_url`, `service_api_key_file`, capability evidence, `encoding_format`, `max_response_bytes`, `transport_retries`) | Existing, unchanged; null when managed | External example | `test_external_embed_serve_with_server_owned_gemma_prompts_assembles` (Gemma, 512 dimensions, `backend_revision` override); existing external tests | configurable (unchanged) |
| `embedding_service.max_request_bytes` | At least `base64_encoded_length(max_image_bytes) + 4096` when images are enabled | 33,554,432 (requires at least 22,373,720) | `test_request_body_bound_must_carry_one_maximum_size_image` (exact bound accepted, one less rejected) | configurable |
| `embedding_service.default_input_kind` | Existing `query` or `document`; applies to a headerless legacy `input` | query | `test_default_input_kind_override_selects_the_document_prompt_role` (`test_embedding_role_header.py`) | configurable |
| Environment directory per family (`cli._EMBEDDING_FAMILY_ENVIRONMENTS`) | Resolved under the project root with containment; `sys.prefix` must match | `.venv` (Qwen), `.venv-embedding-gemma2` | `test_embedding_environment_follows_the_configured_family`; `test_embedding_serve_refuses_the_gemma_profile_outside_its_environment` | safety-bound (environment isolation, decision 160a) |

**Retained literals in the changed path:**

| Class | Literals |
|---|---|
| **artifact-bound** | The model and revision identities. `EMBEDDINGGEMMA2_DIMENSIONS`, `_NATIVE_DIMENSIONS` (768), `_MAX_LENGTH_TOKENS` (8192), `_IMAGE_SOFT_TOKENS`, `_IMAGE_TOKEN_OVERHEAD` (4), `_DTYPES`. The prompt-name sets (names only; the strings come from the snapshot). The manifest path, SHA, file set and 1,525,808,822 total bytes. The prompt and pooling filenames. The transformers `5.19.0` and torch `2.14.0` runtime pins. The weight-byte constants. The model type and class names. The text, image and floating processor key sets. |
| **protocol-bound** | `EMBEDDING_IMAGE_MEDIA_TYPES`, the refusal codes, the `data:` and `;base64` markers, the PNG and JPEG signatures, the part and message key sets, `X-Image-Correction-Input-Kind` and the values `query-v1`, `document-v1` and `image-v1`. The service-info schema `0.2`. The error-to-status map. `EMBEDDING_IMAGE_REQUEST_ENVELOPE_BYTES` (4096). The two template ids. `EMBEDDINGGEMMA2_MAX_IMAGES_PER_INPUT` (1). |
| **safety-bound** | `MAX_EMBEDDING_IMAGE_BYTES` and `_PIXELS` (outer parser limits), `_MAX_PROMPT_CHARACTERS` (1024), the unit-norm tolerances (1e-5 and 1e-6, as in Qwen), `audio_config=None` (decision 160c), and the environment directory map. |
| **test-only** | Everything in the new test modules. |
| **defect** | None found. |

The `ManagedEmbeddingSettings` and `ExternalEmbeddingRuntime` defaults (`family` `qwen3_embedding`, `modalities` `("text",)`, the image bounds None, `prompt_owner` `client`) only keep the injected records constructible by the pre-R3-E2 Qwen callers and tests. The profile schema has no defaults, and the assembler passes every value explicitly (`knowledge_runtime.py`).

### Checks

| Check | Command or scope | Result |
|---|---|---|
| Delta tests, main `.venv` (worktree `src`, 2 workers) | New and changed modules plus the existing embedding, knowledge, config, CLI, hash-scope and requirement-pin modules | 1357 passed, 11 skipped (POSIX symlink and Linux-only), 1 failed: `test_cli.py::test_doctor...`, which is environmental (see Problems) |
| After the last test additions | `test_embedding_gemma2_config.py` | 94 passed |
| Service-info consumers | `test_b3_cluster_smoke.py`, `test_embedding_server.py` | 304 passed, 2 skipped (platform) |
| New-venv tests (`.venv-embedding-gemma2`, offline, `CUDA_VISIBLE_DEVICES=''`) | `test_embedding_gemma2_runtime.py` | 7 passed; the module skips cleanly in `.venv` (transformers 5.17.0) |
| Evidence hash scopes | `test_evidence_hash_scopes` | Passed |
| Lint | `flake8 src tests`; `ruff check src tests scripts`; `ruff format --check src tests scripts` | Clean (rerun on the final tree) |
| Types | `mypy` (`src/image_correction`, strict) | No issues in 176 files (no source change since) |
| Hypothesis explore | `--hypothesis-profile=explore`, 2000 examples per property, on the parser, base64, MRL and Qwen-prefix properties, and again on the changed data-URI property | All passed |
| Venv | `pip check` | "No broken requirements found." |
| Venv versions | `.venv-embedding-gemma2` | Python 3.12.10 (user site disabled); torch 2.14.0+cu130, torchvision 0.29.0+cu130, transformers 5.19.0, tokenizers 0.23.2, accelerate 1.15.0, safetensors 0.8.0, pillow 12.3.0, numpy 2.5.3, sentence-transformers 6.1.0 (dev), huggingface_hub 1.32.0, openai 3.13.0, pydantic 2.13.5, fastapi 0.141.1, starlette 1.7.0, uvicorn 0.52.4, pytest 9.1.1, pytest-asyncio 1.4.0, hypothesis 6.168.3 |

The venv holds an editable install of `image-correction-pipeline` that points at the canonical root. Until the R3 merge, `embed-serve` from this venv needs `PYTHONPATH` set to this branch's `src`, because canonical `main` has no Gemma modules.

### Mutants

Each mutant ran in a copied `src` with its focused tests only (`-p no:xdist -x`), with the match count asserted as 1 and the import origin asserted.

| Mutant | Result | Killing test |
|---|---|---|
| M1 pool ignores the mask | killed | `test_pooling_helpers_compute_in_float32_and_renormalise_after_the_slice` |
| M2 normalise before the slice | killed | `test_mean_pooling_then_slice_then_float32_renormalisation[128]` |
| M3 no renormalisation | killed | `test_factory_loads_offline_without_audio_and_embeds_by_role` |
| M4 dtype admits float16 | killed | `test_invalid_family_contracts_fail_closed[values0]` |
| M5 data-URI ignores the configured types | survived, then the class was fixed (a property over configured subsets, a parametrized parser test and a server test) and the replay was killed | `test_a_supported_encoding_outside_the_configured_types_is_refused` |
| M6 identity ignores the revision | killed | `test_invalid_family_contracts_fail_closed[values14]` |
| M7 `forbid` accepts a role | killed | `test_forbid_policy_keeps_the_plain_call_shape_and_refuses_a_role` |
| M8 server-owned path drops the role | killed | `test_server_owned_runtime_sends_raw_text_with_its_role[embeddinggemma2]` |
| M9 bootstrap dispatch swapped | killed | `test_embedding_bootstrap_dispatches_to_the_family_manifest` |

**M5 sibling sweep.** The decoder already rechecked the media type (`test_decoder_rechecks_media_type_and_byte_bound`). The parser and server paths are now covered for every subset of the three types. The modality and part-type allowlists already had fail-closed properties.

### Snapshot download and re-hash

- **Download:** the production `ArtifactBootstrapper` with `HuggingFaceHubDownloader` and `DownloadPolicy(enabled=True)` loaded the worktree manifest and promoted it under canonical `models/embeddings/embeddinggemma-2-914f7f89142e33e77833254d9c9b90c3cef7303b/`. The manifest SHA was checked first.
- **Re-hash:** every file was re-hashed independently: 14 of 14 match, 1,525,808,822 bytes, manifest `9285ac853a9b167a9d4f9b4874c10592c16281b9412566c457297968d39202c7`. The only extra file is the bootstrap marker `.artifact-manifest.json`.
- **Caches:** `HF_HOME` was `.cache/hf-embedding-gemma2`, with TEMP, TMP and the pip cache under the project. `PYTHONNOUSERSITE=1` was verified before each call.
- **Deviation:** the CLI `embedding-bootstrap` was not used for the real download, because the canonical tree has no Gemma manifest before the merge. Its family dispatch is covered by tests.

### CPU live checks (new venv, real snapshot)

| Setting | Load | Text and image | MRL and close |
|---|---|---|---|
| **float32** | 8.5 s | Query, document and image vectors are finite and unit-norm at 768. Image samples took 264 and 256 tokens at the 280 soft-token budget. | MRL 512, 256 and 128 are within 5.3e-8 of the renormalised 768 prefix. Close succeeded and the model handle is None. |
| **bf16** | Same keys and classes | The same checks pass. | ST parity minimum cosine is 0.99997. |

The reports are `.tmp/r3e2/cpu-live-float32.json` and `cpu-live-bfloat16.json` in the worktree. The tiny random-config tests are in `test_embedding_gemma2_runtime.py`.

### Hash scopes (requalify at the R3 merge)

- **Changed modules in evidence hash scopes:** `config.py`, `cli.py`, `embedding_server.py`, `managed_embeddings.py`, `openai_embeddings.py`, `knowledge_production.py`, `knowledge_runtime.py` and `embedding_live_smoke.py`.
- **Scopes added to:** the four new modules were added to `gemini_reference_smoke.IMPLEMENTATION_FILES`, `flux2_private_http.IMPLEMENTATION_FILES`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` and `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`, and `embedding_families.py` was added to the live-smoke `_IMPLEMENTATION_FILES`.
- **Requalification:** the evidence bound by those scopes (and by `vlm_gateway`, through `config.py`) needs requalification at the R3 merge. No existing evidence was regenerated, and `test_evidence_hash_scopes` is green.

### Ignored local profiles

130 git-ignored `configs/**/*.yaml` files exist in the canonical tree. 120 of them, all `configs/evaluation/*.local.yaml`, carry an embedding block without the new keys. After the merge they fail `require_explicit_profile` until the 11 Qwen-valued keys are added: `family`, the two prompt names, `modalities`, the four image bounds, `allowed_image_media_types` and `prompt_owner`. The tracked profiles show the values.

### License (decision 162a)

The manifest schema has no notes field, so the acknowledgement is recorded in the header of the Gemma example profile as "acknowledged by the user (decision 162a, 2026-10-07)". The docs record it at acceptance.

### Problems, risks and residuals

- **Doctor test (environmental):** `test_cli.py::test_doctor...` fails only in the worktree, because there is no `<worktree>/.venv` and doctor resolves `.venv` with `require_exists`. `_doctor` is not in this diff.
- **Interleaved roles:** interleaved query, document and image requests can split micro-batches. This is pre-existing scheduler behaviour, made more visible by the new batch keys.
- **Pre-existing double-prefix risk:** a third-party-style Qwen profile (`prompt_owner: client`, `forbid`) pointed at our `embed-serve` gets the instruction twice, because the server's `default_input_kind: query` applies it again. The safe configuration is `prompt_owner: server` with `input_kind_header_v1`, and the schema cannot detect which server is behind a URL. This is documented, not changed.
- **bf16 parity:** bf16 parity with ST is cosine-level (0.99997), not bitwise, because we pool in float32 by design.
- **Docs pending for the accepted attempt:**
  - N060 status and `docs/note/README.md`;
  - the embedding sections of `README.md` and `docs/` (deployment, dependencies and environments, model storage);
  - `implementation-notes.md` (PM decisions 1-8, 162a, 162c);
  - the service-info 0.2 change.

### not_run

- **GPU and E3:** the GPU comparison, the GPU live service, multi-GPU, and Linux or H200 live runs (PM decision 7, no GPU in E2).
- **Platform-skipped tests:** the POSIX symlink and Linux-only tests on Windows.
- **Full suite:** worktrees never run it; the Ubuntu CI run is the gate.
- **Worktree-only failure:** the doctor test, as above.
- **Live `embed-serve`:** a live `embed-serve` process on the real snapshot over HTTP. The wire is covered by in-process TestClient chains, and the real model only by direct backend loads.

### Handoff

- **Current status:** `REVIEWING`. The work is committed in the worktree, with no push and no merge.
- **What was already done:** acceptance criteria 1-11, with 7 reduced by 162c. The venv is created and checked, and the snapshot is downloaded and re-hashed. CPU live, parity and the tiny-config tests ran. There are 9 mutants, the explore sweep ran, and lint and mypy are clean.
- **What the next agent must do:**
  - **Reviewer:** a fresh Claude reviewer at least as strong as Opus 5.5 (Claude-only mode, high-risk). Review this diff and the audit, and run only the delta tests and up to 3 mutants of its own.
  - **E3:** run the GPU comparison from `.venv-embedding-gemma2`, with `PYTHONPATH` at this branch's `src` until the merge.
  - **PM:** at the R3 merge, update the docs, requalify the listed hash scopes, patch the 120 local evaluation profiles, and wire the 162c fields into the A2 digest v2.
- **What must not be repeated:** E1 research, the snapshot download (it is verified in place), the CPU live and parity runs on unchanged backend bytes, the passing mutants, and the venv creation.

## Attempt 1 reviews and PM triage (2026-10-07)

- Gemini READY (tasks/R3_E2_REVIEW_1_GEMINI.md). Sol FAIL (tasks/R3_E2_REVIEW_1_SOL.md): P2 role-header capability is not bound to external probe evidence (reproduced); P3 the direct app builder incompletely validates the supplied service identity (reproduced).
- Fix list for attempt 2 (Opus 5.5, tier 3; attempt 1 was Opus): both findings at class level. Note: branch r3-a2-digest-v2-20261007 merged attempt 1 (95d2961); the PM re-merges attempt 2 there afterwards.

## Attempt 2 handoff

Implementer: Claude Code, Opus 5.5, tier 3, attempt 2 of 4, 2026-10-07. Base `7cbafdd`; changes are uncommitted in the worktree for the PM.

### Result

**P2, role-header capability not bound to evidence (bug class: a protocol extension admitted from evidence that never exercised it).** Invariant (allowlist): the role header is sent and prompts are delegated to the server only on `openai_embeddings_role_probe_v1` evidence that names the exact configured service, and every role request must be echoed by the endpoint.
- `openai_embeddings.py`: new `EmbeddingRoleProbeEvidence`/`EmbeddingRoleObservation`. Valid only for exactly `query` then `document`, each header encoding its role, each echo equal to the header, and distinct `vectors_sha256` (proof the role was applied, not ignored). New `probe_roles()` (sync and async) exercises both roles on the same inputs. `probe()` now refuses `input_kind_header_v1` and `probe_roles()` refuses `forbid` (`embedding_probe_policy_mismatch`); `probe()` lost its attempt-1 `input_kind` parameter. Under the role policy the official transports read the response with openai 3.13.0 `with_raw_response` and return `EmbeddingRoleReply(response, acknowledged_input_kind)`; every role request (runtime use, not only the probe) fails with `embedding_role_not_acknowledged` unless the echo equals the sent value. Identical role vectors fail with `embedding_role_not_processed`. The `forbid` call shape and return path are unchanged.
- `knowledge_runtime.py`: the configured policy selects the only admissible schema (`forbid` → v2, `input_kind_header_v1` → role v1). New `verify_external_embedding_capability_evidence()` checks the evidence type plus protocol, revision, route, base URL, model, backend revision, dimensions, encoding and policy.
- `knowledge_production.py`: `_ExternalEmbeddingRuntime` takes `capability_evidence`, verifies it, and derives server ownership from role evidence. A server-owned runtime without role evidence is refused. `compose_production_embedding_runtime` passes the loaded evidence.

**P3, partial identity comparison in the direct builder (bug class: served metadata accepted from the caller instead of derived).** `create_managed_embedding_app` no longer accepts `identity`; it takes the Gemma `prompts` record and derives the identity with `served_embedding_identity()`, the single derivation the composition also uses. Qwen refuses a prompt record, Gemma requires one, the prompt names must match, and the approved constants (family, model, revision) must agree with dtype, token limit, dimensions and modalities from settings. Sibling fixed: the composed Gemma worker now applies the same prompt record whose hashes `/v1/service-info` reports (`prompt_loader` bound in the composition).

`configs/services/embedding-gemma2.example.yaml`: header comment only (the server-owned path needs role evidence).

### Sibling sweep

| Class member | Status |
|---|---|
| Plain v2 evidence under the role policy (Sol's repro), Qwen 768 and Gemma 512 | Refused by the loader, by `verify`, and by the adapter (`test_plain_probe_evidence_never_qualifies_the_role_contract`) |
| Role evidence under `forbid` / client-owned | Refused (`test_role_evidence_admits_only_the_exact_server_owned_service`) |
| Absent evidence with a server owner | Refused at adapter construction (same test) |
| Any subset of base URL, model, backend revision, dimensions mismatched | Refused (Hypothesis, all 15 subsets) |
| Header-ignoring endpoint, sync and async, `embed` and probes | `embedding_role_not_acknowledged`, request slot released |
| Missing, swapped, recased, padded or repeated echo; echo without role processing | Refused (6-row parametrized test, sync and async) |
| Evidence schema: order, drop, duplicate, extra role, wrong header, wrong echo, equal vectors | Hypothesis fault-injection property with an independent oracle |
| Production composition end to end | Plain evidence refused; role evidence admits and the role reaches the client |
| Real embed-serve chains (Gemma and Qwen) | Qualified by `probe_roles` against the in-process app, then used under that evidence |
| b3 harness probe (`forbid`, no header seam) | Unchanged call shape; it would fail closed under the role policy |
| P3: each of the six fields Sol substituted, both families | The `identity=` seam no longer exists (`TypeError`); builder and composition advertise the same 10-field identity |
| P3: settings drifting from the approved constants | `served_embedding_identity` refuses model or revision drift; derived fields follow settings |

### Research evidence

| Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|
| N060 and attempt 1 Research evidence, reused | Summary | Wire, roles and 162c identity unchanged; nothing re-researched | Recorded research |
| openai 3.13.0 installed `resources/embeddings.py`, `_legacy_response.py`, `_base_client.py` | Raw read | `embeddings.with_raw_response.create` returns `LegacyAPIResponse` with `.headers` (httpx, case-insensitive) and a synchronous `.parse()` that applies the same `post_parser`, on both sync and async clients. The wrapper adds the SDK header `X-Stainless-Raw-Response: true` to the request. Non-2xx still raises before parsing. | Code inspection |
| `embedding_server.py` (this branch) | Raw read | embed-serve already echoes `X-Image-Correction-Input-Kind` with the applied role (`query-v1`/`document-v1`), so no server wire change is needed | Code inspection |
| In-process embed-serve chains with role-aware backend doubles | Test | The echo survives the boundary middleware and the inbound bearer wrapper | mock_contract |

### Configuration audit

No new setting or profile value. Two existing fields change meaning:

| Setting | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|
| `knowledge.embedding.backend_extension_policy` | Also selects the only admissible evidence schema (`forbid` → probe v2; `input_kind_header_v1` → role probe v1) | `external-knowledge.example.yaml` `forbid`; Gemma example comment | `test_plain_probe_evidence_never_qualifies_the_role_contract`, `test_role_evidence_admits_only_the_exact_server_owned_service`, `test_production_composition_grants_the_role_header_only_under_role_evidence` | configurable (unchanged values) |
| `knowledge.embedding.capability_evidence_path` / `_sha256` | Must hold the policy's schema naming the exact service | Existing examples (`forbid`) | Same tests; `test_role_evidence_naming_any_other_service_identity_is_refused` | configurable (unchanged) |

New retained literals, all **protocol-bound**: `openai_embeddings_role_probe_v1`, `_PROBED_ROLES` (`query`, `document`), the codes `embedding_role_not_acknowledged`, `embedding_role_not_processed` and `embedding_probe_policy_mismatch`, the policy-to-schema map, and the canonical vector-hash JSON separators. The backend-revision regex and digest check were moved into shared helpers unchanged. **defect:** none.

### Checks

| Check | Result |
|---|---|
| Delta suite, 20 modules (role header, OpenAI embeddings, knowledge runtime, production and index, external qualification, both servers, legacy wire, Gemma config, families, backend, artifacts, inputs, runtime, managed embeddings, b3 smoke and setup, hash scopes, live smoke, external OpenAI services), canonical `.venv`, `-n 2` | 1005 passed, 7 skipped (platform and `.venv-embedding-gemma2`-only). One failure was environmental: my runner had set `CUDA_VISIBLE_DEVICES`, which `resource_envelope` refuses. Rerun without it: passed. |
| After the final edits (knowledge runtime, properties, profile comment) | Role header, Gemma server and knowledge runtime: 125 passed, 1 skipped. External qualification, knowledge index, b3 setup, OpenAI embeddings and hash scopes: 302 passed, 2 skipped. Gemma config: 94 passed. |
| Hypothesis `explore` on the two new properties | 2000 and 64 (exhaustive) examples passed |
| Lint on the changed files | `ruff check`, `ruff format --check` and `flake8` clean |
| Types | `mypy` (configured src scope): no issues in 176 files |
| Import origin | Worktree `src`, asserted in the shell and in every mutant child |

### Mutants

Ten targeted mutants ran in copied `src` trees, each with its focused test (`-p no:xdist -x`), the match count asserted as 1 and the import origin asserted.

| Mutant | Result |
|---|---|
| M1: the echo value is ignored | killed |
| M2: a bare reply is accepted | killed |
| M3: the probe skips the distinct-vector check | killed |
| M4: the schema skips the distinct-vector check | Survived the first sampling property. The property was rebuilt as fault injection with an oracle, and the replay was killed. |
| M5: plain evidence qualifies the role policy | killed |
| M6: `verify` drops the type check | Killed. The policy-field comparison still refuses, so only the message differs; the path stays fail-closed. |
| M7 (first version): the adapter trusts the settings owner | Equivalent mutant: the refusal makes it unobservable. Replaced by "the adapter admits a server owner without role evidence", which was killed. |
| M8: `verify` ignores the backend revision | killed |
| M9: the served identity ignores revision drift | killed |
| M10: worker prompts unbound | killed |

### not_run

- Live `embed-serve` over a real socket and the real snapshot, GPU, Linux and H200: not in scope, no GPU.
- `probe_roles` against a third-party server: no endpoint available, and the role contract exists only on our embed-serve.
- Full suite: worktrees never run it.
- Attempt-1 mutants M1-M9: not replayed, because their targets are unchanged.
- Attempt-1 CPU live and parity: still valid, because `embedding_gemma2_backend.py` is unchanged.

### Residuals

- No CLI yet wraps `probe_roles` to write role evidence. Until one exists, a server-owned external profile cannot start (fail-closed). b3 writes only v2 evidence for `forbid`.
- The plain `probe()` signature lost the `input_kind` parameter that attempt 1 added. There are no callers outside the tests.

### Labels

- **Current status:** `REVIEWING`. Uncommitted in the worktree on `r3-embedding-gemma2-20261007`.
- **What was already done:** both findings fixed at class level, with tests, 10 mutants, the explore sweep, lint and mypy. Scratch removed: 211,129,647 bytes reclaimed (pytest trees, mutant copies, `.mypy_cache`, `.ruff_cache`, the Hypothesis database and runner scripts). Kept: attempt 1's `.tmp/r3e2` reports and the pre-existing empty `.tmp/tests`. No process was started outside pytest, and none remains.
- **What the next agent must do:** delta re-review of P2 and P3 only (per decision 112, cross-family: Sol 6.1, plus a fresh Opus for high-risk work, or as the PM routes it). Then the PM commits and re-merges into `r3-a2-digest-v2-20261007`. At acceptance, document the role-probe evidence and, if wanted, schedule a `probe_roles` CLI.
- **What must not be repeated:** attempt-1 research, the snapshot download, CPU live and parity runs, the attempt-1 mutants, and the openai 3.13.0 raw-response inspection above.

## Round-2 triage and PM fix (2026-10-07, PM, decision 130)

Review 2 (fresh Sol 6.1, `tasks/R3_E2_REVIEW_2_SOL.md`) returned FAIL with one P2 and one P3.

| Finding | Triage | Action |
|---|---|---|
| P2: `probe_roles` re-read the caller's mutable sequence per role request, so changed text could qualify role processing (sync and async) | Confirmed; a false qualification, not fail-closed, so it blocks | PM fix (small, local): both `probe_roles` take one bounded immutable snapshot (`_validate_embedding_inputs`) before the loop and pass it to both role requests. Regression `test_role_probe_binds_both_roles_to_one_input_snapshot` (sync and async double that mutates the caller list during the first request). |
| P3: `create_managed_embedding_app(prompts=...)` advertises a caller-supplied prompt record not bound to the service's worker | Confirmed, non-blocking. The only production caller, `compose_managed_embedding_service`, passes the same record to the worker and the builder; the mismatch needs a programmatic caller that composes the pieces by hand | Residual R-E2-1: make the verified prompt record service-owned and have the builder read it; a later small task. |

Sibling sweep (PM): `input_texts` is read once per request in `embed`/`_embed` (validated into a tuple before the transport call); the probe was the only multi-request path over one caller sequence, in both clients. Evidence building reads only the observations.

Checks (PM, Windows CPU, canonical `.venv`, origin asserted): `tests/unit/test_embedding_role_header.py` 50 passed (-n 2); ruff check and format clean on the two files; mypy clean on `openai_embeddings.py`. Targeted mutants: reverting the snapshot in the async client and in the sync client are each killed by the new test (2/2). `not_run`: full suite (worktree rule), Linux, live endpoint, GPU.

Configuration audit: no setting added or changed; the snapshot reuses the configured `max_batch_size` bound (configurable, existing row).

Next: one fresh Opus 5.5 review of the final candidate (high-risk evidence binding), then re-merge into `r3-a2-digest-v2`.

## Final-candidate Opus review and PM follow-up (2026-10-07)

- Fresh Opus 5.5 (`opus-qa-high`) reviewed `7cbafdd..2e79424`: **READY**. Recorded in `tasks/R3_E2_REVIEW_3_OPUS.md`. Agrees R-E2-1 is non-blocking.
- F1 (P3, reproduced): the official-transport test double built its response header from the request, so a mutant that copies the echo from `extra_headers` survived (112 passed). PM fix (test-only): the raw-response double now scripts headers independently of the request (sync echoes `response-echo`, async has none). Mutant C now fails the test; source restored; `test_embedding_role_header.py` 50 passed; ruff clean.
- Notes kept as residuals: N2 the `2_048` `observed_batch_size` bound duplicates the v2 constant (name a shared constant later); N4 a header-reflecting proxy in front of a nondeterministic role-ignoring backend could pass the distinct-vector check (theoretical).
- Lesson for acceptance (N5): pytest's `pythonpath = ["src"]` ini overrides `PYTHONPATH`, so copied-source mutant runners must pass `-o pythonpath=<copy>/src` and assert the origin inside pytest; a "survived" from a runner without it is untrustworthy.
- Next: one fresh Sol 6.1 cross-family review of the PM deltas (`98edf97..HEAD`: snapshot fix and F1 test), then re-merge into `r3-a2-digest-v2`.
