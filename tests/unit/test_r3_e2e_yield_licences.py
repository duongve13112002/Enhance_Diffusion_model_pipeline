"""Jurisdiction and selected licence come from bound model fields, never licence prose."""

from typing import Any

import pytest
from test_r3_e2e_collector import commons, config

from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e.licence_model import AssessmentError
from tests.support.reference_model import licence_session, model_config


def set_fields(page: dict[str, Any], **fields: str) -> dict[str, Any]:
    for key, value in fields.items():
        page["imageinfo"][0]["extmetadata"][key] = {"value": value}
    return page


def test_nondefault_jurisdiction_is_admitted_only_when_configured():
    session = licence_session("CC-BY-3.0", jurisdiction="xy")
    session.config = model_config(jurisdiction_codes=("xy",))
    candidate = c.commons_candidate(commons(), config().collector, rights_model=session)
    assert candidate.license_port == "xy"
    session.config = model_config(jurisdiction_codes=("zz",))
    with pytest.raises(AssessmentError):
        c.commons_candidate(commons(), config().collector, rights_model=session)


@pytest.mark.parametrize("code", ["CC0-1.0", "CC-BY-SA-2.5"])
def test_model_identity_must_be_in_the_configured_licence_choices(code):
    cfg = config(accepted_licenses=["CC-BY-4.0"]).collector
    with pytest.raises(c.RefusalError, match="license_not_configured"):
        c.commons_candidate(commons(), cfg, rights_model=licence_session(code))


def test_model_cannot_bind_one_identity_to_another_deed():
    from tests.support.reference_model import model_session

    session = model_session(license_url="https://creativecommons.org/licenses/by/3.0/")
    with pytest.raises(ValueError):
        c.commons_candidate(commons(), config().collector, rights_model=session)
