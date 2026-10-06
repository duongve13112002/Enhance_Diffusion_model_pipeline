"""Additive modules cannot hide recursive parsers behind alternate spellings."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.support.json_parser_inventory import inventory, tree_inventory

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
