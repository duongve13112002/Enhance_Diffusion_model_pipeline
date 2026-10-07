"""R3-A3 off mode is byte-identical to the base commit (AC1, invariant I1; T8).

The digests below were computed from the base commit ``6eb159b`` bytes, not from this
branch: its ``src``, ``configs`` and ``tests`` were extracted with ``git archive`` and
run in isolation (import origin asserted inside the base tree). The same computation on
this branch gives the same digests, which these tests pin:

* ``runtime_config_sha256`` of every tracked profile that declares a ``references``
  block (the sglang example fails to load at base and here, a known pre-existing
  failure outside A3);
* the review bundle, the pre-editor outcome and the no-op outcome of the existing
  ``test_correction_gate`` edit and no-op fixtures, which run the coordinator with no
  automatic reference stage.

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
    "configs/dev.yaml": "7014ea22c1823d0cdf8e8fa83186eba533f35789f0ac372e3861593c8636b8f3",
    "configs/linux-h200.yaml": "334ecc1d8b570ae449300bcb8041fbd81f5699ace7e35587a83d7a51e0014039",
    "configs/services/correction.example.yaml": (
        "66c5cff981d2cc92cc238d3f965ca93264af96c5029059b90173f3a12b150855"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "8e9196a6de980437168db17d2adc0ea5646a22c652426e2f1057566ac6677955"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "b4a10a8d26e02ee662a06c1b164c92206b857126b3ecaa988d2f1402b971db02"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "112c962eca378a213a4b9e34d46ed6010d7bdbc1b30211cb58b12b8e79db88ff"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "eab45342a6f633376d34b3f04f8075728ac948b593ef069411d787a711332681"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "f622c0a84f7974e962dad9729b1bac9b7dacb1abc9e099e9c2bd92c7bf13da2a"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "d4d9319dfe6323d9e076989a89c7db0f9491fcb492bffcbdd34860fabdc13d8e"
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
