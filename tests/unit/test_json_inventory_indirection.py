"""Additive modules cannot hide recursive parsers behind alternate spellings."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.support.json_parser_inventory import UNKNOWN, inventory, tree_inventory

UNBOUNDED_FORMS = (
    'import json\ngetattr(json, "loads")(data)',
    'import json\nparse = getattr(json, "loads")\nparse(data)',
    "import json\ngetattr(json, method)(data)",
    "import json\nparse = json.loads\nparse(data)",
    "import json\nself.parse = json.loads\nself.parse(data)",
    "import json\nfrom functools import partial as bind\nparse = bind(json.loads)\nparse(data)",
    "import json, functools\nfunctools.partial(json.loads)(data)",
    "from json import JSONDecoder as D\nd = D()\nd.decode(data)",
    "import json\nself.decoder: json.JSONDecoder = json.JSONDecoder()\nself.decoder.decode(data)",
    "import json\nself.decoder: json.JSONDecoder\nself.decoder.decode(data)",
    "from json import JSONDecoder as D\nself.decoder: D | None\nself.decoder.decode(data)",
    'import json\nself.decoder: "json.JSONDecoder"\nself.decoder.decode(data)',
    "import json\nself.decoder = json.JSONDecoder()\nparse = self.decoder.decode\nparse(data)",
    "from json import JSONDecoder as D\ndef parse(d: D):\n    return d.decode(data)",
    "from pydantic import BaseModel\nclass Model(BaseModel): pass\n"
    "parse = Model.model_validate_json\nparse(data)",
    "parse = response.json\nparse()",
    "parse = request.json\nawait parse()",
    "import orjson as j\nparse = j.loads\nparse(data)",
    "import ujson as j\nj.load(stream)",
    "import json\nparse = wrapper(json.loads)\nparse(data)",
    "import json\nparsers = [json.loads]\nparsers[0](data)",
    "import json\nparse, other = json.loads, None\nparse(data)",
    "import json\nparsers['parse'] = json.loads\nparsers[key](data)",
    "import json\ndef factory(): return json.loads\nfactory()(data)",
    "import json\nparse = json.loads\nparse = opaque\nparse(data)",
    '@app.post("/x")\ndef endpoint(*, body: Model): pass',
    '@app.post("/x")\ndef endpoint(body: dict): pass',
    '@app.post("/x")\ndef endpoint(body: list[dict]): pass',
    '@app.post("/x")\ndef endpoint(body: dict | None): pass',
    '@app.post("/x")\ndef endpoint(body: "Model"): pass',
    "from pydantic import BaseModel as B\nclass M(B): pass\n"
    '@app.post("/x")\ndef endpoint(body: M): pass',
    '@app.post("/x")\ndef endpoint(body: Annotated[Any, Body()]): pass',
    '@app.post("/x")\ndef endpoint(body: Annotated[Any, Depends(Model)]): pass',
    '@app.api_route("/x", methods=["POST"])\ndef endpoint(body: Model): pass',
    'def endpoint(body: Model): pass\napp.add_api_route("/x", endpoint)',
    'def endpoint(body: Model): pass\napp.add_api_route("/x", endpoint=endpoint)',
    'from external import endpoint\napp.add_api_route("/x", endpoint)',
    'register = app.api_route\n@register("/x")\ndef endpoint(body: Model): pass',
    'register = app.add_api_route\nregister("/x", unresolved_endpoint)',
    '@app.post("/x")\ndef endpoint(body = Depends(Model)): pass',
    "def dependency(body: Model): return body\n"
    '@app.post("/x")\ndef endpoint(body = Depends(dependency)): pass',
    '@app.post("/x")\ndef endpoint(body = Depends(unresolved)): pass',
    "await websocket.receive_json()",
    "parse = websocket.receive_json\nawait parse()",
)


@pytest.mark.parametrize("snippet", UNBOUNDED_FORMS)
def test_additive_module_indirection_changes_closed_inventory(
    snippet: str, project_tmp: Path
) -> None:
    source = project_tmp / "package"
    source.mkdir()
    (source / "existing.py").write_text("value = 1\n", encoding="utf-8")
    approved = inventory(source)
    (source / "added.py").write_text(
        "from pydantic import BaseModel\nclass Model(BaseModel): pass\n" + snippet,
        encoding="utf-8",
    )
    actual = inventory(source)
    assert actual != approved
    assert any(not row["bounded"] for row in actual)


@pytest.mark.parametrize(
    "snippet",
    [
        "from image_correction.json_depth import loads_bounded as parse\nparse(data, max_depth=64)",
        "import image_correction.json_depth as d\n"
        "parse = d.loads_bounded\nparse(data, max_depth=64)",
        "from image_correction.json_depth import loads_bounded\n"
        "from functools import partial\nparse = partial(loads_bounded, max_depth=64)\nparse(data)",
    ],
)
def test_bounded_alias_requires_proven_qualified_origin(snippet: str) -> None:
    rows = tree_inventory("added.py", ast.parse(snippet), {"Model"})
    assert rows and all(row["bounded"] for row in rows)


def test_spoofed_bounded_helper_is_not_allowlisted() -> None:
    rows = tree_inventory(
        "added.py", ast.parse("from unknown import loads_bounded\nloads_bounded(data)"), set()
    )
    # A familiar helper name outside the reviewed leaf is an unknown capability.
    assert rows and all(not row["bounded"] for row in rows)


def test_unknown_rebinding_cannot_keep_bounded_proof() -> None:
    rows = tree_inventory(
        "added.py",
        ast.parse(
            "from image_correction.json_depth import loads_bounded\n"
            "parse = loads_bounded\nparse = opaque\nparse(data)"
        ),
        set(),
    )
    assert rows and all(not row["bounded"] for row in rows)


def test_cyclic_alias_resolution_rejects_instead_of_hanging() -> None:
    with pytest.raises(ValueError, match="unresolved parser capability cycle"):
        tree_inventory("added.py", ast.parse("a = b.json\nb = a.json\na(data)"), set())


@settings(max_examples=20)
@given(st.integers(1, 8), st.sampled_from(["loads", "load"]))
def test_generated_alias_chains_cannot_erase_parser(count: int, method: str) -> None:
    lines = ["import json", f"alias0 = getattr(json, {method!r})"]
    lines.extend(f"alias{i} = alias{i - 1}" for i in range(1, count))
    lines.append(f"alias{count - 1}(data)")
    rows = tree_inventory("added.py", ast.parse("\n".join(lines)), set())
    assert rows and all(not row["bounded"] for row in rows)


# Every spelling below reaches a parser origin through a reference the resolver cannot prove
# bounded. The invariant: an unproven reference is a recorded unbounded row, never silence.
REFERENCE_SWEEP_FORMS = {
    "default_arg": "import json\ndef f(parse=json.loads):\n    return parse(data)",
    "kwonly_default": "import json\ndef f(*, parse=json.loads):\n    return parse(data)",
    "lambda_default": "import json\nf = lambda body, parse=json.loads: parse(body)",
    "for_target": "import json\nfor parse in (json.loads,):\n    parse(data)",
    "comprehension": "import json\n[p(d) for p in (json.loads,) for d in data]",
    "walrus_module": "import json\n(p := json.loads)(data)",
    "walrus_function": "import json\ndef f(d):\n    return (p := json.loads)(d)",
    "dunder_call": "import json\njson.loads.__call__(data)",
    "dunder_wrapped": "import json\njson.loads.__wrapped__(data)",
    "dunder_globals": "import json\njson.loads.__globals__['_default_decoder']",
    "module_dict": "import json\njson.__dict__['loads'](data)",
    "module_dict_assigned": "import json\nns = json.__dict__\nns['loads'](data)",
    "getattribute": "import json\njson.__getattribute__('loads')(data)",
    "dunder_import": "__import__('json').loads(data)",
    "builtins_import": "import builtins\nbuiltins.__import__('json')",
    "importlib": "import importlib\nimportlib.import_module('json').loads(data)",
    "importlib_alias": "from importlib import import_module as load\nload('json')",
    "importlib_dynamic": "import importlib\nimportlib.import_module(name)",
    "importlib_depth_module": (
        "import importlib\nimportlib.import_module('image_correction.json_depth').json"
    ),
    "sys_modules": "import sys\nimport json\nsys.modules['json'].loads(data)",
    "globals_module": "import json\nglobals()['json'].loads(data)",
    "locals_function": (
        "import json\ndef f(d):\n    parse = json.loads\n    return locals()['parse'](d)"
    ),
    "eval_code": "import json\neval('json.loads')(data)",
    "decorator": "import json\n@json.loads\ndef g(): pass",
    "decoder_subclass": "import json\nclass D(json.JSONDecoder): pass\nD().decode(data)",
    "decoder_subclass_super": (
        "import json\nclass D(json.JSONDecoder):\n    def decode(self, text):\n"
        "        return super().decode(text)"
    ),
    "decoder_subclass_chain": (
        "import json\nclass D(json.JSONDecoder): pass\nclass E(D): pass\nE().raw_decode(data)"
    ),
    "decoder_scan_once": "import json\njson.JSONDecoder().scan_once(data, 0)",
    "decoder_class_alias": "import json\nDecoder = json.JSONDecoder\nDecoder().decode(data)",
    "decoder_unused_export": "import json\nDECODER = json.JSONDecoder()",
    "alias_unused_export": "import json\nparse = json.loads",
    "alias_class_attr": "import json\nclass C:\n    parse = json.loads\nC().parse(data)",
    "scanner_internal": "import json\njson.scanner.make_scanner(ctx)",
    "scanner_from": "from json.scanner import make_scanner\nmake_scanner(ctx)(data, 0)",
    "json_decoder_internal": "import json\njson.decoder.JSONObject",
    "json_from_decoder_module": "from json import decoder\ndecoder.py_scanstring(data, 0)",
    "simplejson": "import simplejson\nsimplejson.loads(data)",
    "simplejson_from": "from simplejson import loads\nloads(data)",
    "simplejson_alias": "import simplejson as sj\nsj.loads(data)",
    "rapidjson": "import rapidjson\nrapidjson.loads(data)",
    "ruamel": "from ruamel.yaml import YAML\nYAML().load(data)",
    "msgspec": "import msgspec\nmsgspec.json.decode(data)",
    "star_json": "from json import *\nloads(data)",
    "star_depth": "from image_correction.json_depth import *\nloads_bounded(data)",
    "yaml_compose": "import yaml\nyaml.compose(data)",
    "yaml_compose_all": "from yaml import compose_all as compose\ncompose(data)",
    "yaml_compose_escape": "import yaml\ndef f():\n    return yaml.compose",
    "yaml_parse": "import yaml\nlist(yaml.parse(data))",
    "yaml_loader_arg": "import yaml\nyaml.load(data, Loader=yaml.SafeLoader)",
    "yaml_loader_base": "import yaml\nclass L(yaml.SafeLoader): pass",
    "yaml_from_loader_base": "from yaml import SafeLoader\nclass L(SafeLoader): pass",
    "orjson_dunder": "import orjson\norjson.loads.__call__(data)",
    "ujson_scan": "import ujson\nujson.decode(data)",
    "pydantic_core_dunder": "import pydantic_core\npydantic_core.__dict__['from_json'](data)",
    "reexport_depth_json": "from image_correction.json_depth import json\njson.loads(data)",
    "reexport_depth_attr": "import image_correction.json_depth as d\nd.json.loads.__call__(data)",
    "reexport_other_module": (
        "from image_correction.knowledge_import import json\njson.__dict__['loads']"
    ),
    "sys_modules_get": "import sys\nimport json\nsys.modules.get('json').loads(data)",
    "relative_reexport": "from . import knowledge_import as k\nk.json.loads.__call__(data)",
    "relative_reexport_from": "from .json_depth import json\njson.loads(data)",
    "relative_star": "from .json_depth import *\nloads_bounded(data)",
    "bounded_call_hides_walrus": (
        "import json\nfrom image_correction.json_depth import loads_bounded\n"
        "loads_bounded((p := json.loads)(data), max_depth=1)"
    ),
    "bounded_call_parser_hook": (
        "import json\nfrom image_correction.json_depth import loads_bounded\n"
        "loads_bounded(data, max_depth=1, object_hook=json.loads)"
    ),
    "getattr_dunder_const": "import json\ngetattr(json.loads, '__call__')(data)",
    "parse_raw": "Model.parse_raw(data)",
    "parse_file": "Model.parse_file(path)",
    "bare_module": "import json\njson",
    "bare_loads": "import json\njson.loads",
    "lambda_return": "import json\nf = lambda: json.loads\nf()(data)",
    "dict_of_parsers": "import json\nparsers = {'a': json.loads}\nparsers['a'](data)",
    "conditional": "import json\nx = json.loads if flag else None\nx(data)",
    "body_alias_dict": (
        "app = FastAPI()\nPayload = dict\n@app.post('/x')\ndef endpoint(body: Payload): return body"
    ),
    "body_alias_chain": (
        "app = FastAPI()\nPayload = dict\nAlias = Payload\n@app.post('/x')\n"
        "def endpoint(body: Alias): return body"
    ),
    "body_alias_generic": (
        "app = FastAPI()\nPayload = typing.Dict[str, Any]\n@app.post('/x')\n"
        "def endpoint(body: Payload): return body"
    ),
    "body_alias_union": (
        "app = FastAPI()\nPayload = dict | None\n@app.post('/x')\n"
        "def endpoint(body: Payload): return body"
    ),
    "body_alias_annotated": (
        "app = FastAPI()\nPayload = Annotated[dict, Body()]\n@app.post('/x')\n"
        "def endpoint(body: Payload): return body"
    ),
    "body_alias_container": (
        "app = FastAPI()\nPayload = list\n@app.post('/x')\ndef endpoint(body: Payload): pass"
    ),
    "body_alias_mapping": (
        "app = FastAPI()\nfrom typing import Mapping\n@app.post('/x')\n"
        "def endpoint(body: Mapping[str, int]): pass"
    ),
    "body_dotted_model": (
        "import pydantic\nclass M(pydantic.BaseModel): pass\napp = FastAPI()\n"
        "@app.post('/x')\ndef endpoint(body: M): pass"
    ),
    "body_dataclass": (
        "from dataclasses import dataclass\n@dataclass\nclass P:\n    a: int\napp = FastAPI()\n"
        "@app.post('/x')\ndef endpoint(body: P): pass"
    ),
    "body_typeddict": (
        "from typing import TypedDict\nclass T(TypedDict):\n    a: int\napp = FastAPI()\n"
        "@app.post('/x')\ndef endpoint(body: T): pass"
    ),
    "body_opaque_alias": (
        "app = FastAPI()\nCreated = type('P', (dict,), {})\n@app.post('/x')\n"
        "def endpoint(body: Created): pass"
    ),
    "body_dict_subclass": (
        "class P(dict): pass\napp = FastAPI()\n@app.post('/x')\ndef endpoint(body: P): pass"
    ),
}

BOUNDED_OR_SAFE_FORMS = {
    "bounded_call": (
        "from image_correction.json_depth import loads_bounded, validate_json_bounded\n"
        "loads_bounded(data, max_depth=64)\nvalidate_json_bounded(Model, data, max_depth=64)"
    ),
    "bounded_alias_call": (
        "from image_correction.json_depth import loads_bounded as parse\nparse(data, max_depth=64)"
    ),
    "bounded_partial_alias": (
        "from image_correction.json_depth import loads_bounded\nfrom functools import partial\n"
        "parse = partial(loads_bounded, max_depth=64)\nparse(data)"
    ),
    "serialization_only": (
        "import json\nimport yaml\nfrom pydantic_core import PydanticCustomError\n"
        "def dump(value):\n    try:\n        return json.dumps(value).encode()\n"
        "    except (TypeError, json.JSONDecodeError):\n"
        "        raise PydanticCustomError('x', 'y') from None\n"
        "yaml.safe_dump(value)\nyaml.dump(value, Dumper=yaml.SafeDumper)\n"
        "json.detect_encoding(b'')"
    ),
    "decoder_with_bounded_token": (
        "import json\nfrom image_correction.json_depth import decode_string_token\n"
        "_DECODER = json.JSONDecoder()\ndecode_string_token(_DECODER, raw, 0)"
    ),
    "constant_import_non_parser": "import importlib\nimportlib.import_module('torch')",
    "no_arg_locals_without_parser": "def f(a):\n    values = locals()\n    return values",
    "vars_with_non_parser_arg": "import json\nvars(socket)['x']",
    "route_with_depends_dataclass": (
        "from dataclasses import dataclass\n@dataclass\nclass P:\n    a: int\n"
        "def auth(request: Request): return None\n"
        "app = FastAPI()\n@app.get('/x')\ndef endpoint(p: P | None = Depends(auth)): pass"
    ),
    "route_request_only": (
        "app = FastAPI()\n@app.get('/x')\nasync def endpoint(request: Request): pass"
    ),
    "scalar_route_param": (
        "app = FastAPI()\n@app.get('/x')\ndef endpoint(item: int, name: str): pass"
    ),
}

# Forms that must resolve to the explicit unknown-capability marker (not merely a named row).
UNKNOWN_MARKER_FORMS = (
    "default_arg",
    "kwonly_default",
    "lambda_default",
    "for_target",
    "comprehension",
    "walrus_module",
    "walrus_function",
    "dunder_call",
    "dunder_wrapped",
    "module_dict",
    "module_dict_assigned",
    "getattribute",
    "dunder_import",
    "importlib",
    "importlib_alias",
    "importlib_dynamic",
    "sys_modules",
    "globals_module",
    "eval_code",
    "decorator",
    "decoder_scan_once",
    "alias_unused_export",
    "decoder_unused_export",
    "scanner_internal",
    "simplejson",
    "simplejson_from",
    "simplejson_alias",
    "yaml_compose_escape",
    "star_json",
)


def swept_rows(snippet: str) -> list[dict[str, object]]:
    return tree_inventory("added.py", ast.parse(snippet), {"Model"})


@pytest.mark.parametrize(
    "snippet",
    [pytest.param(value, id=name) for name, value in REFERENCE_SWEEP_FORMS.items()],
)
def test_reference_sweep_forms_change_the_closed_inventory(snippet: str, project_tmp: Path) -> None:
    source = project_tmp / "package"
    source.mkdir()
    (source / "existing.py").write_text("value = 1\n", encoding="utf-8")
    approved = inventory(source)
    (source / "added.py").write_text(
        "from pydantic import BaseModel\nclass Model(BaseModel): pass\n" + snippet,
        encoding="utf-8",
    )
    actual = inventory(source)
    assert actual != approved
    assert any(not row["bounded"] for row in actual)


@pytest.mark.parametrize("name", UNKNOWN_MARKER_FORMS)
def test_unproven_reference_emits_the_unknown_marker(name: str) -> None:
    rows = swept_rows(REFERENCE_SWEEP_FORMS[name])
    assert any(row["parser"] == UNKNOWN for row in rows), (name, rows)


@pytest.mark.parametrize("name", ["yaml_compose", "yaml_compose_all"])
def test_yaml_composers_are_explicit_unbounded_inventory_rows(name: str) -> None:
    rows = swept_rows(REFERENCE_SWEEP_FORMS[name])
    assert [row["parser"] for row in rows] == ["yaml." + name.removeprefix("yaml_")]
    assert all(not row["bounded"] for row in rows)


@pytest.mark.parametrize(
    "name",
    [
        "decoder_subclass",
        "decoder_subclass_super",
        "decoder_subclass_chain",
        "yaml_loader_base",
        "yaml_from_loader_base",
    ],
)
def test_parser_subclass_is_a_recorded_class_base_row(name: str) -> None:
    rows = swept_rows(REFERENCE_SWEEP_FORMS[name])
    assert any(str(row["parser"]).startswith("class-base:") for row in rows), rows
    assert all(not row["bounded"] for row in rows)


@pytest.mark.parametrize(
    "name",
    [
        "body_alias_dict",
        "body_alias_chain",
        "body_alias_generic",
        "body_alias_union",
        "body_alias_annotated",
        "body_alias_container",
        "body_alias_mapping",
        "body_dotted_model",
        "body_dataclass",
        "body_typeddict",
        "body_opaque_alias",
        "body_dict_subclass",
    ],
)
def test_aliased_body_types_are_framework_body_rows(name: str) -> None:
    rows = swept_rows(REFERENCE_SWEEP_FORMS[name])
    assert any(row["parser"] == "FASTAPI-BODY" for row in rows), rows


@pytest.mark.parametrize(
    "snippet",
    [pytest.param(value, id=name) for name, value in BOUNDED_OR_SAFE_FORMS.items()],
)
def test_bounded_and_serialization_references_add_no_unproven_rows(snippet: str) -> None:
    rows = swept_rows(snippet)
    assert all(row["bounded"] for row in rows), rows
    assert all(row["parser"] != UNKNOWN for row in rows), rows


def test_bounded_origin_positive_control_is_recorded_as_bounded() -> None:
    rows = swept_rows(BOUNDED_OR_SAFE_FORMS["bounded_call"])
    assert [row["parser"] for row in rows] == ["loads_bounded", "validate_json_bounded"]
    assert all(row["bounded"] for row in rows)


PARSER_REFERENCES = (
    "json.loads",
    "json.load",
    "json",
    "json.JSONDecoder",
    "json.decoder.JSONDecoder",
    "json.scanner",
    "json.loads.__call__",
    "json.__dict__",
    "yaml.safe_load",
    "yaml.compose",
    "orjson.loads",
    "ujson.decode",
    "pydantic_core.from_json",
    "simplejson.loads",
    "loads",
)
SERIALIZATION_REFERENCES = (
    "json.dumps",
    "json.dump",
    "json.JSONDecodeError",
    "json.JSONEncoder",
    "yaml.YAMLError",
    "yaml.safe_dump",
    "pydantic_core.PydanticCustomError",
)
REFERENCE_POSITIONS = (
    "def handler(parse={ref}):\n    return parse(data)",
    "for parse in ({ref},):\n    parse(data)",
    "values = [parse(data) for parse in ({ref},)]",
    "{ref}",
    "(parse := {ref})(data)",
    "@{ref}\ndef handler(): pass",
    "if {ref}:\n    pass",
    "alias = {ref}",
    "callbacks = ({ref}, None)",
    "class Holder:\n    attribute = {ref}\nHolder().attribute(data)",
    "print({ref})",
    "assert {ref}",
)
PARSER_PRELUDE = (
    "import json, yaml, orjson, ujson, simplejson, pydantic_core\nfrom json import loads\n"
)


@settings(max_examples=60)
@given(st.sampled_from(PARSER_REFERENCES), st.sampled_from(REFERENCE_POSITIONS))
def test_any_parser_reference_in_any_position_is_recorded_unbounded(
    reference: str, position: str
) -> None:
    rows = swept_rows(PARSER_PRELUDE + position.format(ref=reference))
    assert any(not row["bounded"] for row in rows), (reference, position)


@settings(max_examples=40)
@given(st.sampled_from(SERIALIZATION_REFERENCES), st.sampled_from(REFERENCE_POSITIONS))
def test_serialization_members_never_create_parser_rows(reference: str, position: str) -> None:
    source = PARSER_PRELUDE + "from pydantic_core import PydanticCustomError\n"
    # Serialization members are not callables that decode input, so no position makes
    # them a parser; positions that would call them as parsers still stay unflagged.
    rows = swept_rows(source + position.format(ref=reference))
    assert not [row for row in rows if reference in str(row.get("call", ""))], rows
