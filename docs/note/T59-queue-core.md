# Durable job waiting

Decision 1205, R-261 and R-267. The generation and correction stores use the same queue implementation inside their respective SQLite databases. Existing jobs keep their deadline and store identity during migration. Each store keeps its existing driver, WAL mode, writer transaction and database identity checks. [SQLite transactions](https://www.sqlite.org/lang_transaction.html) · [WAL](https://www.sqlite.org/wal.html) · [Partial indexes](https://www.sqlite.org/partialindex.html) · [Project driver evidence](sqlite-driver-part1.md)

Receipt fields, HTTP replies and the unreadable-input rule: [contract `job-queue/1`](../../contracts/README.md#waiting-queue-job-queue1). Settings: [configs](../../configs/README.md).

## Storage and order

The queue stages an opaque metadata frame followed by ordered image frames. It hashes the framing and bytes before committing the waiting row. The spool is alongside the database on its project volume. Pending and retired input files still awaiting removal count against the byte budget. A filesystem free-space check guards the volume before and after publication. SQLite metadata, allocation overhead and writes by other processes consume actual volume space. The logical spool counter covers the encoded input files. A frame is never empty, so the metadata of a correction names the optional parts it carries.

Every active tenant has one turn per round and preserves submission order within that tenant. A newly active tenant joins the next round. Cancelling a waiting job removes that tenant's last turn, so its other jobs keep their place in the round sequence. Indexed tenant heads select the next job. SQLite prefix counters give exact one-based positions and a version in the same WAL snapshot. That snapshot ends before the store's closing check, which would otherwise take a concurrent commit for a rolled-back database. Recovery streams work through the owned-file index and uses filesystem metadata for existing waiting files. Claim verifies bytes against the stored digest and sets the execution clock once.

`accept()` takes the authenticated actor, key, request digest, profile digest, job ID, ordered parts and optional paid-grant expiry. The queue refuses an ID or current key owned by a legacy job. Generation replay expires at `generation_pipeline.store.idempotency_ttl_seconds` from queue acceptance. Old jobs keep their IDs and claim binding when the actor reuses a key. `position()` and `cancel_waiting()` require the actor.

`expire_next()` settles one due job per call. With worker capacity, `claim_next(execution_seconds=...)` returns a claim, a terminal refusal or `None` when no tenant head can run. On a read error dispatch tries the next tenant. Required `queue.input_read_retry_seconds` sets the deadline from the first failed read. Committed profiles use a provisional 30 seconds. Earlier paid and wait deadlines keep precedence. The job fails with `queue_input_read_expired` only when a new read, begun at or after that deadline, also fails. `expire_next()` makes that read too. A successful read clears the read deadline and keeps the original paid or wait expiry. Missing or invalid input fails immediately. Finite wait and read-retry durations must fit the UTC timestamp range at profile load. New generation admissions also require a representable UTC deadline.

## How the services use it

- **Dispatch.** `QueuePump` starts a pass on every submit and every freed slot. A kick during a pass makes it look again, so no wake-up is lost. Every `scan_interval_seconds` it also settles expired jobs and retries unread inputs. A service claims only while fewer than `max_concurrent_jobs` run.
- **Claim to job.** The service registers a claim with `store.create_job(..., queue_claim=(queue, claim))`, writes the request artifacts, calls `release_inputs(claim)` and then starts work. Generation measures working time on the monotonic clock from the fresh claim, including registration and in-process retries. A restart restores the remaining budget from the stored UTC deadline. The store's terminal state settles the queue receipt, with failed writes retried at the next scan or start.
- **Restart.** Recovery pages `pending_claim(after=...)` and compares each claim with the store. A claim whose inputs were not released has done no work, so `restore_claim` returns it to the start path. A registered and released job follows the service's interruption rule. A finished job's receipt is completed. Before any stored job of the queue starts again, its profile digest is compared with the current one; a difference ends it with `config_changed`. A `restore_claim` that returns `None` stays pending until its execution deadline.
- **Drain and close.** The stop and each final dispatch write are ordered by a fence held through SQLite commit. A stop that enters first keeps the job waiting at claim time or preserves queue ownership of registered inputs. Input reads run before the fence. The retirement commit transfers input ownership. Correction checks the dispatch gate again before planning and retains a queued row if stopped there.
- **Uploads.** `max_concurrent_uploads` limits bodies held in memory. A later upload waits before reading its body. The turn returns when the final owner ends, including cancelled validation that joins its thread and generation admission that continues under a shield.
- **Correction results.** A result lookup reads the actor's queue place before the stored job. An owner sees `correction_job_not_started` if registration has yet to appear in that view. The image routes conceal foreign jobs.
- **In-process outcomes.** The generation correction adapter waits for the owner of an automatic terminal job to finish writing its result evidence before reading the outcome. The existing correction shutdown deadline bounds this wait.
- **Closed event loops.** A pass that starts while its event loop shuts down can never finish. Waits and the release proof ignore it and the close forgets it.
- **Known window.** A generation that is closed after `release_inputs` and before its first stage ends `interrupted` under `interruption_policy: fail`. It is never run twice.

## Lock contention (2026-12-31)

One generation store on the Windows development disk, 4 MiB inputs, 12 s per phase, other test suites running on the machine. `busy_timeout_ms` was the committed 5,000 and no lock error occurred. Values are p50 / p95 / max in milliseconds.

| Operation | Store alone | 4 uploaders and a claimer | The same with `expire_next` re-reading due inputs |
|---|---|---|---|
| Small store write | 9.7 / 31.9 / 213 | 6.1 / 55.0 / 448 | 7.6 / 120.5 / 722 |
| `accept` | | 23.2 / 302.9 / 1,661 | 32.9 / 382.9 / 1,180 |
| `claim_next` | | 18.8 / 125.9 / 448 | 25.2 / 115.6 / 231 |
| `expire_next` | | | 22.5 / 171.2 / 507 |
| `position` | 5.8 / 25.6 / 99 | 1.5 / 9.9 / 47 | 2.0 / 9.9 / 110 |

Writers wait because a claim and an expiry read verify the input inside the write transaction. The server disk and inputs near the upload limit are not measured.
