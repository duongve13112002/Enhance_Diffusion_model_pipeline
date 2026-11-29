"""Current planner instruction pins, wire-v14 and offline tokenizer evidence."""

import hashlib
import json
import os
import runpy
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from image_correction.claude_schema import project_claude_response_schema
from image_correction.config import VisionSettings
from image_correction.gemini_flash_lite_planner import _project_provider_json_schema
from image_correction.merged_vlm_contract import render_merged_request
from image_correction.planner_wire_schema import requirement_planner_wire_schema_sha256
from image_correction.requirement_ledger import PlannerAttemptKind
from image_correction.requirement_planner import render_requirement_planner_prompt
from scripts.claude_schema_complexity import (
    DOCUMENTED_OPTIONAL_LIMIT,
    DOCUMENTED_UNION_LIMIT,
    measure,
)
from scripts.gguf_token_counter import counter_artifact, load_counter
from tests.unit.test_merged_vlm_contract import request as merged_request
from tests.unit.test_planner_wf_fix import PROFILES
from tests.unit.test_requirement_planner import invocation

GOLDENS = {
    False: (
        3005,
        "3fabe52bb9dbca4d0b20a947e14f7bbb39bfdbb812c0817ced290141e62f3de7",
        "6e2953fa90dd34b46ef3e932e37576ef1c7b06a5d6a4526c2fc880a07c4a9b2f",
    ),
    True: (
        4585,
        "17099813839064dd0e29dc2cb1d428b34933b659fdbb37320de8e645d07ec1e9",
        "069fd2f9165fd2a4e5276d3eee8884dedc18e2f0d01aebf3c298204bc599a108",
    ),
}
PROBES = ("red cup plate", "蓝色杯子", "cốc xanh")


@pytest.mark.parametrize("required", [False, True])
def test_negative_target_provider_fit(required, record_property):
    rendered = _render(PROBES[0], required=required, full_language_fields=True)
    merged = replace(merged_request(), language_fields=required)
    projections = {
        "planner": rendered.response_schema,
        "merged": render_merged_request(merged).response_schema,
    }
    for name, projection in projections.items():
        complexity = measure(project_claude_response_schema(projection))
        record_property(name, complexity.as_dict())
        assert complexity.union_valued_properties <= DOCUMENTED_UNION_LIMIT, complexity
        assert complexity.optional_per_occurrence <= DOCUMENTED_OPTIONAL_LIMIT, complexity

    current = projections["planner"]
    assert current is not None
    gemini = _project_provider_json_schema(current, {})
    dependent = gemini["properties"]["requirements"]["items"]["anyOf"][1]
    assert "negative_target" in dependent["required"]
    assert len(dependent["properties"]["negative_target"]["anyOf"]) == 2

    root = Path(__file__).resolve().parents[2]
    project = root.parents[2] if root.parent.name == "worktrees" else root
    converter_path = project / ".cache/research/llama-b10883/json_schema_to_grammar.py"
    if not converter_path.is_file():
        pytest.skip("pinned offline llama.cpp converter unavailable")
    assert hashlib.sha256(converter_path.read_bytes()).hexdigest() == (
        "574c9571b0200718f570a5fc702f08358c23134adaeb1ff7b1c7d214aa01b545"
    )
    converter_class = runpy.run_path(str(converter_path))["SchemaConverter"]
    converter = converter_class(prop_order={}, allow_fetch=False, dotall=False, raw_pattern=False)
    converter.visit(current, "")
    grammar = converter.format_grammar()
    record_property("grammar_bytes", len(grammar.encode()))
    assert "requirements-item-1-negative-target" in grammar


def _render(prompt, *, required, include_image=False, full_language_fields=False):
    work = invocation(raw=prompt).model_copy(update={"enhanced_prompt": None})
    return render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=include_image,
        language_fields=required,
        count_noun=required and full_language_fields,
        relation=required and full_language_fields,
    )


