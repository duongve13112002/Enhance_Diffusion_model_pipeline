"""Current planner instruction pins, wire-v15 and offline tokenizer evidence."""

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
from image_correction.merged_vlm_repair import render_merged_repair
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
    # clearstate (V35): clarification adds explicit "clear" enum value and three-state prompt
    # wording; condensed system text keeps byte budget below slot ceiling.
    # n7fix6 (V52, generation probe): the edit-only passages are replaced for a generation job,
    # the structure text and counted-noun illustrations are added; the generation schema no
    # longer offers object_remove/object_replace or a selector item.
    # n7fix7 (V53): the structure text gains the shared-clause and relation-negative sentences
    # (+149 bytes); the schema bytes are unchanged.
    # n7fix8 (V54): the relation-negative sentence is replaced by the two admitted shapes (+17
    # bytes over V53); the schema bytes are unchanged.
    False: (
        2837,
        "6df61238bbef12b0e282755041f0917d7ba350307609b9a9538203ca246fd42f",
        "7b30f7c42e7e06e2f054471285f0e92bfe2191853c6567bb573e11c6b74c28a2",
    ),
    True: (
        4417,
        "c0b2b4a81b4b6fb7bc782bb4ea9d6a387166ba3e545660c89ebc267a3214b9ea",
        "55f44f6ed2ceda80605d7a3a5d4f72a37053c3c98203c89c72f24071d374f03a",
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


def _render(
    prompt, *, required, include_image=False, full_language_fields=False, edit_instruction=False
):
    work = invocation(raw=prompt).model_copy(
        update={"enhanced_prompt": None, "edit_instruction": edit_instruction}
    )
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
def test_planner_prompt_and_v15_schema_goldens(required, record_property):
    rendered = _render(PROBES[0], required=required)
    size, prompt_hash, wire_hash = GOLDENS[required]
    schema_bytes = json.dumps(
        rendered.response_schema, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    request = json.loads(rendered.user_text)
    versioned_hash = hashlib.sha256(b"requirement-planner-wire-v15\n" + schema_bytes).hexdigest()
    actual = (
        len(rendered.system_text.encode()),
        hashlib.sha256(rendered.system_text.encode()).hexdigest(),
        hashlib.sha256(schema_bytes).hexdigest(),
    )
    record_property("golden", actual)
    record_property("versioned_wire_sha256", versioned_hash)
    assert rendered.prompt_revision == "REQUIREMENT_LEDGER_V54"
    assert request["output_schema_revision"] == "requirement-planner-wire-v15"
    assert request["output_schema_sha256"] == versioned_hash
    assert (
        rendered.sha256
        == {
            False: "259a204e490ab4856f05adca95355ed3b13918ee42abdba3e4ca450284cbb291",
            True: "e351ca6c8dc71ff401229787f88f40c5b16ba3c866f69d4f4ea81b4cd411a03c",
        }[required]
    )
    assert actual == (size, prompt_hash, wire_hash)
    assert (
        versioned_hash
        == {
            False: "3e0911d001bb9f8e8f34a2916ebf740eb9a865d1845a75b5c8b389ef7cf615d8",
            True: "c89b11c0b27e66432756f7f02eae5ddbbf003b97982c10db84726db9989429e1",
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


@pytest.mark.parametrize("required", [False, True])
@pytest.mark.parametrize("mode", ["edit", "generate"])
def test_v15_keeps_v14_rules_on_shared_and_repair_surfaces(required, mode):
    work = invocation(raw=PROBES[0]).model_copy(update={"edit_instruction": mode == "edit"})
    standalone, standalone_repair = (
        render_requirement_planner_prompt(
            work,
            attempt=kind,
            previous_content="{}" if kind is PlannerAttemptKind.REPAIR else None,
            include_source_image=mode == "edit",
            language_fields=required,
            count_noun=required,
            relation=required,
        ).system_text
        for kind in (PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR)
    )
    base = render_merged_request(replace(merged_request(mode=mode), language_fields=required))
    merged_repair = render_merged_repair(
        base, previous_reply="{}", issue_codes=("plan_untrusted",)
    ).system_text
    fragments = (
        "Missing/false means review.",
        "Kinds: entity (thing/person/animal/place), attribute (property), count, identity",
        "relation (spatial/physical), event (action), global (scene/style/view/layout), negative.",
        "Bind and choose change_kind by meaning.",
        "One negative per excluded entity: index in depends_on, "
        "entity and excluded qualifiers in scope",
        "predicate, visible participants, never flagged.",
        "Text with change_kind text: one verbatim quoted display string.",
        "Writing/letters/captions/logos/watermarks without a concrete string "
        "are entity exclusions.",
        "Text identity shows a string; text negative excludes it.",
    )
    # n7fix6: a standalone generation job carries the generation wording for these passages
    # (no command event, no source selector); an edit keeps the text, merged included.
    edit_only = (
        "requested_edit only on removal/swap negatives and their command events "
        "(object_remove/object_replace/text); omit/false per schema for depicted actions, "
        "relations, new items, absence, preservation, exceptions, double negation.",
        "distinct retained non-command indexes",
        "source_selectors: [] except solely to locate removal/swap targets in source.",
    )
    for system_text in (standalone, standalone_repair, base.system_text, merged_repair):
        assert all(fragment in system_text for fragment in fragments)
        assert all((fragment in system_text) == (mode == "edit") for fragment in edit_only)
        if mode != "edit":
            assert "requested_edit is false." in system_text
            assert "source_selectors: []." in system_text
    for system_text in (standalone, standalone_repair, base.system_text, merged_repair):
        assert ("negation_quote" in system_text) is required
        assert ("An in-place attribute binds one retained entity" in system_text) == (
            mode == "edit"
        )
    assert "keeps every other item's excerpt and kind unchanged" in standalone_repair
    assert "Preserve source selector quotes" in standalone_repair
    assert "Keep every negative's exact clause" in merged_repair
    assert "keep source selector quotes" in merged_repair
    assert "For an operation refusal, preserve the declared edit kinds" in merged_repair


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


def test_operation_edit_guidance_fits_local_tokenizer_slots(record_property):
    root_value = os.environ.get("NEG789_TOKENIZER_ROOT")
    if root_value is None:
        pytest.skip("local 2B tokenizer metadata not requested")
    project = Path(root_value)
    canonical = Path(__file__).resolve().parents[2]
    if canonical.parent.name == "worktrees":
        canonical = canonical.parents[2]
    assert project.resolve() == canonical
    profile = yaml.safe_load((canonical / "configs/dev.yaml").read_text(encoding="utf-8"))
    model = profile["vision"]
    counter = load_counter(counter_artifact(canonical, Path(model["gguf_model_path"])))
    prompts = (
        "Change her jacket from blue to dark green.",
        "Đổi bát mì trên bàn thành một bát phở bò.",
        "Doi bat mi tren ban thanh mot bat pho bo.",
    )
    for path in PROFILES:
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
        vision, planner = config["vision"], config["requirement_planner"]
        if vision["gguf_sha256"] != model["gguf_sha256"]:
            continue
        slot = vision["context_size"] // vision["server_parallel_slots"]
        output = (
            VisionSettings.model_validate(vision).request_parameters("planner").max_output_tokens
        )
        image = vision["image_max_tokens"] if planner["include_source_image"] else 0
        for required in (False, True):
            totals = []
            deltas = []
            for prompt in prompts:
                common = {
                    "required": required,
                    "full_language_fields": True,
                    "include_image": planner["include_source_image"],
                }
                plain, edit = (
                    _render(prompt, edit_instruction=flag, **common) for flag in (False, True)
                )
                plain_payload = json.loads(plain.user_text)
                edit_payload = json.loads(edit.user_text)
                assert plain_payload.pop("output_schema_sha256") != edit_payload.pop(
                    "output_schema_sha256"
                )
                plain_schema = plain_payload.pop("output_schema")
                edit_schema = edit_payload.pop("output_schema")
                assert "object_replace" not in json.dumps(plain_schema)
                assert "object_replace" in json.dumps(edit_schema)
                assert plain_payload == edit_payload
                plain_tokens = counter.count(plain.system_text) + counter.count(plain.user_text)
                edit_tokens = counter.count(edit.system_text) + counter.count(edit.user_text)
                totals.append(edit_tokens)
                deltas.append(edit_tokens - plain_tokens)
            margin = slot - output - image - max(totals)
            record_property(f"{path.name}:{required}", f"margin={margin}; delta={max(deltas)}")
            assert margin >= 0, (path.name, required, margin)
