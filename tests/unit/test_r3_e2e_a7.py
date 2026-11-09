"""Unicode metadata is opaque to local policy code; labelled model double, no inference."""

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_r3_e2e_collector import commons, config

from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e.licence_model import AssessmentError
from tests.support.reference_model import model_session


@given(st.text())
def test_unicode_or_markup_cannot_override_structured_policy(text):
    page = commons()
    page["imageinfo"][0]["extmetadata"]["unknown-key"] = {"value": text}
    allow = model_session()
    assert c.commons_candidate(
        page, config().collector, rights_model=allow
    ).policy_assessment.output.policy_allowed
    sent = json.loads(allow.transport.calls[0]["messages"][1]["content"])
    assert sent == c.content_metadata("wikimedia", page)
    assert sent["imageinfo"][0]["extmetadata"]["unknown-key"]["value"] == text
    with pytest.raises(AssessmentError):
        c.commons_candidate(
            page, config().collector, rights_model=model_session(policy_allowed=False)
        )
