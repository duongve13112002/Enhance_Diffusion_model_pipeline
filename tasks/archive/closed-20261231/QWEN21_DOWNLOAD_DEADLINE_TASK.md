> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Qwen-Image-2.1 Metadata Acquisition Deadline Gate

## Task brief

- **Task name:** Q21-DOWNLOAD-DEADLINE.
- **Responsible role:** AI Engineer/Developer with PM coordination for shared artifact code and independent QA.
- **Task difficulty and assigned model:** Hard; proposed GPT-6 Sol. Runtime assignment/effort must be confirmed by PM before implementation.
- **Reasoning effort and reason:** Proposed `high`; cross-platform child termination, shared Hub constants and stale artifact-lock recovery have failure and leakage risks.
- **Objective:** Make explicitly enabled Qwen metadata acquisition terminate within validated project-local time and lock bounds, including an overall wall-clock deadline.
- **Current status:** `PLANNING`; read-only installed-source inspection completed after QA identified an unbounded whole-download path. No runtime edits or network calls were made for this task.
- **What was already done:** The Qwen package profile has `allow_network`/`download_missing`, but `ensure_qwen21_metadata` constructs `ArtifactBootstrapper` with hidden lock timing defaults. `HuggingFaceHubDownloader.download` calls Hub `hf_hub_download` without explicit timeouts or a whole-operation deadline.
- **Scope and affected files:** After PM coordination, Qwen-specific profile/settings/tests plus the minimum shared `model_artifacts.py` downloader/bootstrap surface required for bounded timing. Preserve other provider behavior and local-first verification. Do not change active FLUX hashes/config while its live reports are being refreshed.
- **Expected output:** Explicitly configured metadata HEAD timeout, GET read-idle timeout, total operation deadline, lock wait/stale/poll timing and safe child/lock/staging cleanup; deterministic offline tests and Windows/Linux CI.
- **Acceptance criteria:** A hung HEAD, GET/read-idle, retry loop, lock wait and stalled child all stop within the configured total deadline plus measured teardown tolerance, without secret output, system cache/temp writes or surviving process. A fresh next attempt must either recover safely or fail with a precise bounded lock/setup error. A successful pinned download remains hash verified. No test may use the real Qwen secret or multi-gigabyte files.
- **Constraints and security cautions:** No user-home/global cache, process leak, unpinned dependency update or broad filesystem cleanup. Preserve R1 artifact behavior and concurrent service capacity. PM approval/coordination is required before touching shared bootstrap files.
- **What must not be repeated:** Do not label socket idle timeout as a whole-download deadline or rely on undocumented Hub parameters.

### Configuration impact

Proposed schema version 2 for `configs/qwen21-package.example.json` and `Qwen21PackageSettings`:

| Setting | Meaning and validation | Example value (proposal; PM to approve) |
|---|---|---|
| `metadata_etag_timeout_seconds` | Positive finite float passed to pinned Hub `hf_hub_download(etag_timeout=...)`; override imported `HF_HUB_ETAG_TIMEOUT` under the existing scoped global Hub lock to prevent ambient precedence. | 10 |
| `metadata_read_timeout_seconds` | Positive integer for Hub 1.31.0 `HF_HUB_DOWNLOAD_TIMEOUT`, scoped to the child/acquisition only. This is a socket read-idle timeout. | 30 |
| `metadata_total_deadline_seconds` | Positive finite wall-clock deadline around the entire metadata bootstrap in an owned subprocess, including retries and local copy/hash/promotion; must exceed the configured lock wait and cleanup allowance. | 180 |
| `metadata_lock_timeout_seconds` | Positive finite lock-wait bound passed to `ArtifactBootstrapper.lock_timeout_seconds`. | 20 |
| `metadata_stale_lock_seconds` | Positive finite heartbeat stale threshold passed to `ArtifactBootstrapper.stale_lock_seconds`; safe recovery is conditional on confirming owner termination and exact manifest lock identity. | 30 |
| `metadata_lock_poll_seconds` | Positive finite interval passed to `ArtifactBootstrapper.lock_poll_seconds`, less than lock timeout. | 0.1 |

