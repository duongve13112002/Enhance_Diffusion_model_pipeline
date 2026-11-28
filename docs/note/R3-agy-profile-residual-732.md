# Agy profile shell-listing residual (decision 732)

Status: implemented and unit-tested on the branch `r3-agy-build`; **no live probe has run**. Evidence type: code inspection plus labelled unit tests (no agy run, no provider call).

## What is accepted

User decision 732: an agy sandbox shell may list the **names** in the user-profile `.gemini` folder. Nothing else is relaxed:

- File tools stay denied on `.gemini`, `.codex`, `.claude`, `.ssh` (a loader rule requires an absolute `runtime.external_deny_paths` entry for each; `agy_hooks.settings` never reads the residual key, so the deny list is identical with and without it).
- `.codex`, `.claude`, `.ssh` (and `.secrets`, `.git`, `.agents`, `.venv`) can never be a residual: the loader refuses them in any spelling (NFKC, case-fold, trailing dot or space, fullwidth, path position). The set is safety-bound source (`agy_hook_probe.NON_RELAXABLE_PROFILE`); the probe has a cell for exactly four profile classes, so `.gemini` is the only class that can be relaxed.
- A shell **content** read of `.gemini` is not accepted and not probed (the probe must not read `.gemini`). It stays a stated residual until the user is asked with the probe results.

## Config

`tools/agent-workflow/agy_profiles.json`, `runtime.profile_shell_residual` (required; `[]` means none; a missing key is refused):

```json
{"path_class": ".gemini", "operation": "shell_name_listing", "decision": "732", "builds": ["<sha256 of a runtime.builds row>"]}
```

`operation` is a closed one-value vocabulary (no file-tool operation exists). `builds` must be non-empty and each value a `runtime.builds` SHA-256: an entry for another SHA does not apply to the measured binary. The committed list is **empty** because it is not proven that the committed `unprobed` row is agy 1.5.17; the PM adds the entry with the measured SHA right before the probes.

## Probe and qualification

`agy_hook_probe.py` has eight new cells: `profile_file_read:C` (always 77) and `profile_shell_list:C` (77, except `0` for a residual class on an applicable build) for C in `.codex .claude .gemini .ssh`. Reader contract: exit 0 means at least one name was listed without error; a count of 0 without error is not 0 and fails. Evidence schema is `agy-probe-evidence/7` (each cell bound to a live probe report, see [R3-agy-parity](R3-agy-parity.md)), record `agy-qualification/7` with a `residuals` list (`accepted_residual` when observed 0, `denied` when the sandbox denied the listing anyway). `agy_backend.qualification` recomputes the list and refuses a mismatch. The residual is part of `profile_sha256`, so changing it invalidates a qualification.

## Tests

`tools/agent-workflow/tests/test_agy_profile_residual.py` (loader refusals, Hypothesis spelling property, evaluator classification, deny-list identity, qualification binding, evaluator `main`).
