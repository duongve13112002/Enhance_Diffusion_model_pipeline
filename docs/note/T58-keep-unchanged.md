# T58 unchanged pixels (R-200, R-242, R-261)

The correction pipeline retains the raw editor response and runs the configured
same-canvas restoration before judging the delivered image. Reviewed, plan-less and
generation correction jobs use the same step. An edit that was composited records the
restoration skip `deterministic_composite`. Other canvas sizes keep their
original geometry. Restoration compares the displayed canvas in sRGB through the
canonical decoder. It honours EXIF orientation, converts embedded RGB ICC profiles
through Pillow's Little CMS transform and applies PNG gAMA where no ICC or PNG sRGB
chunk takes precedence. Standalone non-sRGB PNG primaries and ambiguous metadata
can still skip restoration. The raw bytes then undergo ordinary verification. An
oversize restored PNG also keeps the raw image. The correction delivery record and
`X-Image-Restoration-Skip-Reason` header carry the reason for such a skip. The job
receipt leaves it out, because its clients accept a closed key set.

`keep-unchanged/1` in the candidate report binds the route settings, source, raw and
final SHA-256 digests, user mask digest, raw technical report, share of total pixels
restored to the source, global scope, loss-of-edit and strong exterior change facts,
and any skip reason. Changed output is stored as `restored_candidate`. A raw preservation failure,
strong exterior change or restored-away edit rules out a pass. Verification uses the
delivered candidate. A restored-away edit (the raw response differed from the source)
waits for review; a response that already was the source is a source reuse, so it is
rejected without a visual check and the job goes on to its next route.

`global_edit_policy` decides what happens to a request with a global region, alone or
next to local regions:

| Value | Restore step | Pass |
|---|---|---|
| `restore_with_limit` | Runs | Blocked above `max_global_restored_fraction` |
| `skip_restore` (every committed profile, decision 1212) | Does not run; the raw picture is delivered with skip reason `global_edit` | Ordinary verification decides |

- A local edit is restored under both values.
- A user mask bounds the edit, so a masked request is restored under both values even with
  a global region. Pixels inside the mask are never rolled back. Under `skip_restore`
  the limit does not apply to it.
- A plan-less request without a mask needs whole-image scope and receives one global
  region, so under `skip_restore` it is delivered as the model painted it, even when the
  instruction names one small change. Plan-less local scope requires a user mask.
- Colour, exposure or drift changes that the editor made by mistake in a global edit stay
  under `skip_restore`; only verification can find them.

Under `restore_with_limit`, 89 of 104 correct synthetic whole-picture edits were blocked at
`0.0`, exposure x1.20 lost more than half of its change on 4 of 7 pictures, and no fixed
limit separated kept from rolled-back edits (CPU review probe, no real editor).

When a global edit is restored (`restore_with_limit`, or the request asks for it),
`max_global_restored_fraction` measures the share of the total canvas that differed in the raw response and exactly matches the
source after restoration. The eight stored 620-pixel sheets from the T58 comparison
replayed at 0.019771% to 89.784035%. Profiles declare `0.0` so every measured rollback
on a global edit blocks a pass. Local-edit pairs contribute measurements without
exercising the global gate. Older durable reports keep their original interpretation.

## Per-request choice

The [correction request](../../contracts/README.md) supports a per-edit
`keep_unchanged` boolean (decision 1211, R-261, R-267). Omission follows the
route profile. With `true`, restoration is enabled for every region scope. For any
global region, `max_global_restored_fraction` still gates a pass. Weak changes across
the canvas can be lost. Raw technical failures and unsupported canvases keep their
safeguards.

What an accepted request delivers follows from the edit itself, never from the route's
name. One function, `edit_delivery` in `keep_unchanged.py`, decides it for admission, the
route and pass preflights, the result record and the job store. A `deterministic_composite`
route composites only an edit without a global region:

| Edit | No choice | `true` | `false` |
|---|---|---|---|
| Whole picture without a mask, any route | `global_edit_policy` decides | Restored, limit applies | Raw picture, `requested_off` |
| Whole picture with a user mask, `native_only` route | Restored outside the mask | The same, limit applies | Raw picture, `requested_off` |
| Whole picture with a user mask, `deterministic_composite` route | Restored outside the mask | The same, limit applies | Refused |
| Local, with or without a mask, `native_only` route | Restored | Restored | Raw picture, `requested_off` |
| Local, with or without a mask, `deterministic_composite` route | Composite, skip `deterministic_composite` | The same | Refused |

- **Off on a bounded edit of a composite route** is refused with
  `keep_unchanged_off_refused_by_composite`, before the editor is called. The submission
  gets HTTP 422 when every route of the chain composites and the edit has a user mask or
  may not change the whole picture. Otherwise only the plan tells the scope, so the job is
  accepted and the route refuses with the same code; a later route that does not composite
  may still take the job. When no route sent an edit, the failed job and its disposition
  (gate G34) carry this code; each attempt keeps its own route's reason.
- **A pass chain** with a composited pass is refused as a whole. A repair round that would
  be composited is not run; the earlier picture stays, with the reason
  `edit_round_keep_unchanged_off_refused`.
- **A profile with `request_override: refuse`** refuses either choice with
  `keep_unchanged_override_refused`, also inside the pipeline.
- **JSON `null`** is refused on both entries; omit the key for "no choice".
- **The store** binds the stored request choice, the replay key, the restore record, the
  delivered kind and the final digest, when it writes a deliverable and again when it serves
  one; the details response reads through the same binding. Parts that disagree are not
  delivered: a composite beside a record that says Off or names another result, a record
  that names a composite it does not have, or an Off picture of a bounded edit on a
  composite route. Reports without an `effective` field keep their old reading.

The candidate report stores the requested value when supplied, the effective
enablement before candidate-specific skips, the restored fraction and the skip
reason. The opt-in details response projects these fields for delivered
candidates, with a null requested value for profile-selected behavior.
Earlier reports keep their original interpretation.

An edit through the generation service carries the same choice as the optional
`keep_unchanged` field of [`generation-jobs/2`](../generation-pipeline.md); the job
record's `correction.keep_unchanged` holds the same projection. The
[test page](../../scripts/r3_e2e/README.md) offers it on both edit forms.

## Measurements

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
