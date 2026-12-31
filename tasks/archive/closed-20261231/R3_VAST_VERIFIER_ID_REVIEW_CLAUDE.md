> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 Vast verifier id: review (Claude Opus 5.5, effort medium)

Reviewer only (decision 243). Scope: the staged `config.py` verification rule, `render_vast_profile`, their tests in `tests/unit/test_vast_host.py`, `configs/README.md`. I did not write this fix.

## Verdict: RETURN (one P2)

The rendered Vast profiles are correct: the 2B default stays the same, and the 27B profile binds the alias, the descriptor and the verifier to `qwen38-27b`. However, the new config rule compares only the **id strings** (`verification.model_id` against each `descriptor.model_id`). It never checks that the id is the artifact the `vision` connection serves. A hand-edited profile can therefore record a 27B verifier while the 2B model judges.

## Findings

### F1 (P2, identity and binding): verifier id is not bound to the served artifact
- **Where:** `src/image_correction/config.py:6348-6388` (`validate_verification_selection`, qwen branch). Consumers: `visual_composition.py:773-777` (`verifier_model_id=selection.model_id`, with no artifact check) and `vlm_selection.py:299-303` (the verifier stage skips `descriptor.require_supported`).
- **Steps (reproduced):** `.tmp/vast-verifier-review/probe/test_probe_verifier_id.py::test_p1...`
  1. `render_vast_profile(dev.yaml, l40s, model_id="qwen35-2b")`.
  2. Change only the descriptor's `model_id` and `verification.model_id` to `qwen38-27b`. The descriptor's family, variant and hashes, and the whole `vision` block (alias, GGUF, sha256), stay 2B.
  3. Run `load_runtime_settings`.
- **Observed:** the profile loads (`P1 ACCEPTED: qwen38-27b qwen35-2b Qwen3.5-2B-UD-Q2_K_XL.gguf`). The verifier calls the vision connection with wire model `qwen35-2b` (`qwen_client.py:1347`), so the 2B model judges, while `VisualVerifierSettings.verifier_model_id`, and with it the evidence and qualification records, says `qwen38-27b`.
- **Reachability (reasoned):** planner and prompt-enhancer calls run `require_supported` and would refuse this descriptor (family and variant do not match `registry[qwen38-27b]`). The verifier stage carries no descriptor (`vlm_selection.py:299-303`), so a run that reaches verification without a role call reaches the mislabel. Examples: generation without enhancement, and standalone verification or qualification.
- **Expected:** the brief's acceptance says no path accepts a mismatch, and the verifier id must equal what the alias and every bound descriptor *resolve to*. Load must refuse.
- **Class sweep:** the same class existed before the fix with ids reversed (served 27B, alias `qwen38-27b`, descriptor and verifier `qwen35-2b`), and the old check accepted it too. The fix widened the accepted ids without closing the class.
- **Minimal fix:** in the qwen branch with a `vision` section, take `approved = APPROVED_VLM_GGUF_IDENTITIES[selection.model_id]`, then:
  - (a) Run `descriptor.require_supported(vision)` for every bound descriptor at load. This already checks the descriptor's family, variant, quantization and hashes against the registry and against `vision`'s sha256 values.
  - (b) When `vision.gguf_sha256` or `vision.mmproj_sha256` is set, require them to equal `approved.model_sha256` and `approved.projector_sha256`.

  Add a refusal test for P1 and for its reverse (27B served, 2B labels).

## Checked without findings
- Unregistered, filename-shaped, case and Unicode variants: `QWEN38-27B`, fullwidth `ｑ` and U+2010 hyphen are refused (probe P2). `'qwen38-27b '` loads because `FrozenConfigModel` sets `str_strip_whitespace=True` (`config.py:434`), which yields the canonical id. Not a defect.
- `render_vast_profile` (`vast_host.py:1537-1540`): `_replace_block_values` requires exactly one `  model_id:` line between `\nverification:\n` and `\nservice_profile:`. `dev.yaml:3-9` matches this. The indented Claude `verification:` is not matched.
- `APPROVED_QWEN_MODEL_ID` uses: I accept the task's sweep. `cli.py:669` selects the manifest by `vision.model_alias`, which matches the registry id in both rendered profiles. I found no stale `qwen35-2b` label on a 27B result through the rendered profile. F1 needs a manual edit.
- Out of scope, noted: the `assert self.qwen_prompt_contract is not None` at `config.py:3139` sits behind the earlier `qwen != (contract is not None)` refusal and only narrows the type. Not a defect.
- `configs/README.md`: the text matches the code. If F1 is fixed, update it to describe artifact binding.

## Tests and mutants
| Check | Result |
|---|---|
| `int_delta_tests.ps1`: `test_vast_host*`, `test_config*`, `test_vlm_selection*` (`-n 2`) | 721 passed, 3 skipped (no symlinks; Linux process groups) |
| Probes P1 and P2 (scratch) | P1 accepted the mismatch (F1); P2: 4/4 variants handled as above |
| M1: revert to `!= APPROVED_QWEN_MODEL_ID` | killed (5 failed) |
| M2: disable the bound-descriptor inequality check | killed (3 failed) |
| M3: drop the `verification.model_id` rewrite in `render_vast_profile` | killed (8 failed) |
| ruff, mypy | `not_run`: no suspicion (decision 111) |
| Full suite, `test_vast_kit*` | `not_run`: outside scope; CI is canonical |

## Coverage
| Dimension | Result |
|---|---|
| Correctness of the id rule | F1 |
| Edge cases (case, Unicode, whitespace, unregistered) | no finding |
| 2B dev profile unchanged | no finding (`test_dev_yaml_keeps...`, 2B render test) |
| 27B profile consistent | no finding |
| Evidence binding of the verifier id | F1 (only through a hand-edited profile) |
| Security and secrets | no finding (no secret paths touched) |
| Configuration audit | row present; F1 makes the validation in its row incomplete |
| Lifecycle | not applicable (config-only change) |
| Tests | the refusal tests kill all 3 mutants; no test covers the P1 mismatch |
| Docs | README is accurate for the current code |

Scratch: mutant trees and basetemps deleted. The probe file is kept at `.tmp/vast-verifier-review/probe/` as cited evidence.
