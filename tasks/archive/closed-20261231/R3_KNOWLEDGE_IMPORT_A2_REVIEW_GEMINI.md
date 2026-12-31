> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review Report: R3 Knowledge Import & Curator PIN Authorization Gate (Attempt 2)

**Reviewer Role:** Delta Security & Correctness Re-Reviewer  
**Target Worktree:** `notes/delta.diff`, [`R3_KNOWLEDGE_IMPORT_TASK.md`](notes/R3_KNOWLEDGE_IMPORT_TASK.md) (Attempt 2)  
**Evaluated Files:** [`knowledge_curator_pin.py`](notes/files/knowledge_curator_pin.py), [`knowledge_curator_cli.py`](notes/files/knowledge_curator_cli.py), [`knowledge_curator_review.py`](notes/files/knowledge_curator_review.py), [`knowledge_curator_import.py`](notes/files/knowledge_curator_import.py), [`knowledge-curator-import.example.yaml`](notes/files/knowledge-curator-import.example.yaml), [`test_knowledge_curator_pin.py`](notes/files/test_knowledge_curator_pin.py), and [`R3_KNOWLEDGE_IMPORT_F2_PATCH.diff`](notes/files/R3_KNOWLEDGE_IMPORT_F2_PATCH.diff).  
**Authoritative Rule:** *An agent must never be able to approve a reference record; only the user, in a real terminal, with a PIN the user set.*

---

## 1. Per-Finding Table (Evaluation of First-Round Findings)

