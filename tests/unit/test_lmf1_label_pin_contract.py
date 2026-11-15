"""Required artifact identities accept explicit overrides and refuse missing/invalid pins."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest
import yaml

from scripts import lmf1_experiment as harness

ROOT = Path(__file__).resolve().parents[2]
PROFILE_NAMES = ("lmf1", "lmf2", "lmf3")


@pytest.mark.parametrize("name", PROFILE_NAMES)
@pytest.mark.parametrize("field", ("manifest_sha256", "baseline_sha256"))
@pytest.mark.parametrize("value", (None, "invalid", "0" * 63))
def test_label_bundle_pin_is_required_and_validated(
    tmp_path: Path, name: str, field: str, value: str | None
) -> None:
    raw = yaml.safe_load((ROOT / f"configs/evaluation/{name}-experiment.example.yaml").read_bytes())
    if value is None:
        del raw[field]
    else:
        raw[field] = value
    path = tmp_path / "profile.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(harness.Lmf1Error):
        harness.load_profile(path)


@pytest.mark.parametrize("name", PROFILE_NAMES)
@pytest.mark.parametrize("field", ("manifest", "baseline"))
def test_nondefault_label_bundle_pin_selects_its_own_bytes(
    tmp_path: Path, name: str, field: str
) -> None:
    profile = harness.load_profile(ROOT / f"configs/evaluation/{name}-experiment.example.yaml")
    directory = tmp_path / "bundle"
    shutil.copytree(ROOT / "tests/fixtures/lmf1", directory)
    source = directory / ("manifest.json" if field == "manifest" else "baseline_c0a6e701.json")
    # An explicit alternate artifact encoding has the same labels and a different identity.
    content = json.dumps(
        json.loads(source.read_bytes()), ensure_ascii=False, sort_keys=True
    ).encode()
    source.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    assert digest != getattr(profile, f"{field}_sha256")
    overridden = profile.model_copy(
        update={
            f"{field}_path": source.relative_to(ROOT).as_posix(),
            f"{field}_sha256": digest,
        }
    )
    inputs = harness.load_inputs(ROOT, overridden)
    assert len(inputs.rows) == 84
    with pytest.raises(harness.Lmf1Error, match="pinned sha256"):
        harness.load_inputs(ROOT, overridden.model_copy(update={f"{field}_sha256": "0" * 64}))
