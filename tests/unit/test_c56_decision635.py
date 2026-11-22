"""Decision635 removal regressions, with labelled content-model and API doubles only."""

from __future__ import annotations

import json

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from scripts.r3_e2e import collect_references as collector
from scripts.r3_e2e import licence_model as model
from scripts.r3_e2e.tool_config import EvaluationConfig
from tests.support.reference_model import model_config, model_session
from tests.unit.test_r3_e2e_collector import (
    EXAMPLE,
    ReplayClient,
    commons,
    config,
    openverse,
    prompts,
)


@pytest.mark.parametrize("api", ["wikimedia", "openverse"])
def test_collection_requires_no_licence_or_credit_metadata(tmp_path, api):
    raw = commons() if api == "wikimedia" else openverse()
    if api == "wikimedia":
        raw["imageinfo"][0].pop("descriptionurl")
        raw["imageinfo"][0]["extmetadata"] = {}
        candidate = collector.commons_candidate(
            raw, config().collector, rights_model=model_session()
        )
    else:
        for key in ("license", "license_version", "license_url", "creator", "foreign_landing_url"):
            del raw[key]
        candidate = collector.openverse_candidate(
            raw, config().collector, rights_model=model_session()
        )
    assert candidate.policy_assessment.output.policy_allowed
    assert set(candidate.model_dump()).isdisjoint(
        {"license", "author_or_attribution", "source_url"}
    )
    if api == "wikimedia":
        client = ReplayClient(records=[raw])
        report = collector.collect(
            tmp_path, config().collector, prompts(), client, rights_model=model_session()
        )
        assert report["total_images"] == 1 and report["human_review"] == []
        cached = collector.cached_assets(
            tmp_path,
            tmp_path / config().collector.output_directory,
            config().collector,
            rights_model=model_session(),
        )
        assert len(cached) == 1


@pytest.mark.parametrize("section", ["collector", "knowledge_export"])
def test_obsolete_licence_key_is_refused_with_a_clear_field_error(section):
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw[section]["accepted_licenses"] = ["CC0-1.0"]
    with pytest.raises(ValidationError) as caught:
        EvaluationConfig.model_validate(raw)
    assert any(
        row["loc"] == (section, "accepted_licenses") and row["type"] == "extra_forbidden"
        for row in caught.value.errors(include_input=False)
    )
    assert "accepted_licenses" in str(caught.value)


@pytest.mark.parametrize(
    "key",
    [
        "jurisdiction_codes",
        "require_commercial_use",
        "require_derivative_use",
        "allow_attribution_duty",
        "allow_share_alike",
        "permission_evidence_characters",
    ],
)
def test_obsolete_model_legal_configuration_refuses(key):
    with pytest.raises(ValidationError) as caught:
        model_config(**{key: False})
    assert any(
        row["loc"] == (key,) and row["type"] == "extra_forbidden"
        for row in caught.value.errors(include_input=False)
    )


def test_model_schema_and_requests_are_content_policy_only():
    schema = model.RightsOutput.model_json_schema()
    assert set(schema["properties"]) == {"policy_allowed", "evidence"}
    assert set(schema["$defs"]["RightsEvidence"]["properties"]) == {"policy_allowed"}
    page = commons()
    page["unknown_content_field"] = {"description": "additional content evidence"}
    session = model_session()
    candidate = collector.commons_candidate(page, config().collector, rights_model=session)
    payload = session.transport.calls[0]
    sent = json.loads(payload["messages"][1]["content"])
    assert sent["unknown_content_field"] == page["unknown_content_field"]
    assert sent["imageinfo"][0]["extmetadata"] == {}
    assert "descriptionurl" not in sent["imageinfo"][0]
    assert "License" in page["imageinfo"][0]["extmetadata"]  # input was not mutated
    assert candidate.policy_evidence == sent
    assert payload["response_format"]["json_schema"]["schema"] == schema


def test_nested_openverse_legal_members_are_not_model_or_manifest_fields():
    raw = openverse()
    raw["meta_data"] = {
        "license_url": "unknown",
        "license": "unknown",
        "description": "content evidence",
    }
    session = model_session()
    candidate = collector.openverse_candidate(raw, config().collector, rights_model=session)
    assert candidate.policy_evidence["meta_data"] == {"description": "content evidence"}
    sent = json.loads(session.transport.calls[0]["messages"][1]["content"])
    assert sent["meta_data"] == candidate.policy_evidence["meta_data"]
    assert "license" not in sent and "creator" not in sent


@pytest.mark.parametrize("imageinfo", [None, "invalid", {}, [], ["invalid"]])
def test_invalid_source_structure_refuses_before_a_model_attempt(imageinfo):
    raw = commons()
    raw["imageinfo"] = imageinfo
    session = model_session()
    with pytest.raises(collector.ToolError, match="invalid_imageinfo"):
        collector.commons_candidate(raw, config().collector, rights_model=session)
    assert session.calls == 0


@settings(max_examples=25)
@given(st.text())
def test_legal_text_cannot_change_projected_content_evidence(text):
    page = commons()
    expected = collector.content_metadata("wikimedia", page)
    for key in tuple(page["imageinfo"][0]["extmetadata"]):
        page["imageinfo"][0]["extmetadata"][key] = {"value": text}
    assert collector.content_metadata("wikimedia", page) == expected


def test_content_verdict_and_exact_quote_binding_still_refuse():
    with pytest.raises(model.AssessmentError, match="review_required"):
        model_session(policy_allowed=False).assess({"title": "any permissive legal wording"})
    session = model_session()
    transport = session.transport

    def unbound(payload):
        reply = transport(payload)
        reply["evidence"]["policy_allowed"][0]["text"] = "a different quote"
        return reply

    session.transport = unbound
    with pytest.raises(model.AssessmentError, match="quote_unbound"):
        session.assess({"title": "exact content evidence"})


def test_metadata_and_rejection_reports_have_no_legal_columns(tmp_path):
    report = collector.collect(
        tmp_path,
        config().collector,
        prompts(),
        ReplayClient(),
        rights_model=model_session(),
        metadata_only=True,
        report_path="data/private/r3-e2e/reports/content-only.json",
    )
    assert report["admitted"] and not report["human_review"]
    assert set(report["admitted"][0]).isdisjoint(
        {"license", "license_port", "license_alternatives", "source_url"}
    )
    refused = collector.rejection_evidence(
        "id",
        "wikimedia",
        commons(),
        model.AssessmentError("content_unverified"),
        limits=model_config(),
    )
    assert "rights" not in refused
    assert "License" not in json.dumps(refused) and "Attribution" not in json.dumps(refused)


def test_content_context_limit_is_required_and_effective():
    limits = model_config(evidence_context_characters=7)
    error = collector.RefusalError("technical_refusal", "rendition", context="0123456789")
    row = collector.rejection_evidence("id", "wikimedia", {}, error, limits=limits)
    assert row["context"] == "0123456"
    raw = limits.model_dump()
    del raw["evidence_context_characters"]
    with pytest.raises(ValidationError):
        model.RightsModelConfig.model_validate(raw)
    with pytest.raises(ValidationError):
        model_config(evidence_context_characters=0)