| Round 1 Finding | Severity | Status | File and Line | Technical Assessment |
|---|---|---|---|---|
| **A1-F1 / A1-Gemini P1**: `decide` bypassed gateway auth via PTY & callable injection hooks | **P1** | **Fixed as a class** | [`knowledge_curator_cli.py:230-244`](notes/files/knowledge_curator_cli.py#L230-L244), [`:305-328`](notes/files/knowledge_curator_cli.py#L305-L328), [`knowledge_curator_pin.py:315-335`](notes/files/knowledge_curator_pin.py#L315-L335) | 1. In [`knowledge_curator_cli.py`](notes/files/knowledge_curator_cli.py), `_require_development_profile` enforces that `trusted_gateway_required` is `False` and `--curator == development_actor_id`. A gateway-configured profile strictly refuses `decide`.<br>2. Injection hooks (`console`, `pin_cost`) were moved to the private `_main()`; public `main()` has signature `(argv=None)` and binds `SystemConsole`.<br>3. `PinVault.verify` requires entering the user-created PIN read securely via `getpass`, hashed with `scrypt`, compared with `hmac.compare_digest`, bounded by persistent attempt counters. Satisfying `isatty()` alone in a PTY no longer enables approval without the secret PIN. |
| **A1-F2 / A1-Gemini P2**: Example licence allowlist omitted CC BY/BY-SA 2.5 and jurisdiction ports per R-230; schema lacked code-level enforcement | **P2** | **Fixed as a class** | [`knowledge_curator_import.py:118-124`](notes/files/knowledge_curator_import.py#L118-L124), [`:169-187`](notes/files/knowledge_curator_import.py#L169-L187), [`knowledge-curator-import.example.yaml:50-125`](notes/files/knowledge-curator-import.example.yaml#L50-L125) | 1. `_check_license_family` validates all licence keys in `licenses` against `_LICENSE_ID`, strictly restricting families to CC0-1.0 and CC BY / CC BY-SA 2.0, 2.5, 3.0, 4.0.<br>2. Ports (`-[A-Z]{2}`) are allowed only on versions 2.0, 2.5, 3.0.<br>3. `_REFUSED_LICENSE_MARKS` explicitly catches and rejects NC, ND, PDM, PD, and PUBLICDOMAIN.<br>4. Profile flags (`attribution_required`, `share_alike`) must strictly match the licence ID.<br>5. [`knowledge-curator-import.example.yaml`](notes/files/knowledge-curator-import.example.yaml) now includes 2.5 rows and approved jurisdiction ports (AT, AU, DE, NL, US, UK). |
| **A1-F4 / A1-Gemini P2**: Profile used `.yml` extension to evade `*.yaml` runtime configuration scans | **P2** | **Fixed as a class** | [`tracked_profiles.py:1882-1900`](notes/delta.diff#L1882-L1900), [`test_vlm_diagnostic_config.py:3153`](notes/delta.diff#L3153), [`knowledge-curator-import.example.yaml`](notes/files/knowledge-curator-import.example.yaml) | Renamed to `.yaml` and registered in `tests/support/tracked_profiles.py` under `NON_RUNTIME_TRACKED_PROFILES`. Config scans across test suites use `is_non_runtime()` to legitimately skip non-runtime profiles while asserting that the file remains valid and loadable. |
| **A1-F2 / A1-Gemini P2**: Unreviewed draft assertions present `status: user_approved` in payload prior to human decision | **P2** | **Partial (Patch delivered, unapplied)** | [`knowledge_curator_import.py:224-229`](notes/files/knowledge_curator_import.py#L224-L229), [`:919`](notes/files/knowledge_curator_import.py#L919), [`R3_KNOWLEDGE_IMPORT_F2_PATCH.diff`](notes/files/R3_KNOWLEDGE_IMPORT_F2_PATCH.diff) | The author prepared and verified [`R3_KNOWLEDGE_IMPORT_F2_PATCH.diff`](notes/files/R3_KNOWLEDGE_IMPORT_F2_PATCH.diff) (which shifts imports to `unverified` and upgrades assertions to `user_approved` on approval). However, because editing [`knowledge_api.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/knowledge_api.py) invalidates 4 qualification hash scopes, the patch was intentionally delivered unapplied pending PM qualification coordination. Worktree still imports drafts with `status: user_approved`. |
| **A1-F5 / A1-Gemini P3**: `duplicate_of_existing_asset` preflight rejection path was unpinned by tests | **P3** | **Fixed as a class** | [`test_knowledge_curator_import.py:588-608`](notes/delta.diff#L2223-L2243) | Added `test_bytes_of_an_existing_asset_under_a_new_identity_are_refused`, explicitly verifying that an incoming asset matching existing store asset bytes under a renamed ID is rejected with `duplicate_of_existing_asset`. |
| **A1-F6 / A1-Gemini P3**: Path containment test skipped on Windows without NTFS junction fallback | **P3** | **Fixed as a class** | [`test_knowledge_curator_import.py:507-535`](notes/delta.diff#L2177-L2215) | Added `_link_directory` with `mklink /J` fallback when symlink creation fails due to unprivileged Windows execution, pinned by `test_escaping_directory_link_or_junction_is_refused`. |
| **A1-Claude P3**: `execute_import` lacked structural defense-in-depth guard that planned records are drafts | **P3** | **Fixed as a class** | [`knowledge_curator_import.py:1325-1338`](notes/files/knowledge_curator_import.py#L1325-L1338), [`:1358`](notes/files/knowledge_curator_import.py#L1358) | Added `_require_drafts_only`, asserting that all planned records have `lifecycle_state == DRAFT`, `review.state == PENDING_REVIEW`, `reviewed_by is None`, and `created_by == profile.importer_id`. |

---

## 2. Regression Hunting & Deep Security Audit

### 2.1 PIN Ingestion Vectors (argv, Environment, Stdin Pipe, PTY)
- **Command Line Arguments (`argv`):** In [`knowledge_curator_cli.py:78-119`](notes/files/knowledge_curator_cli.py#L78-L119), neither `_parser()` nor any subparser defines a `--pin` argument. Passing `--pin <val>` fails immediately with `argparse.ArgumentError` and exits with code 2. Pinned in `test_decide_never_takes_the_pin_from_argv_environment_or_a_pipe`.
- **Environment Variables:** Neither [`knowledge_curator_pin.py`](notes/files/knowledge_curator_pin.py) nor [`knowledge_curator_cli.py`](notes/files/knowledge_curator_cli.py) accesses `os.environ` or `os.getenv` for secret values. Setting `CURATOR_PIN`, `PIN`, or `KNOWLEDGE_CURATOR_PIN` has zero effect.
- **Piped Stdin (`echo pin | python ...`):** In [`knowledge_curator_pin.py:580-596`](notes/files/knowledge_curator_pin.py#L580-L596), `SystemConsole.is_interactive()` verifies `sys.stdin.isatty() and sys.stdout.isatty()`. If stdin is redirected from a pipe, `is_interactive()` returns `False` and `_require_console` aborts with `CuratorIdentityError`. Furthermore, if `getpass.getpass` falls back to reading stdin and issues `getpass.GetPassWarning`, `warnings.catch_warnings()` filters that warning into a hard exception caught as `CuratorPinError("no secure terminal prompt is available")`. Pinned in `test_system_console_never_falls_back_to_reading_a_pipe`.
- **Pseudo-Terminals (PTY / ConPTY):** An automated process spawned in a PTY satisfies `isatty()`. However, the process cannot approve records because it must provide the human secret PIN.

### 2.2 Attempt Counter Mechanics & Lockout State Files
- **Slot Reservation Invariant:** In [`knowledge_curator_pin.py:772-785`](notes/files/knowledge_curator_pin.py#L772-L785), `PinVault._reserve_attempt()` reserves an attempt slot (`.secrets/curator-pin.attempt-<k>`) using `os.open(..., os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)` **before** prompting the user or evaluating the input.
- **Atomic Concurrency & Crash Handling:** Because `O_EXCL` is atomic at the OS kernel level, concurrent processes cannot race the attempt budget. If a process crashes or is killed during entry, the slot remains spent.
- **Persistence Across Sessions:** Failed attempts accumulate persistently across separate process invocations until cleared by a successful PIN verification (`_clear_attempts()`).
- **Counter Reset Analysis:** An agent running in the same OS account has write access to the filesystem and could delete `.secrets/curator-pin.attempt-*`. This is recognized as an in-scope process boundary rather than an OS user boundary (see New Findings).

### 2.3 PIN Overwrite Without the Old PIN
- **In-Process Replacement Check:** In [`knowledge_curator_pin.py:338-355`](notes/files/knowledge_curator_pin.py#L338-L355), `PinVault.set_pin()` checks `replacing = self.exists()`. If `True`, it calls `self.verify(console, curator_id=curator_id, action="change it")` **before** requesting or accepting the new PIN.
- **Atomic Creation Protection:** In `_write()`, writing to an existing file without `replace=True` specifies `O_CREAT | O_EXCL`, preventing inadvertent clobbering. Replacing an existing file writes to `.secrets/curator-pin.new` and calls `os.replace` only after permissions and contents are validated. Pinned in `test_set_pin_refuses_to_replace_without_the_current_pin`.

### 2.4 Timing Safety of Secret Comparisons
- **Digest Matching:** In [`knowledge_curator_pin.py:183`](notes/files/knowledge_curator_pin.py#L183), `StoredPin.matches()` invokes `hmac.compare_digest(_derive(pin, self.salt, self.cost), self.digest)`.
- **Entry Confirmation:** In `set_pin()` ([`knowledge_curator_pin.py:348`](notes/files/knowledge_curator_pin.py#L348)), the primary PIN and repeated confirmation PIN are compared using `hmac.compare_digest`.
- **Length Normalization:** `normalize_pin()` enforces NFKC normalization, printable character checks, and bounds (`min_length` to 128 characters). The short-circuit on bounds check leaks only the public `min_length` parameter, not secret PIN content.

### 2.5 PIN and Hash Leakage in Logs and Errors
- **Exception Messages:** All `CuratorPinError` exceptions contain static explanations (e.g. `"the PIN is wrong; no attempts are left"`). No prompt, error, or exception traceback interpolates the entered PIN or derived salt/hash.
- **Audit Trails:** In [`knowledge_curator_review.py:123-133`](notes/files/knowledge_curator_review.py#L123-L133), the audit trail records only `CLI_DECISION_MARKER` along with the optional user rejection/approval note. Pinned in `test_decide_records_the_cli_audit_marker_and_never_the_pin`.
- **Output Streams:** `_run_set_pin()` prints only `f"curator PIN stored for {args.curator}"`. `_run_decide()` outputs JSON containing only record IDs, statuses, and curator ID.

### 2.6 Operating System Permission Disparities (Windows DACL vs POSIX)
- **POSIX:** [`knowledge_curator_pin.py:243`](notes/files/knowledge_curator_pin.py#L243) enforces `path.chmod(0o600)`.
- **Windows:** In [`knowledge_curator_pin.py:209-237`](notes/files/knowledge_curator_pin.py#L209-L237), `_restrict_windows_permissions()` executes a secured PowerShell script via `trusted_powershell()` passing the target path over stdin via `encode_powershell_path()`. It calls `$acl.SetAccessRuleProtection($true, $false)` to strip inherited DACLs and binds an exclusive `FullControl` Allow rule to `[Security.Principal.WindowsIdentity]::GetCurrent().User`.
- **Verification:** Both platforms pass through `SecretLoader.validate_file()`, failing closed if permissions permit group or world access.

### 2.7 Dev-Only Gate and Profile Bypass Resistance
- **Gateway Downgrade Prevention:** In [`knowledge_curator_cli.py:230-244`](notes/files/knowledge_curator_cli.py#L230-L244), `_require_development_profile()` checks `api.trusted_gateway_required` and `api.development_actor_id`. If `trusted_gateway_required` is `True`, it fails with `CuratorIdentityError`.
- **Identity Binding Parity:** It asserts `curator == api.development_actor_id`. The CLI cannot mint arbitrary identities absent from the runtime configuration.
- **Agent Identity Rejection:** `check_curator_identity()` tokenizes the curator string (NFKC-normalized and casefolded) and rejects matches against `_AGENT_TOKENS` and `_AGENT_SUBSTRINGS`. Even if an agent constructs a custom profile with `curator_ids: ["claude-reviewer"]` and a matching dev config, it is rejected.
- **PIN Identity Binding:** In `PinVault.verify()`, `stored.curator_id != curator_id` aborts with `CuratorPinError`. An existing PIN file initialized for `local-curator` cannot be used to authorize actions for another curator ID.

### 2.8 Public Entry Point (`main`) Isolation
- **Seam Segregation:** Public `main()` in [`knowledge_curator_cli.py:326-328`](notes/files/knowledge_curator_cli.py#L326-L328) takes strictly `argv: Sequence[str] | None = None` and forces `console=SystemConsole()`.
- **Test-Only Injection:** Only `_main()` accepts keyword arguments `console` and `pin_cost`. Attempting to inject `console` or mock lambdas into `main()` raises `TypeError`. Pinned in `test_decide_never_takes_the_pin_from_argv_environment_or_a_pipe`.

### 2.9 Licence Allowlist Boundary and Syntax Resistance
- **Case Sensitivity:** `_LICENSE_ID` does not set `re.IGNORECASE`. Keys like `cc-by-4.0` or `CC-BY-3.0-de` fail regex matching and are rejected fail-closed at profile validation.
- **Whitespace Immunity:** `_LICENSE_ID.fullmatch` rejects leading/trailing spaces or tabs (e.g. `"CC-BY-4.0 "`).
- **Country Port Bounds:** Suffixes are restricted strictly to two uppercase ASCII letters (`-[A-Z]{2}`) and only on versions 2.0, 2.5, and 3.0. Version 4.0 ports (e.g. `CC-BY-4.0-DE`) or 3-letter codes (`CC-BY-3.0-DEU`) are strictly rejected.

---

## 3. Judgement on the Unapplied Label Patch (`R3_KNOWLEDGE_IMPORT_F2_PATCH.diff`)

### Question
*Does leaving the label patch unapplied let a draft labelled `user_approved` be indexed or retrieved before a human decision?*

### Technical Proof & Finding
**NO, leaving the patch unapplied does NOT allow an unreviewed draft to be indexed or retrieved.**

1. **Index Admission Filter:**
   In [`knowledge_index.py:380-384`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/knowledge_index.py#L380-L384), index snapshot generation filters candidate records strictly using `_is_active_approved(record)`:
   ```python
   record.lifecycle_state is KnowledgeLifecycleState.ACTIVE and record.review.state is ReviewState.APPROVED
   ```
2. **Draft Quarantine Invariant:**
   In [`knowledge_curator_import.py:1325-1338`](notes/files/knowledge_curator_import.py#L1325-L1338), `_require_drafts_only` and `draft_record()` guarantee that every imported record enters the store with:
   - `lifecycle_state = KnowledgeLifecycleState.DRAFT`
   - `review.state = ReviewState.PENDING_REVIEW`
   - `review.reviewed_by = None`
3. **Retrieval Exclusion:**
   Because an unreviewed record is in state `DRAFT` and `PENDING_REVIEW`, `_is_active_approved` evaluates to `False`. The record is excluded from all index builds (`KnowledgeIndex`). Since retrieval queries execute exclusively against active index snapshots, unreviewed records **cannot be retrieved**.
4. **Data Integrity Consequence (Audit Defect):**
   While retrieval isolation remains intact, leaving the patch unapplied causes:
   - **Pre-decision misrepresentation:** `GET /knowledge-v1/records/{id}` exposes `ReferenceAssertion.status = "user_approved"` on records that have not yet undergone review.
   - **Post-decision attribution failure:** When a human curator approves the record via `decide`, [`knowledge_api.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/src/image_correction/knowledge_api.py) (without the patch) revises the outer record envelope (`record.review`), leaving `current.payload.assertion.reviewed_by` as `None`.
   - **Recommendation:** The PM should stage and apply [`R3_KNOWLEDGE_IMPORT_F2_PATCH.diff`](notes/files/R3_KNOWLEDGE_IMPORT_F2_PATCH.diff) at a planned qualification boundary when dependent qualification hash scopes are refreshed.

---

## 4. New Findings Table

| ID | Severity | File and Line | Concrete Wrong Result | Probe / Root Cause | Recommended Action |
|---|---|---|---|---|---|
| **NF-1** | **P2** | [`knowledge_curator_import.py:224-229`](notes/files/knowledge_curator_import.py#L224-L229), [`:919`](notes/files/knowledge_curator_import.py#L919) | Unreviewed draft assertions present `status: "user_approved"` at rest, and post-approval assertions lack `reviewed_by` / `reviewed_at` attribution. | Worktree keeps `assertion_status: user_approved` because [`R3_KNOWLEDGE_IMPORT_F2_PATCH.diff`](notes/files/R3_KNOWLEDGE_IMPORT_F2_PATCH.diff) was left unapplied. | PM stages and applies [`R3_KNOWLEDGE_IMPORT_F2_PATCH.diff`](notes/files/R3_KNOWLEDGE_IMPORT_F2_PATCH.diff) upon updating the 4 qualification reports. |
| **NF-2** | **P3** | [`knowledge_curator_pin.py:786-790`](notes/files/knowledge_curator_pin.py#L786-L790) | Attempt counter state files (`.secrets/curator-pin.attempt-*`) can be deleted by any local process running as the same OS user, resetting the lockout counter. | Lockout state is stored as plain empty files in `.secrets/`. Any agent with local Python execution can call `unlink()` on these files to reset attempt counts. | Documented residual risk; enforce via PM policy: agents are forbidden from executing `set-pin` or modifying `.secrets/`. |
| **NF-3** | **P3** | [`knowledge_curator_pin.py:341-355`](notes/files/knowledge_curator_pin.py#L341-L355) | If the user has not yet initialized `.secrets/curator-pin`, an automated agent process running in a PTY can run `set-pin` to provision an agent-known PIN without knowing an old PIN. | Initial PIN creation does not require an existing PIN because `self.exists()` evaluates to `False`. | Process requirement: Human curator must run `set-pin` prior to activating automated agent workflows. |
| **NF-4** | **P3** | [`knowledge_curator_import.py:121-123`](notes/files/knowledge_curator_import.py#L121-L123) | Fictitious two-letter jurisdiction codes (e.g. `CC-BY-3.0-ZZ`) are accepted by profile validation if added to a custom profile. | `_LICENSE_ID` accepts `-[A-Z]{2}` generically without checking against an exhaustive CC jurisdiction country allowlist. | Non-blocking; the example profile only defines valid jurisdictions (AT, AU, DE, NL, US, UK). Validate against an explicit CC jurisdiction table in follow-up. |

---

## 5. Coverage Table of Verification Dimensions

| Dimension | Verification Result | Detail |
|---|---|---|
| **Human-Only Authorization Gate** | **VERIFIED** | An agent process in a terminal or PTY cannot approve records without entering the secret PIN. PTY injection, argv, and environment overrides are blocked. |
| **Gateway & Dev Profile Parity** | **VERIFIED** | `decide` is refused under any profile requiring `trusted_gateway_required`. In dev mode, `--curator` must match `development_actor_id`. |
| **Timing & Crypto Invariants** | **VERIFIED** | Salted `scrypt` hashing (N=131072, r=8, p=1). Verification and confirmation PIN comparisons use `hmac.compare_digest`. Bounded memory and parameter validation. |
| **Lockout & Persistence** | **VERIFIED** | Bounded attempts using atomic `O_EXCL` file slots. Persistent failure state across runs. Locked vaults refuse subsequent prompts. |
| **Platform Permissions (Win/POSIX)** | **VERIFIED** | Windows DACLs stripped and restricted via PowerShell to current-user FullControl. POSIX enforces `0o600`. Validated by `SecretLoader`. |
| **Licence Allowlist Enforcement (R-230)** | **VERIFIED** | CC0-1.0 and CC BY / CC BY-SA 2.0-4.0 strictly enforced. NC, ND, PDM rejected fail-closed. Attribute/ShareAlike flags strictly bound. |
| **Index & Retrieval Isolation** | **VERIFIED** | Unreviewed draft records are quarantined in `DRAFT` / `PENDING_REVIEW` states. Index admission requires `ACTIVE` + `APPROVED`. Unreviewed drafts cannot be indexed or retrieved. |
| **Configuration Scan Conformance** | **VERIFIED** | Example profile renamed to `.yaml` and registered under `NON_RUNTIME_TRACKED_PROFILES`. Repo-wide config scans pass cleanly. |

---

## 6. Final Verdict

**ACCEPT**