The existing `allow_network`, `download_missing`, `authentication`, `token_path` and project-local destinations remain required. Future large component acquisition needs its own explicit total deadline/profile values; metadata values must not be silently inherited for a 14.63 GB operation. No model/device/precision/inference/concurrency quality setting changes are proposed in this timing slice.

## Installed-source evidence and design constraints

- Current project `.venv` has `huggingface-hub 1.31.0`. Its `hf_hub_download` signature accepts `etag_timeout: float` but has no total-download deadline argument. Its file download source uses `HF_HUB_DOWNLOAD_TIMEOUT` for streamed GET timeout and has internal retries. The constant is initialized from the environment at import; the function can override its `etag_timeout` argument from `HF_HUB_ETAG_TIMEOUT` when that constant differs from the library default. A configured time value therefore needs a scoped constant patch or an isolated process environment, not just a caller argument.
- Current `ArtifactBootstrapper` accepts `lock_timeout_seconds`, `stale_lock_seconds` and `lock_poll_seconds`, but Qwen metadata acquisition does not pass them. Its lock deadline bounds waiting only; it does not bound a download after lock acquisition.
- A HEAD timeout and GET read-idle timeout cannot bound an indefinitely progressing transfer or repeated retry sequence. The overall deadline must be enforced by a parent-owned process supervisor. The child must run the same project `.venv`, use a validated project root and project-local cache/temp environment, and be terminated with its process tree on Windows or Linux. Reuse an existing project process-ownership adapter where suitable.
- Forced child termination can leave an exact manifest lock or staging tree. Recovery must resolve and validate the exact manifest-scoped paths, confirm the child is terminated, then either safely reclaim only its owned token/staging path or wait a separately bounded stale threshold. Never delete a broad model/cache directory or a lock owned by another live process. Report timeout and recovery separately.
- Existing Hub environment/cache scoping and redacted credential handling must remain in force. Do not export a real token through process arguments or logs; Python code loads a configured ignored `.secrets` file only inside the child when authenticated mode is enabled.

## Required tests and audit

1. Profile schema validation and non-default override for every proposed timing field; reject zero, negative, NaN, infinity, bool-as-number and inconsistent total/lock bounds.
2. Fake Hub module asserts effective `etag_timeout` and scoped GET read-timeout constant; after success/failure, prove original module constants and environment are restored.
3. Process-owned fake downloader cases: HEAD hang, streamed GET that periodically yields bytes forever, fixed internal retries and lock contention. Assert wall deadline, child/process-tree exit, bounded lock/staging state and exact error code.
4. Offline local verified package succeeds without network or child startup even when download policy is disabled. Missing package with disabled network fails promptly.
5. Two simultaneous callers cannot corrupt a manifest or remove a live peer's lock. Exercise Windows and Ubuntu CPU CI with project-local fake artifacts.
6. Row-by-row Configuration audit in this task after implementation, plus changed-path Ruff, Flake8, strict mypy, focused/adjacent tests and full CI before merge.

## Completion report

- **Work completed:** Read-only installed `huggingface_hub` and project bootstrap timeout inspection; this is a proposal for the next implementation task.
- **Result and evidence:** QA's P2 is confirmed: current socket/HEAD defaults and artifact lock defaults do not enforce a configurable whole-acquisition deadline.
- **Important changes and reasons:** No runtime/profile/test code changed in this planning task; the proposed schema separates read-idle, HEAD, lock and total deadlines.
- **Problems, risks and remaining work:** Parent-owned process termination and exact stale-lock cleanup need implementation/QA. A Qwen package slice cannot be accepted with the present unbounded acquisition path.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime value changed in this read-only inspection | Not applicable | Installed-source inspection only | Proposed above | Tests specified above, not run | Not applicable |

## Handoff

- **Current status:** `PLANNING`; QA P2 confirmed, no shared artifact edits started.
- **What was already done:** Inspected exact Hub 1.31.0 signature/constants and existing artifact lock/downloader source; proposed explicit timing schema and CPU failure matrix.
- **What the next agent must do:** PM coordinates after FLUX report refresh, assigns shared-code owner/QA, approves timing profile values and implements a project-local wall-deadline process supervisor with safe lock recovery.
- **What must not be repeated:** Do not treat `etag_timeout`, socket read timeout or lock wait as total deadline; do not restart a killed download by clearing broad caches; do not claim metadata acquisition is bounded in the current package slice.
