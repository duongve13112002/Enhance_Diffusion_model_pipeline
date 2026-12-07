"""CPU replay tests for the two required placement byte budgets."""

from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import pytest
from pydantic import ValidationError

from image_correction.config import CorrectionServiceSettings, load_profile_yaml
from image_correction.reviewed_placement import (
    decode_proposal,
    encode_proposal,
    proposal_sha256,
    validate_stored_proposal,
)
from tests.unit.reviewed_placement_fixtures import persist_placement_fixture, placement_fixture

ROOT = Path(__file__).resolve().parents[2]


def test_proposal_byte_budget_is_required_and_bounded_by_metadata() -> None:
    config = load_profile_yaml((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    service = config["correction"]["service"]
    assert (
        CorrectionServiceSettings.model_validate(service).max_placement_proposal_bytes == 1_048_576
    )
    bigger = service["max_metadata_bytes"] + 1
    with pytest.raises(ValidationError, match="proposal bytes exceed"):
        CorrectionServiceSettings.model_validate(
            {**service, "max_placement_proposal_bytes": bigger}
        )
    service.pop("max_placement_proposal_bytes")
    with pytest.raises(ValidationError, match="max_placement_proposal_bytes"):
        CorrectionServiceSettings.model_validate(service)


def test_nondefault_proposal_budget_binds_authority_and_legacy_bytes_omit_it() -> None:
    original = placement_fixture().proposal
    legacy = encode_proposal(original)
    assert b"max_placement_proposal_bytes" not in legacy
    assert (
        encode_proposal(decode_proposal(legacy, max_bytes=original.proposal_byte_limit)) == legacy
    )

    limit = len(legacy) + 256
    overridden = original.model_copy(update={"max_placement_proposal_bytes": limit})
    encoded = encode_proposal(overridden)
    assert decode_proposal(encoded, max_bytes=limit) == overridden
    assert proposal_sha256(overridden) != proposal_sha256(original)
    with pytest.raises(ValueError, match="byte bound"):
        decode_proposal(encoded, max_bytes=limit - 1)


def test_stopped_placement_budget_is_required_and_bounded_by_metadata() -> None:
    config = load_profile_yaml((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    service = config["correction"]["service"]
    key = "max_stopped_placement_evidence_bytes"
    validated = CorrectionServiceSettings.model_validate(service)
    assert validated.max_stopped_placement_evidence_bytes == 1_048_576
    with pytest.raises(ValidationError, match="stopped placement evidence bytes exceed"):
        CorrectionServiceSettings.model_validate(service | {key: service["max_metadata_bytes"] + 1})
    service.pop(key)
    with pytest.raises(ValidationError, match=key):
        CorrectionServiceSettings.model_validate(service)


@pytest.mark.parametrize("override", [False, True], ids=["legacy-limit", "metadata-override"])
def test_stopped_evidence_replay_uses_its_profile_budget(tmp_path: Path, override: bool) -> None:
    config = load_profile_yaml((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    raw = config["correction"]["service"]
    if override:
        raw["max_stopped_placement_evidence_bytes"] = raw["max_metadata_bytes"]
    service = CorrectionServiceSettings.model_validate(raw)
    assert service.max_metadata_bytes == 2_097_152

    fixture = placement_fixture()
    # JSON whitespace makes a synthetic large artifact while preserving the exact stopped plan.
    payload = fixture.stopped_evidence_bytes.ljust(1_572_864, b" ")
    assert service.max_placement_proposal_bytes < len(payload) < service.max_metadata_bytes
    proposal = fixture.proposal.model_copy(
        update={
            "max_metadata_bytes": service.max_metadata_bytes,
            "planning_evidence_sha256": sha256(payload).hexdigest(),
        }
    )
    store, published = persist_placement_fixture(
        tmp_path,
        replace(fixture, proposal=proposal, stopped_evidence_bytes=payload),
        max_stopped_placement_evidence_bytes=service.max_stopped_placement_evidence_bytes,
    )
    expected = published.proposal
    if override:
        assert (
            validate_stored_proposal(
                store,
                expected.proposal_id,
                config_sha256=expected.config_sha256,
                evaluated_at=datetime.now(UTC),
            )
            == expected
        )
    else:
        with pytest.raises(
            ValueError, match="placement evidence is missing, ambiguous or oversized"
        ):
            validate_stored_proposal(
                store,
                expected.proposal_id,
                config_sha256=expected.config_sha256,
                evaluated_at=datetime.now(UTC),
            )
