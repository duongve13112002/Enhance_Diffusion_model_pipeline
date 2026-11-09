"""Decision635: upstream legal metadata never decides content-policy admission."""

from typing import Any

import pytest
from test_r3_e2e_collector import commons, config

from scripts.r3_e2e import collect_references as c
from tests.support.reference_model import model_config, model_session


def set_fields(page: dict[str, Any], **fields: str) -> dict[str, Any]:
    for key, value in fields.items():
        page["imageinfo"][0]["extmetadata"][key] = {"value": value}
    return page


@pytest.mark.parametrize("value", ["unknown", "", "CC-BY-NC-4.0", "all rights reserved"])
def test_legal_metadata_does_not_override_content_model(value):
    page = set_fields(commons(), License=value, Attribution=value)
    accepted = c.commons_candidate(page, config().collector, rights_model=model_session())
    assert accepted.policy_assessment.output.policy_allowed
    with pytest.raises(c.AssessmentError):
        c.commons_candidate(
            page, config().collector, rights_model=model_session(policy_allowed=False)
        )


@pytest.mark.parametrize(
    "key", ["jurisdiction_codes", "allow_attribution_duty", "allow_share_alike"]
)
def test_obsolete_model_legal_settings_refuse(key):
    with pytest.raises(ValueError, match=key):
        model_config(**{key: []})
