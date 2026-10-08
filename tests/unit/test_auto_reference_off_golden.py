"""R3-A3 off mode is byte-identical to the base commit (AC1, invariant I1; T8).

The profile digests were computed from accepted SQLite parent ``54898a4`` by exporting
``src`` and ``configs`` with ``git archive`` and asserting the isolated import origin.
Comparison and commands are in tasks/R3_SQLITE_P2_TASK.md, merge resolution.
The gate-fixture digests retain their original ``6eb159b`` baseline. These tests pin:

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
    "configs/dev.yaml": "e7ecf7817ef179098e7f75edb09226f584f314a4e75ff4ea5ed03561b6274aec",
    "configs/linux-h200.yaml": "5658773bac4544f030a0be9160005c4f8f1add87a79177896321ae328d165e4e",
    "configs/services/correction.example.yaml": (
        "98ec7a3e535b8f8d15a9411eca6df1bc570093746081ff6ec9ef14675c030898"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "64ffeeab77830e31c397500b1da93034c646c7e56cac595453bd9752855c7d2a"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "261b5241bf46fb23f81b7c8e08198bef982bb8422c87213f206811ec7ecf18e1"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "56065b6fbd6d4921a7c63df31f5534c0ae0687dc3044e954d80e588bdfa9d353"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "96e8ff9cd02a6ffded23a34a6f80f8dbb94b6adba93702713c8b3f9b17124bfb"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "aca54d8ec0b5b952ad98f3371454c0fcd185e6d43a7c2824ce2998fd6dc68f11"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "c5db77957bb0b8df575d09223f5c316ec7d8305ae8c091603a4aadb235a4b3db"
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
