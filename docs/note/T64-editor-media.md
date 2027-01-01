# Editor media transport (R-261, R-267)

Decision 1216 records the original digest and encoded geometry, displayed geometry,
and the sent digest, geometry and EXIF transform. Pillow 12.3.0 supplies the pixel
transposition and lossless PNG encoding. The project's still-image and EXIF parsers
reject unsupported metadata before transfer. An upload with a mask uses displayed
coordinates even when the profile preserves the source encoding.

Decision 1217 fits references in roster order once the route admits the original bytes.
An oversized reference is uniformly scaled within the configured ratio tolerance.
The destination byte budget accounts for the source and any guide or mask. The combined
roster is refused before an editor attempt when one mandatory reference cannot fit.
Transport receipts retain the original reference digest and the actual transmitted one.
The backend checks live authorization again at dispatch.

OpenAI SDK 3.13.0 accepts ordered image parts and an optional mask for multipart Images
Edit. The hosted OpenAI route retains its generic JSON POST. The pinned httpx2 encoder
uses compact UTF-8 JSON, so the empty-slot JSON length plus the ASCII data URL lengths
determines the encoded body length before dispatch. Gemini retains the pinned
Interactions client and its ordered inline image blocks.

Self-hosted editor examples select `upright` on the binding and its project listener.
The byte-pinned `r3-gen-8gb` and `r3-gen-8gb-correction` profiles retain their explicit
`preserve_bytes` values. Untagged images keep their bytes with either setting. A
transport that requires an upright encoded source refuses `preserve_bytes` when a
displayed-frame mask would disagree. The hosted OpenAI editor also refuses different
stored and displayed canvas dimensions before dispatch for an unmasked edit.

The project editor response binds the uploaded source hash. A listener may apply the
first transform when the client preserved bytes. The Qwen geometry receipt compares
decoded source dimensions and separately binds the uploaded bytes. Windows CPU tests
use synthetic images and transport doubles. Live provider behavior, quality and
latency remain unmeasured.
