"""R3-A3 off mode is byte-identical to the base commit (AC1, invariant I1; T8).

The profile digests were computed from integration parent ``4d3bee1`` by exporting
``src`` and ``configs`` with ``git archive`` and asserting the isolated import origin.
Field attribution and commands are in tasks/R3_INTEGRATION_TASK.md, A3 reconciliation.
The gate-fixture digests retain their original ``6eb159b`` baseline. These tests pin:

* ``runtime_config_sha256`` of every tracked profile that declares a ``references``
  block (the sglang example fails to load at base and here, a known pre-existing
  failure outside A3);
* the review bundle, the pre-editor outcome and the no-op outcome of the existing
  ``test_correction_gate`` edit and no-op fixtures, which run the coordinator with no
  automatic reference stage.

GEN-QI21 adds explicit disabled generation policies to dev/Linux; their new profile
pins and the 415b9b7 base comparison are recorded in tasks/R3_GEN_QI21_TASK.md.

A deliberate profile or gate-fixture change outside A3 updates these pins in its own
change set, with the same base-versus-head computation.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from test_correction_gate import ScriptedAuditor, _coordinator, _gate_invocation

from image_correction.config import ConfigurationError, load_runtime_settings
from image_correction.reviewed_authorizations import runtime_config_sha256

ROOT = Path(__file__).resolve().parents[2]

BASE_PROFILE_DIGESTS = {
    "configs/dev.yaml": "f1639a94f62a65b00efd22e7c72b59b06af0f4dd691037d469cded87fb2eee8e",
    "configs/linux-h200.yaml": "57f410a4cce9afea987e346db70ea063376d40d9ddb4c3122db1e1190d576627",
    "configs/services/correction.example.yaml": (
        "6baf684fa3954685f9b312aea8849ebd934f7a1fefeca4ec987181bf90d8f631"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "84638aeab7e8d0d02eb0c5e0019175282bdab580ff9e64f27c948ff69fc194c5"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "33d5661ed3e83b7e3028df20778adfbf87123f2d2200d2682799891ce7f55a63"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "afb012ff9ebdcdbcbf4a3369b6c0b661c9f938c607b24a88bf8edf8436e72dec"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "273e064e2a9afe4f0a0ae87a9f1fb7704830431cd821b20598cabdb4839d3aec"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "a5aca140bedacf55e232d08fc9c8bdc9cbc14a6adc437170ad7b3d9bd443bca8"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "402907441d8b6bf2b8b123b591940309ce5957535c93138732c77f0e5f1f4e17"
    ),
}
# Base bytes of the existing gate fixtures (no automatic reference stage composed).
BASE_EDIT_BUNDLE = "e4bdfdcb036e5655ee13e00ba231bda5d59714cd6ac529e91013e94910535820"
BASE_EDIT_OUTCOME = "d7eaaf40ea66f8c2d3a6b70fd20dc0228fed9c4e2044440c2d52a61ed5e07812"
BASE_NO_OP_OUTCOME = "b4984302cfcf74433c79f069776544a56ae7b457b4a2201ba3e45838a36e8dd0"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.mark.parametrize("profile", sorted(BASE_PROFILE_DIGESTS))
def test_off_mode_profile_digests_equal_the_base_bytes(profile: str) -> None:
    resolved = load_runtime_settings(profile, ROOT)
    correction = resolved.settings.correction
    assert correction is not None and correction.references is not None
    # The new switches are declared in the profile, yet off mode keeps the base digest.
    assert correction.references.mode == "off"
    assert correction.references.synthesize_absent_add is False
    assert correction.references.synthesize_mismatch_edits is False
    assert runtime_config_sha256(resolved) == BASE_PROFILE_DIGESTS[profile]


def test_the_pre_existing_sglang_profile_failure_is_unchanged() -> None:
    with pytest.raises(ConfigurationError):
        load_runtime_settings("configs/external-sglang-qwen-image-2-1.example.yaml", ROOT)


@pytest.mark.asyncio
async def test_off_mode_gate_bytes_equal_the_base_bytes(tmp_path: Path) -> None:
    edit = await _coordinator(ScriptedAuditor(mode="edit")).run(_gate_invocation(tmp_path))
    assert edit.review_bundle is not None
    assert _sha256(edit.review_bundle.model_dump_json()) == BASE_EDIT_BUNDLE
    assert _sha256(edit.model_dump_json()) == BASE_EDIT_OUTCOME
    no_op = await _coordinator(ScriptedAuditor(mode="no_op")).run(_gate_invocation(tmp_path))
    assert _sha256(no_op.model_dump_json()) == BASE_NO_OP_OUTCOME
