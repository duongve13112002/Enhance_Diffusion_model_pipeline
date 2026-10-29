"""R-238 (decision 240): the correction job receipt over the real app, licence entries and the
unreadable flag. The stored candidate report is replaced by a labelled test report whose digest
the (patched) candidate record carries; everything else is the real durable runtime."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import Any

import pytest
from test_correction_deliverable_api import JOB, OWNER, served_job
from test_correction_jobs_api import wait_for_state

from tests.unit.test_r3_prov_238 import edit_entry

REPORT_ARTIFACT = "r3-prov-238-report"


async def accepted_receipt(
    runtime: Any, client: Any, parked: Any, monkeypatch: pytest.MonkeyPatch, report: dict[str, Any]
) -> dict[str, Any]:
    """Accept the parked job, then read its receipt with ``report`` as the stored report of the
    delivered candidate."""

    accepted = await client.post(
        f"/v1/correction/jobs/{JOB}/candidate-review",
        json={"expected_etag": parked["etag"], "decision": "accept"},
        headers=OWNER,
    )
    assert accepted.status_code in {200, 202}
    await wait_for_state(client, JOB, {"completed"})
    stored = runtime.store.current_deliverable(JOB)
    assert stored is not None and stored.kind in {"raw_candidate", "composite_candidate"}
    body = json.dumps(report).encode()
    real_candidates = runtime.store.candidates_for_job
    real_read = runtime.store.read_artifact

    def candidates(job_id: str) -> Any:
        return tuple(
            replace(
                item,
                result_artifact_id=REPORT_ARTIFACT,
                result_sha256=hashlib.sha256(body).hexdigest(),
            )
            if item.ordinal == stored.candidate_index
            else item
            for item in real_candidates(job_id)
        )

    def read(artifact_id: str) -> bytes:
        return body if artifact_id == REPORT_ARTIFACT else real_read(artifact_id)

    monkeypatch.setattr(runtime.store, "candidates_for_job", candidates)
    monkeypatch.setattr(runtime.store, "read_artifact", read)
    response = await client.get(f"/v1/correction/jobs/{JOB}", headers=OWNER)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_the_receipt_lists_the_duty_references_the_delivered_pass_sent(
    project_tmp, monkeypatch
) -> None:
    report = {"auto_references": {"licence": [edit_entry("a", "va")]}}
    async with served_job(project_tmp) as (runtime, client, parked):
        receipt = await accepted_receipt(runtime, client, parked, monkeypatch, report)
    assert "licence_unreadable" not in receipt
    assert [item["rights_version_id"] for item in receipt["licence"]] == ["va"]
    assert receipt["licence"][0]["uses"] == ["editor"]


@pytest.mark.asyncio
async def test_a_receipt_without_a_duty_reference_has_no_licence_key(
    project_tmp, monkeypatch
) -> None:
    async with served_job(project_tmp) as (runtime, client, parked):
        receipt = await accepted_receipt(runtime, client, parked, monkeypatch, {"status": "x"})
    assert "licence" not in receipt and "licence_unreadable" not in receipt


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "report",
    [
        {"auto_references": {"licence": [123]}},
        {"auto_references": {"licence": "credit"}},
        {"multipass": [None]},
        {"multipass": [{"auto_references": {"licence": [[1]]}}]},
    ],
)
async def test_a_corrupt_stored_licence_list_gives_200_with_the_unreadable_flag(
    project_tmp, monkeypatch, report: dict[str, Any]
) -> None:
    """The status route stays readable (200, not a 422) and says the licence terms could not be
    read, instead of reporting an empty list."""

    async with served_job(project_tmp) as (runtime, client, parked):
        receipt = await accepted_receipt(runtime, client, parked, monkeypatch, report)
    assert receipt["licence_unreadable"] is True
    assert "licence" not in receipt