@pytest.mark.parametrize("required", [False, True])
def test_planner_prompt_and_v14_schema_goldens(required, record_property):
    rendered = _render(PROBES[0], required=required)
    size, prompt_hash, wire_hash = GOLDENS[required]
    schema_bytes = json.dumps(
        rendered.response_schema, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    request = json.loads(rendered.user_text)
    versioned_hash = hashlib.sha256(b"requirement-planner-wire-v14\n" + schema_bytes).hexdigest()
    actual = (
        len(rendered.system_text.encode()),
        hashlib.sha256(rendered.system_text.encode()).hexdigest(),
        hashlib.sha256(schema_bytes).hexdigest(),
    )
    record_property("golden", actual)
    record_property("versioned_wire_sha256", versioned_hash)
    assert rendered.prompt_revision == (
        "REQUIREMENT_LEDGER_V31" if required else "REQUIREMENT_LEDGER_V30"
    )
    assert request["output_schema_revision"] == "requirement-planner-wire-v14"
    assert request["output_schema_sha256"] == versioned_hash
    assert (
        rendered.sha256
        == {
            False: "f872b4c192d3153aa77772edff501eb4032273d2da45dcf4e0e4384e69e26551",
            True: "e30db272711f5ef21b2f6907708656844b6d8526901fd6d145854111f17dab71",
        }[required]
    )
    assert actual == (size, prompt_hash, wire_hash)
    assert (
        versioned_hash
        == {
            False: "348e87a188f19027c90e5d67280fb16b78764a00d2ac9d4e28525b4bb30e21af",
            True: "02e2c489b45a5584dd86df37ef7684c05c0f89fa9d26b60c192329ef5f497d0d",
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
        pytest.skip("required mode exceeds the conservative byte bound")
    assert min(margins) >= 0, (profile.name, min(margins))


def test_offline_negative_target_token_delta(record_property):
    """Use only pinned Qwen3.5-2B tokenizer metadata. Measure wire and reply changes."""
    root_value = os.environ.get("NEG789_TOKENIZER_ROOT")
    if root_value is None:
        pytest.skip("local 2B tokenizer metadata not requested")
    project = Path(root_value)
    canonical = Path(__file__).resolve().parents[2]
    if canonical.parent.name == "worktrees":
        canonical = canonical.parents[2]
    assert project.resolve() == canonical
    profile = yaml.safe_load((canonical / "configs/dev.yaml").read_text(encoding="utf-8"))
    local = counter_artifact(canonical, Path(profile["vision"]["gguf_model_path"]))
    counter = load_counter(local)
    assert (counter.pre, counter.vocab_size, counter.merges) == ("qwen35", 248320, 247587)
    record_property("tokenizer_profile_pin", profile["vision"]["gguf_sha256"])
    for required in (False, True):
        for probe in PROBES:
            rendered = _render(probe, required=required, full_language_fields=True)
            before = json.loads(rendered.user_text)
            schema = before["output_schema"]
            schema["properties"]["contract_version"]["const"] = "3"
            dependent = schema["properties"]["requirements"]["items"]["anyOf"][1]
            del dependent["properties"]["negative_target"]
            dependent["required"].remove("negative_target")
            before["output_schema_revision"] = "requirement-planner-wire-v13"
            before["output_schema_sha256"] = requirement_planner_wire_schema_sha256(
                schema, revision=before["output_schema_revision"]
            )
            old_user = json.dumps(before, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            old, current = counter.count(old_user), counter.count(rendered.user_text)
            record_property(
                f"{required}:{probe}",
                f"system={counter.count(rendered.system_text)}, user={old}->{current}, "
                f"wire_delta={current - old}",
            )
    for tag in (0, "predicate", "text", "none"):
        current_row = {
            "segment": 0,
            "excerpt": "sample",
            "kind": "event" if tag == "none" else "negative",
            "depends_on": [] if tag in ("text", "none") else [0],
        }
        before = json.dumps(current_row, separators=(",", ":"))
        after = json.dumps({**current_row, "negative_target": tag}, separators=(",", ":"))
        record_property(f"reply_field_delta:{tag}", counter.count(after) - counter.count(before))
    for path in PROFILES:
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
        vision, planner = config["vision"], config["requirement_planner"]
        if vision["gguf_sha256"] != profile["vision"]["gguf_sha256"]:
            continue
        sizes = []
        for probe in PROBES:
            rendered = _render(
                probe,
                required=True,
                include_image=planner["include_source_image"],
                full_language_fields=True,
            )
            sizes.append(counter.count(rendered.system_text) + counter.count(rendered.user_text))
        slot = vision["context_size"] // vision["server_parallel_slots"]
        output = (
            VisionSettings.model_validate(vision).request_parameters("planner").max_output_tokens
        )
        image = vision["image_max_tokens"] if planner["include_source_image"] else 0
        margin = slot - output - image - max(sizes)
        record_property(f"profile_margin:{path.name}", margin)
        assert margin >= 0, (path.name, margin)
