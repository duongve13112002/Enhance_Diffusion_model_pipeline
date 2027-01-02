# OpenAI candidate batches (T64 G12, decisions 1210, 1214)

Offline evidence only: labelled doubles of the HTTP transport, real generator and ledger, 0 live calls.
Setting: [`openai_image.candidate_concurrency`](../../configs/README.md#openai-image-service-keys).

## Ledger rows of one job

| State | Meaning | Counts against the caps |
|---|---|---|
| `reserved` | Place of a candidate that was not sent | yes |
| `dispatched` | Sent, or may have been sent | yes |
| `closed` | The same, with its outcome | yes |
| `cancelled` | Place returned unused | no |

- All places of a job are reserved in one transaction before the first send. The caps of this lane are `window.max_calls_per_job` (linked jobs share it) and `window.max_calls`. It has no day or USD cap.
- The row becomes `dispatched` in the transaction right before the send. Only a row still `reserved` can be returned, so a sent call is never refunded.
- Only the job and batch that reserved a row can return or use it. The proof is a random value of the running batch; the file holds its digest.
- After the first failure, a cancellation (of the job or of one worker) or a passed deadline nothing more is sent. Requests on the wire finish and keep their pictures; the other places are returned.
- Stop, cancellation, consent and deadline are checked under the ledger lock and again after the commit. A request stopped in between is not sent, and its debit stays.
- A retry is one more row under the same caps. With no free place it takes the last unsent candidate of its own job, as the serial code did.
- A job with charged rows from an earlier process is refused (`openai_image_already_attempted`).

## Ledgers of earlier releases

**A ledger used by this code cannot be opened by older code.** The file now has layout number 2 (`PRAGMA user_version`). Older code refuses it with `LedgerError` ("another layout") before it reads or writes a row, so no debit is lost. There is no downgrade.

To keep an open window after the update:

1. Stop every process that uses the ledger and back up the ledger, its `.witness` file, `runs/openai-image-<decision>.window` and the manifest together.
2. Add the new profile keys. Choose `candidate_concurrency` now: once the ledger is taken over, another value is refused like any other profile change.
3. In the approved manifest, replace this profile's old digest with the new one and change no other byte. Pin the new file digest in `window.job_manifest_sha256`. With several profiles in one manifest, do one at a time and open the ledger after each.

The first open then takes the ledger over in one transaction. It puts each earlier digest of the same profile back into the pinned manifest and accepts the ledger only if the result is exactly the manifest it was opened with. Debits, window, limit history and witness stay as they are. Any other difference (job, cap, decision, another profile value, another byte) is refused, and the files stay unchanged. An interrupted upgrade is finished by the next open.

Recognised: profiles from before `reference_generation`, before `candidate_concurrency`, before `edit_source_orientation` and `reference_transfer` (2027-01-01), and before `qualification_evidence` and `max_mask_bytes` (2026-12-29). A later key of the block needs its own step in `OpenAIImageSettings.earlier_profile_sha256s`.

Why no form that older code accepts: after the update the ledger is bound to an approval that only the new profile has, so older code would refuse it anyway. Such a form would also have to lower the witness count that detects a restored older copy.

## Limits on the overlap

| Limit | Checked |
|---|---|
| `candidate_concurrency` <= `max_in_flight` | profile load |
| `host_memory_budget_bytes` holds `max_in_flight` requests and `max_queue` waiting bodies | profile load |
| `max_in_flight`, `max_queue`, shared by all jobs of a process | each request; beyond both it is refused as `openai_image_busy` before its debit |

Jobs running together can each use their own bound. Choose `max_in_flight + max_queue` of at least the number of concurrent jobs times `candidate_concurrency`.

## Difference from the Gemini generator

Both reserve the batch first, stop unsent calls at the first failure and keep finished slots. Differences:

- Gemini keeps unused places charged; OpenAI returns them.
- Gemini starts all tasks behind a semaphore of the generator; OpenAI starts only as many workers as the bound, because its backend refuses requests above its queue.
- A Gemini retry reuses its reservation. An OpenAI retry is a new paid row, because this window counts every request.

## Sources

- SDK `openai` 3.13.0 in the project `.venv`: `AsyncOpenAI` retries by default, and this project builds it with `max_retries=0` (`openai_vlm_provider.openai_client`), so each request has one ledger row. Source-verified.
- Only HTTP 429 with code `rate_limit_exceeded` is retried (`openai_image_backend._retry_target`). Source-verified.
- Assumption, not checked: overlapping requests reach the account's rate limit sooner. The published limits were not read for this task (no network), and no live overlap was measured. Measure it before a live profile uses a value above 1.
