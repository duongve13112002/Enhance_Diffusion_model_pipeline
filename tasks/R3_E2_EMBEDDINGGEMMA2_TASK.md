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

(The implementer fills this in following `tasks/AGENT_TASK_TEMPLATE.md`: work completed, result and evidence, important changes, problems and risks, Research evidence, Configuration audit, checks, mutants, not_run, Handoff.)
