"""Keep historical digest witnesses while adding an explicit qualification plan."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import yaml

from image_correction.config import load_runtime_settings
from image_correction.reviewed_authorizations import (
    _canonical_json,
    runtime_config_sha256,
)
from tests.support.profile_identity_history import (
    pre_672_676_arm_overlay_bytes,
    pre_672_verifier_overlay_bytes,
    pre_1071_caller_limit_overlay_bytes,
    pre_3644d8c7_bundle_bound_overlay_bytes,
    pre_c13le_concept_repair_overlay_bytes,
    pre_candidate_check_profile_payload,
    pre_coldstart_overlay_bytes,
    pre_poolfix_selection_bytes,
    pre_t22b_store_keys_profile_bytes,
)
from tests.support.qualification_migration import without_fixture_plan, without_fixture_plan_bytes
from tests.support.repin_638 import FIXTURE, pre_638_all
from tests.unit.test_vlm_provider_neutral import composition, historical_composition_payload

ROOT = Path(__file__).resolve().parents[2]
OVERLAY = "configs/overlays/merged-concepts.example.yaml"
OVERLAY_WITNESS = "tests/fixtures/merged_concepts_overlay_pre_eba0ce82.yaml"
COMPOSITION_RESTORE = FIXTURE["composition_restore"]
PREVIOUS = json.loads(
    (ROOT / "tests/fixtures/lmf_fixture_plan_previous_digests.json").read_text(encoding="utf-8")
)


def test_approved_queue_leaves_alone_change_each_bound_profile_and_composition(tmp_path: Path):
    report = {"profiles": {}, "compositions": {}, "files": {}}
    for profile, previous in PREVIOUS["profiles"].items():
        resolved = load_runtime_settings(profile, ROOT)
        current = runtime_config_sha256(resolved)
        # Decision 645: this pin predates cd343b60 and the A1 and A2 branches (bf4872d4 wrote it;
        # the payload at cd343b60^ still hashes to it), so the listed moves alone rebuild it.
        payload = pre_candidate_check_profile_payload(resolved.settings, profile)
        payload = pre_638_all(payload, profile)
        before = hashlib.sha256(_canonical_json(without_fixture_plan(payload))).hexdigest()
        assert before == previous, profile
        assert current != before, profile
        report["profiles"][profile] = {"before": before, "after": current}
    for key, previous in PREVIOUS["compositions"].items():
        settings = composition(key)
        current = runtime_config_sha256(SimpleNamespace(settings=settings))
        base = f"configs/{key.split('+')[0]}.yaml"  # the profile the composition is built on
        payload = pre_638_all(historical_composition_payload(key, settings), key, base)
        before = hashlib.sha256(_canonical_json(without_fixture_plan(payload))).hexdigest()
        assert before == previous, key
        assert current != before, key
        report["compositions"][key] = {"before": before, "after": current}
    for name, previous in PREVIOUS["files"].items():
        data = (ROOT / name).read_bytes()
        if name == OVERLAY:
            # Decision 648: eba0ce82 rewrote this overlay (the concepts block retired). The pin is
            # reproduced from the byte-exact pre-eba0ce82 copy (the cd343b60^ file); the current
            # file differs from it by that block alone, whose leaves are the composition witness.
            old = (ROOT / OVERLAY_WITNESS).read_bytes()
            assert hashlib.sha256(without_fixture_plan_bytes(old)).hexdigest() == previous, name
            retired = yaml.safe_load(old)
            concepts = retired["merged_vlm"].pop("concepts")
            assert concepts == COMPOSITION_RESTORE["witness"]["dev"], name
            # Decision 1011 (T3) added the merged_vlm role binding block to the current file.
            current_doc = yaml.safe_load(data)
            assert current_doc.pop("vlm_role_backends") == {"merged_vlm": "local_vlm"}, name
            assert retired == current_doc, name
            assert hashlib.sha256(data).hexdigest() != previous, name
        else:
            historical = data
            if name == "configs/overlays/claude-haiku-primary-arm.example.yaml":
                historical = pre_672_676_arm_overlay_bytes(historical)
            elif name == "configs/overlays/claude-haiku-primary-verifier.example.yaml":
                historical = pre_672_verifier_overlay_bytes(historical)
            elif name == "configs/overlays/route-a-generation.example.yaml":
                # 3644d8c7 raised the auto-bundle client bound 1 MiB -> 8 MiB, the one changed line.
                # c13le fix 1 (ruling S9) deleted the concept-selection repair pin, two lines.
                # Decision 1071 raised the caller limit 90.0 -> 105.0; poolfix added one line.
                # coldstart (decision 1075) added the catalogue wait and the deadlines that hold it.
                historical = pre_t22b_store_keys_profile_bytes(historical, batch=True)
                historical = pre_3644d8c7_bundle_bound_overlay_bytes(
                    pre_c13le_concept_repair_overlay_bytes(
                        pre_1071_caller_limit_overlay_bytes(
                            pre_poolfix_selection_bytes(pre_coldstart_overlay_bytes(historical))
                        )
                    )
                )
            elif name == "configs/overlays/route-a-measurement.example.yaml":
                historical = pre_t22b_store_keys_profile_bytes(historical, batch=True)
            assert hashlib.sha256(without_fixture_plan_bytes(historical)).hexdigest() == previous, (
                name
            )
        report["files"][name] = {"before": previous, "after": hashlib.sha256(data).hexdigest()}
    # Small task evidence; never edits a historical run or a current pin.
    destination = tmp_path / "pin-migration.json"
    destination.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
