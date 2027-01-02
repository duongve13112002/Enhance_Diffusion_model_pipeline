# OpenAI Images reference generation (T64 G11, R-261, R-267)

`openai_image.reference_generation.enabled` is required and false in the committed example.
For an approved evaluation, the selected model must explicitly admit the
`reference_generation` operation, and image transfer must be `per_job_opt_in`.
Production also needs the operation in the pinned live qualification record.
Provider and model semantics unverified until an approved call.

The installed OpenAI SDK 3.13.0 declares `images.edit(image=...)` as a required
multipart file or ordered list of files described as the images to edit. The
docstring lists up to 16 PNG, WebP or JPEG files under 50 MB each for the
documented GPT Image models, and one square PNG under 4 MB for DALL·E 2.
It lists `1024x1024`, `1536x1024` and `1024x1536` and describes
model-dependent resolution options. See `openai/resources/images.py:1152,
1181–1191, 1257–1259` in the project venv. The SDK signature has no separate
source parameter. The project sends its existing pinned JSON POST to
`/images/edits` with the ordered references and the job's explicit size.
A model configuration that offers only source-based editing returns the typed
`openai_image_reference_source_required` when asked for reference-only generation.
[Pinned transport](../../src/image_correction/openai_image_backend.py)

The manifest uses `mode: generate` and `operation: reference_generation`.
Its ordered nonempty `assets` list contains only `role: reference` entries,
each with its original `sha256` and `rights: user_approved` for an admitted
upload or `rights: store_approved` for a store image. The runtime also checks
the live job's upload roster or the frozen store record's cloud transfer,
model-input and retention rights. Upload comparison permission belongs to
comparison roles. Image generation uses the explicit job cloud opt-in and the
ordered manifest grant.

The editor's existing fitter runs after checking original consent. An unfit
roster is refused as a unit. Each candidate uses the shared batch reservation
and rechecks permission before debit and again before sending. Dispatch and
candidate evidence retain both original and sent identities. The new setting
changes the approved profile digest. Existing layout-2 ledgers can take over a
manifest whose only change is that digest. Add the new setting before upgrade
and pin the updated manifest. [Ledger upgrade procedure](T64-openai-candidate-batch.md#ledgers-of-earlier-releases)
