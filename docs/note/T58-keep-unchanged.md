# T58 unchanged pixels (R-200, R-242, R-261)

The correction pipeline retains the raw editor response and runs the configured
same-canvas restoration before judging the delivered image. Reviewed, plan-less and
generation correction jobs use the same step. A deterministic composite retains its
existing behavior and records the restoration skip. Other canvas sizes keep their
original geometry. Canonical pixel decoding and colour compatibility follow the existing
composite rules.

`keep-unchanged/1` in the candidate report binds the route settings, source, raw and
final SHA-256 digests, user mask digest, raw technical report, share of total pixels
restored to the source, loss-of-edit and strong exterior change facts, and any skip
reason. Changed output is stored as `restored_candidate`. A raw preservation failure,
strong exterior change or restored-away edit rules out a pass. Verification uses the
delivered candidate. A restored-away edit (the raw response differed from the source)
waits for review; a response that already was the source is a source reuse, so it is
rejected without a visual check and the job goes on to its next route.

Source inspection covered the pinned Diffusers `snapback.py` at
`a3159a156ea2e7de15ec981de18517ead8ba8a36` (Apache-2.0). The adaptation uses OpenCV's
Gaussian blur, chamfer distance transform and LAB conversion. It uses the distance map
for the colour ring and preserves strong changes outside a supplied mask for review.
The CPU replay is reported separately from editor quality. [Pinned upstream source](https://github.com/huggingface/diffusers/blob/a3159a156ea2e7de15ec981de18517ead8ba8a36/src/diffusers/pipelines/ideogram4_6/snapback.py)
