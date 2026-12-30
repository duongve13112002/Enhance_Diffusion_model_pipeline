# T58 unchanged pixels (R-200, R-242, R-261)

The correction pipeline retains the raw editor response and runs the configured
same-canvas restoration before judging the delivered image. Reviewed, plan-less and
generation correction jobs use the same step. A deterministic composite retains its
existing behavior and records the restoration skip. Other canvas sizes keep their
original geometry. Restoration compares the displayed canvas in sRGB through the
canonical decoder. It honours EXIF orientation, converts embedded RGB ICC profiles
through Pillow's Little CMS transform and applies PNG gAMA where no ICC or PNG sRGB
chunk takes precedence. Standalone non-sRGB PNG primaries and ambiguous metadata
can still skip restoration. The raw bytes then undergo ordinary verification. An
oversize restored PNG also keeps the raw image. The correction delivery record and
`X-Image-Restoration-Skip-Reason` header carry the reason for such a skip.

`keep-unchanged/1` in the candidate report binds the route settings, source, raw and
final SHA-256 digests, user mask digest, raw technical report, share of total pixels
restored to the source, global scope, loss-of-edit and strong exterior change facts,
and any skip reason. Changed output is stored as `restored_candidate`. A raw preservation failure,
strong exterior change or restored-away edit rules out a pass. Verification uses the
delivered candidate. A restored-away edit (the raw response differed from the source)
waits for review; a response that already was the source is a source reuse, so it is
rejected without a visual check and the job goes on to its next route.

For a request with a global region, `max_global_restored_fraction` measures the
share of the total canvas that differed in the raw response and exactly matches the
source after restoration. The eight stored 620-pixel sheets from the T58 comparison
replayed at 0.019771% to 89.784035%. Profiles declare `0.0` so every measured rollback
on a global edit blocks a pass. Local-edit pairs contribute measurements without
exercising the global gate. Older durable reports keep their original interpretation.

LAB colour matching can shift the intended edit. The independent review measured
mean dE76 of 0.5 to 3.9 across those pairs and up to 6.1 levels per channel on average
in the changed area. A synthetic case moved a channel by 13 levels. A route can use
`color_match: false` to avoid that colour adjustment.

A single 4096 × 4096 RGB replay with a half-canvas strong edit and profile
settings used 1,691.8 MiB above the pre-call working set on Windows and took
2.392 s. The measurement covers `restore_pixels` with both inputs resident.
Concurrent restoration memory remains outside the route's accounting.

Source inspection covered the pinned Diffusers `snapback.py` at
`a3159a156ea2e7de15ec981de18517ead8ba8a36` (Apache-2.0). The adaptation uses OpenCV's
Gaussian blur, chamfer distance transform and LAB conversion. It uses the distance map
for the colour ring and preserves strong changes outside a supplied mask for review.
The CPU replay is reported separately from editor quality. [Pinned upstream source](https://github.com/huggingface/diffusers/blob/a3159a156ea2e7de15ec981de18517ead8ba8a36/src/diffusers/pipelines/ideogram4_6/snapback.py)
