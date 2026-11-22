"""Model fields determine policy; raw source flags never act as a local semantic oracle."""

from typing import Any

import pytest
from test_r3_e2e_collector import ReplayClient, commons, config, openverse, prompts

from scripts.r3_e2e import collect_references as c
from tests.support.reference_model import model_session


def openverse_record(code: str) -> dict[str, Any]:
    family, version = code.rsplit("-", 1)
    record = openverse()
    if family == "CC0":
        record.update(
            license="cc0",
            license_version="1.0",
            license_url="https://creativecommons.org/publicdomain/zero/1.0/",
        )
    else:
        kind = family[3:].lower()
        record.update(
            license=kind,
            license_version=version,
            license_url=f"https://creativecommons.org/licenses/{kind}/{version}/",
        )
    return record


@pytest.mark.parametrize(
    "field",
    ["Copyrighted", "AttributionRequired", "Restrictions", "Permission", "unknown-policy-field"],
)
@pytest.mark.parametrize("allowed", [False, True])
def test_nonlegal_metadata_is_sent_and_only_model_policy_decides(tmp_path, field, allowed):
    page = commons()
    page["imageinfo"][0]["extmetadata"][field] = {"value": "opaque synthetic policy evidence"}
    session = model_session(policy_allowed=allowed)
    client = ReplayClient(records=[page])
    report = c.collect(tmp_path, config().collector, prompts(), client, rights_model=session)
    assert report["total_images"] == int(allowed)
    assert client.downloads == int(allowed)
    import json

    assert json.loads(session.transport.calls[0]["messages"][1]["content"]) == c.content_metadata(
        "wikimedia", page
    )
    if not allowed:
        assert report["human_review"][0]["reason"] == "rights_model_review_required"
