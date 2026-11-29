"""Producer, stored-record and S25 tests for a wholly refused cohort."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.generation_keyword_evidence import (
    NO_REQUESTABLE_KEYWORDS,
    KeywordDecision,
    keyword_decision_record,
    no_request_resolution,
)
from image_correction.generation_references import build_generation_bundle, reference_trim_record
from image_correction.generation_retrieval import keyword_decisions, retrieve_generation_references
from image_correction.generation_untrusted_keywords import JudgeOutcome, apply_judgement
from scripts.r3_e2e import list_zero_reference_jobs as reasons
from scripts.r3_e2e import preflight_check as preflight
from scripts.r3_e2e import previous_job_gate as gate
from tests.unit.test_generation_pipeline_failures import dated, finished, retrieval_setup
from tests.unit.test_r3_previous_job_gate import gate_config

JOB = "gen-cohort"
PROMPT = "a" * 64
BUNDLE = "b" * 64
ROWS = (KeywordDecision("original", "req-one", "G1", "judge_not_plain"),)


def _record() -> dict[str, Any]:
    decisions = keyword_decision_record(
        ROWS, job_id=JOB, prompt_sha256=PROMPT, bundle_sha256=BUNDLE
    )
    return {
        "original_prompt_sha256": PROMPT,
        "merged_vlm": {"retrieval": {"status": "ok", "sent": 0}},
        "retrieval": {
            "status": "text_only",
            "references": 0,
            "failure": None,
            "bundle_sha256": BUNDLE,
            "reference_trim": reference_trim_record(
                bundle_sha256=BUNDLE, limit=None, sent=[], allocations=()
            ),
            "keyword_decisions": decisions,
            "keyword_resolution": no_request_resolution(decisions, len(ROWS)),
            "keyword_judge": {"requested": 0},
        },
    }


def test_refused_cohort_is_blocking_even_beside_merged_no_concept() -> None:
    record = _record()
    row = reasons.row_of({"job_id": JOB, "record": record}, Path("run/case/job.json"), Path("run"))
    assert row["zero_reason"] == NO_REQUESTABLE_KEYWORDS
    finding = gate._zero_finding(row, record, gate_config())
    assert finding is not None and finding.detail["zero_reason"] == NO_REQUESTABLE_KEYWORDS
    with pytest.raises(ValueError, match="distinct, known reason codes"):
        gate_config(zero_reference_allowed_reasons=[NO_REQUESTABLE_KEYWORDS])


@pytest.mark.parametrize(
    ("job_id", "expected"), [(JOB, NO_REQUESTABLE_KEYWORDS), ("different-job", "reason_unrecorded")]
)
def test_preflight_zero_reference_reason_uses_the_outer_job_id(job_id: str, expected: str) -> None:
    record = _record()
    with pytest.raises(preflight._CheckError) as caught:
        preflight.check_references(
            {"job_id": job_id, "record": record},
            {"reference_trim": record["retrieval"]["reference_trim"]},
            lambda *_: (),
            (),
            retrieval_mode="auto",
            zero_reference_allowed_reasons=(reasons.REASON_NO_CONCEPT,),
        )
    assert caught.value.code == "references_zero"
    assert caught.value.detail["zero_reason"] == expected


def test_unknown_keyword_decision_code_is_refused_at_construction() -> None:
    with pytest.raises(ValueError, match="unknown keyword decision code"):
        KeywordDecision("original", "req-one", "G1", "unexpected_code")


@given(st.sampled_from(["version", "extra", "missing", "count", "bool", "digest", "id", "stage"]))
def test_version_keys_counts_and_digest_cannot_turn_a_bad_zero_record_into_an_allowed_zero(
    defect: str,
) -> None:
    record = _record()
    retrieval = record["retrieval"]
    resolution = retrieval["keyword_resolution"]
    decisions = retrieval["keyword_decisions"]
    if defect == "version":
        resolution["record_version"] = "1"
    if defect == "extra":
        resolution["extra"] = "bogus"
    if defect == "missing":
        del resolution["requested"]
    if defect == "count":
        resolution["candidate_count"] = 2
    if defect == "bool":
        resolution["candidate_count"] = True
    if defect == "digest":
        resolution["keyword_decisions_sha256"] = "c" * 64
    if defect == "id":
        decisions["rows"][0]["requirement_id"] = "req-different"
    if defect == "stage":
        decisions["rows"][0]["stage"] = "requested"
    assert reasons.zero_reference_reason(record, job_id=JOB) == reasons.REASON_UNRECORDED


def test_a_retrimmed_bundle_cannot_reuse_stale_decisions() -> None:
    record = _record()
    retrieval = record["retrieval"]
    retrieval["bundle_sha256"] = "c" * 64
    retrieval["reference_trim"] = reference_trim_record(
        bundle_sha256="c" * 64, limit=None, sent=[], allocations=()
    )
    assert reasons.zero_reference_reason(record, job_id=JOB) == reasons.REASON_UNRECORDED
    assert reasons.zero_reference_reason(_record(), job_id="gen-other") == reasons.REASON_UNRECORDED


def test_no_entity_preserves_previous_reason_and_skipped_failed_or_untrusted_never_uses_v2() -> (
    None
):
    record = _record()
    record["retrieval"].pop("keyword_resolution")
    record["retrieval"].pop("keyword_decisions")
    assert reasons.zero_reference_reason(record, job_id=JOB) == reasons.REASON_NO_CONCEPT
    record = _record()
    record["retrieval"]["status"] = "skipped"
    assert reasons.zero_reference_reason(record, job_id=JOB) is None
    record = _record()
    record["retrieval"]["untrusted"] = {}
    assert reasons.zero_reference_reason(record, job_id=JOB) == reasons.REASON_UNRECORDED
    record = _record()
    record["retrieval"]["failure"] = "retrieval_timeout"
    assert (
        reasons.zero_reference_reason(record, job_id=JOB)
        == "retrieval_failed_contradicted:retrieval_timeout"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("had_candidates", [False, True])
async def test_job_writer_binds_evidence_to_the_replaced_bundle(
    tmp_path: Path,
    had_candidates: bool,
) -> None:
    settings, stages, _ = retrieval_setup({})
    replacement: list[str] = []

    def retrieve(
        context: Any, plan: Any, *, now: Any, horizon: Any, generator_max_reference_images: int
    ) -> Any:
        assert plan.keyword_set is not None
        before = plan.keyword_set
        if had_candidates:
            refused = {item.keyword_id: "not_plain" for item in before.requested}
            empty = apply_judgement(
                before, JudgeOutcome(refused, None), exposed=frozenset(), unknown_policy="exclude"
            )
        else:
            empty = replace(before, keywords=(), excluded=())
        outcome = retrieve_generation_references(
            empty,
            settings=settings.retrieval,
            client_factory=lambda: pytest.fail("empty cohort must not reach knowledge"),
            job_id=context.job_id,
            now=now,
            horizon=horizon,
            generator_max_reference_images=generator_max_reference_images,
            cloud_route=False,
        )
        body = outcome.bundle.model_dump(exclude={"sha256"})
        revised = build_generation_bundle({**body, "pre_check": "reference_audit_text"})
        assert revised.sha256 != outcome.bundle.sha256
        replacement.append(revised.sha256)
        return replace(outcome, bundle=revised, keyword_decisions=keyword_decisions(empty))

    stages.retrieve = retrieve
    service, _, _ = dated(tmp_path, settings, stages)
    try:
        job = await finished(service)
        assert job.record["retrieval"].get("bundle_sha256"), job.record["retrieval"]
        assert job.record["retrieval"]["bundle_sha256"] == replacement[0]
        if had_candidates:
            assert job.record["retrieval"]["keyword_decisions"]["bundle_sha256"] == replacement[0]
            assert (
                reasons.zero_reference_reason(job.record, job_id=job.job_id)
                == NO_REQUESTABLE_KEYWORDS
            )
        else:
            assert "keyword_resolution" not in job.record["retrieval"]
    finally:
        await service.aclose()
