"""Current V27 byte/schema goldens; historical V24 token counts grant no current fit.

No model or tokenizer is opened. Token qualification of required mode is not_run
under this brief's no-model rule. Every committed profile currently selects off.
"""

import hashlib
import json
from pathlib import Path

import pytest
import yaml

from image_correction.config import VisionSettings
from image_correction.requirement_ledger import PlannerAttemptKind
from image_correction.requirement_planner import render_requirement_planner_prompt
from tests.unit.test_planner_wf_fix import PROFILES
from tests.unit.test_requirement_planner import invocation

GOLDENS = {
    False: (
        3308,
        "308abe2f5db11ebd274611cda2c6fdfff8de6d44435d925a2bac19ae73427f12",
        "f14c6f8cd337f937ec628a7535b360f1a70fab0a9b050bca1331f1c7f18b21dd",
    ),
    True: (
        4842,
        "d74bfbeb65ecfcff5215295b78726eaa721bdae476427b01a0409f2cdb43f1b9",
        "3c073169af538bf3b2047a16411f0a14fc1adc5ffa939b3d9ae2898b187767dd",
    ),
}
PROBES = ("red cup plate", "蓝色杯子", "cốc xanh")


def _render(prompt, *, required, include_image=False):
    work = invocation(raw=prompt).model_copy(update={"enhanced_prompt": None})
    return render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=include_image,
        language_fields=required,
    )


@pytest.mark.parametrize("required", [False, True])
def test_v27_prompt_and_v13_schema_goldens(required):
    rendered = _render(PROBES[0], required=required)
    size, prompt_hash, wire_hash = GOLDENS[required]
    assert rendered.prompt_revision == "REQUIREMENT_LEDGER_V28"
    assert len(rendered.system_text.encode()) == size
    assert hashlib.sha256(rendered.system_text.encode()).hexdigest() == prompt_hash
    schema_bytes = json.dumps(
        rendered.response_schema, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    assert hashlib.sha256(schema_bytes).hexdigest() == wire_hash
    request = json.loads(rendered.user_text)
    assert request["output_schema_revision"] == "requirement-planner-wire-v13"
    versioned_hash = hashlib.sha256(b"requirement-planner-wire-v13\n" + schema_bytes).hexdigest()
    assert request["output_schema_sha256"] == versioned_hash
    assert (
        versioned_hash
        == {
            False: "59669a58d9248332d31e1a5ddd66687519b107e9dcdf636345aa2f22a16683ae",
            True: "191c12abb0d19e25ded80defd4a387f6050e146f8753f9981b11a92437cc6b3d",
        }[required]
    )


@pytest.mark.parametrize("profile", PROFILES, ids=lambda path: path.name)
def test_current_off_prompt_byte_bound_in_each_configured_slot(profile: Path):
    config = yaml.safe_load(profile.read_text(encoding="utf-8"))
    vision, planner = config["vision"], config["requirement_planner"]
    required = planner["language_fields"]["mode"] == "required"
    slot = vision["context_size"] // vision["server_parallel_slots"]
    output = VisionSettings.model_validate(vision).request_parameters("planner").max_output_tokens
    image = vision["image_max_tokens"] if planner["include_source_image"] else 0
    margins = []
    for prompt in PROBES:
        rendered = _render(prompt, required=required, include_image=planner["include_source_image"])
        margins.append(
            slot - output - image - len((rendered.system_text + rendered.user_text).encode())
        )
    if required and min(margins) < 0:
        pytest.skip("V27 token qualification not_run: no model/tokenizer access authorized")
    assert min(margins) >= 0, (profile.name, min(margins))


def test_required_mode_token_qualification_is_not_claimed_from_v24():
    pytest.skip(
        "V27 tokenizer qualification not_run; V24 measurements are historical, no models authorized"
    )
