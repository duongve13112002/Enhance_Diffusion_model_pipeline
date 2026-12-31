# Generation mask uploads (T6, decision 1200)

`image_headers.read_encoded_image_header` reports the displayed grid, including EXIF axis swaps. `user_mask.validate_user_mask` checks Pillow 12.3.0 single-channel PNG decode, orientation and transparency. Grayscale PNG may carry `tRNS`, independent of its mode. The original mask travels through the correction entry point.

The comparison accepts a single-frame candidate and uses `technical_verifier`'s largest per-channel absolute delta in decoded RGBA. It takes the lowest `pixel_change_threshold` across the configured correction chain. The calibrated preservation metric measures an aggregate. The outside-change share uses only preserved pixels as its denominator.

When `outside_user_mask_change` is `deliver_unverified`, the generation label builder records `user_mask_outside_change` on the delivery. The `refuse` setting withholds the changed candidate.

The project Images Edit binary encoding preserves 255 as editable. Its OpenAI-style encoding maps editable pixels to alpha zero. These are source and CPU contract observations. Hosted Gemini and OpenAI acceptance, mask limits and effective mask semantics remain unverified.
