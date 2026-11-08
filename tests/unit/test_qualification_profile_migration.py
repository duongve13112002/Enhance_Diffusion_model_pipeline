"""Keep historical digest witnesses while adding an explicit qualification plan."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from image_correction.config import load_runtime_settings
from image_correction.reviewed_authorizations import (
    _canonical_json,
    runtime_config_sha256,
    runtime_settings_identity_payload,
)
from tests.support.qualification_migration import without_fixture_plan, without_fixture_plan_bytes
from tests.unit.test_vlm_provider_neutral import composition

ROOT = Path(__file__).resolve().parents[2]
PREVIOUS = json.loads(
    (ROOT / "tests/fixtures/lmf_fixture_plan_previous_digests.json").read_text(encoding="utf-8")
)


def test_approved_queue_leaves_alone_change_each_bound_profile_and_composition():
    report = {"profiles": {}, "compositions": {}, "files": {}}
    for profile, previous in PREVIOUS["profiles"].items():
        resolved = load_runtime_settings(profile, ROOT)
        current = runtime_config_sha256(resolved)
        before = hashlib.sha256(
            _canonical_json(
                without_fixture_plan(runtime_settings_identity_payload(resolved.settings))
            )
        ).hexdigest()
        assert before == previous, profile
        assert current != before, profile
        report["profiles"][profile] = {"before": before, "after": current}
    for key, previous in PREVIOUS["compositions"].items():
        settings = composition(key)
        current = runtime_config_sha256(SimpleNamespace(settings=settings))
        before = hashlib.sha256(
            _canonical_json(without_fixture_plan(runtime_settings_identity_payload(settings)))
        ).hexdigest()
        assert before == previous, key
        assert current != before, key
        report["compositions"][key] = {"before": before, "after": current}
    for name, previous in PREVIOUS["files"].items():
        data = (ROOT / name).read_bytes()
        assert hashlib.sha256(without_fixture_plan_bytes(data)).hexdigest() == previous, name
        report["files"][name] = {"before": previous, "after": hashlib.sha256(data).hexdigest()}
    # Small task evidence; never edits a historical run or a current pin.
    destination = ROOT / ".tmp/lmf-queue/pin-migration.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
