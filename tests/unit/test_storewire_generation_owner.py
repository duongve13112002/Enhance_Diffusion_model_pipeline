"""The generation's own store freeze at its correction's route attempt (T22b S9 part 2).

R-206, R-261, R-267. Labelled doubles only: a synthetic freeze, a real durable store and the real
registry. A generation freezes its bundle under its own job id and its correction runs as
``<generation>-correction``, so the bundle's job id is never the correction's.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from image_correction.auto_reference_artifacts import bundle_belongs_to_job, stored_bundle
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.knowledge_auto_bundles import GENERATION_PRINCIPAL_ID, SERVICE_PRINCIPAL_ID
from tests.unit.test_storeedit import SHARED, representative

GENERATION = "gen-0123456789abcdef01234567"
CORRECTION = f"{GENERATION}-correction"


class RequestStore:
    """Labelled double of the two store reads the rule makes."""

    def __init__(self, metadata: Any, *, copies: int = 1) -> None:
        self.data = json.dumps({"upstream_metadata": metadata}).encode()
        self.copies = copies

    def artifacts_for_job(self, _job_id: str) -> tuple[Any, ...]:
        from types import SimpleNamespace

        return tuple(
            SimpleNamespace(kind=CorrectionArtifactKind.REQUEST, artifact_id="request")
            for _ in range(self.copies)
        )

    def read_artifact(self, _artifact_id: str) -> bytes:
        return self.data


def frozen(principal: str = GENERATION_PRINCIPAL_ID) -> Any:
    return representative(SHARED, job_id=GENERATION, principal_id=principal).bundle


def metadata(bundle: Any, **changes: Any) -> dict[str, Any]:
    return {
        "generation_job_id": GENERATION,
        "bundle_id": bundle.bundle_id,
        "bundle_sha256": bundle.bundle_sha256,
        **changes,
    }


def test_the_correction_owns_the_freeze_its_request_names() -> None:
    bundle = frozen()
    store: Any = RequestStore(metadata(bundle))
    assert bundle_belongs_to_job(store, CORRECTION, bundle)
    # A job's own freeze never needs the request.
    assert bundle_belongs_to_job(None, GENERATION, bundle)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "case",
    ["job", "generation", "bundle_id", "digest", "principal", "no_metadata", "no_name", "copies"],
)
def test_any_other_freeze_stays_refused(case: str) -> None:
    bundle = frozen(SERVICE_PRINCIPAL_ID if case == "principal" else GENERATION_PRINCIPAL_ID)
    changes: dict[str, Any] = {
        "generation": {"generation_job_id": "gen-ffffffffffffffffffffffff"},
        "bundle_id": {"bundle_id": "autobundle-other"},
        "digest": {"bundle_sha256": "0" * 64},
        "no_name": {"bundle_id": None, "bundle_sha256": None},
    }.get(case, {})
    stored: Any = [] if case == "no_metadata" else metadata(bundle, **changes)
    store: Any = RequestStore(stored, copies=2 if case == "copies" else 1)
    job_id = "job-1" if case == "job" else CORRECTION
    assert not bundle_belongs_to_job(store, job_id, bundle)


def test_the_retention_sweep_reads_the_freeze_of_a_generation(tmp_path: Path) -> None:
    from datetime import UTC, datetime, timedelta

    from image_correction.correction_jobs import CorrectionJobStore, CorrectionStoreLimits

    built = representative(SHARED, job_id=GENERATION, principal_id=GENERATION_PRINCIPAL_ID)
    store = CorrectionJobStore(
        tmp_path,
        tmp_path / "store" / "store.sqlite3",
        tmp_path / "store" / "artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=500,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=3,
            max_recovery_jobs=10,
            retention_seconds=60,
        ),
    )
    for job_id in (CORRECTION, "job-other"):
        store.create_job(
            job_id,
            actor_id="reviewer",
            idempotency_key=job_id,
            request_sha256="1" * 64,
            deadline_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        store.add_artifact(
            job_id,
            CorrectionArtifactKind.REQUEST,
            "application/json",
            json.dumps({"upstream_metadata": metadata(built.bundle)}).encode(),
        )
        store.add_artifact(
            job_id,
            CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE,
            "application/json",
            built.bundle_bytes,
        )
    assert stored_bundle(store, CORRECTION) == built.bundle
    with pytest.raises(ValueError, match="another job"):
        stored_bundle(store, "job-other")
