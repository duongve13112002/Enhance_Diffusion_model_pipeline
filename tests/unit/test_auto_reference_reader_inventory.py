"""Package-wide fail-closed registration of readers and their helper/callback edges.

The reviewed manifest registers qualified sites, full executable AST bodies and all
incoming references. It deliberately over-approximates attribute names (including
source-only `.data` and configuration `.references`): adding a reader, moving a read,
changing a helper return or adding an unguarded caller requires explicit review.
The pipeline taint scan separately proves guard dominance at dispatch roots.
"""

from __future__ import annotations

import ast
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

import image_correction
from tests.unit.test_auto_reference_use_guard import TaintScan, _located, _pipeline_tree

MANIFEST = Path(__file__).with_name("auto_reference_reader_sites.json")
REFERENCE_ATTRIBUTES = frozenset(
    {"references", "reference_images", "identity_items", "blobs", "images", "data"}
)


def package_trees() -> dict[str, ast.Module]:
    root = Path(image_correction.__file__).parent
    return {
        p.relative_to(root).as_posix(): ast.parse(p.read_text(encoding="utf-8"))
        for p in sorted(root.rglob("*.py"))
    }


def inventory(trees: dict[str, ast.Module]) -> dict[str, Any]:
    """Register reads and the transitive incoming helper/callback graph without type trust."""
    bodies: dict[str, ast.AST] = {}
    reads: dict[str, Counter[str]] = {}
    references: dict[str, set[str]] = {}
    for module, tree in trees.items():
        imports = {
            alias.asname or alias.name: alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            for alias in node.names
        }
        for item in _located(tree):
            node = item.node
            key = f"{module}:{item.scope}"
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                qualname = f"{item.scope}.{node.name}" if item.scope else node.name
                bodies[f"{module}:{qualname}"] = node
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                references.setdefault(key, set()).add(node.attr)
                if node.attr in REFERENCE_ATTRIBUTES:
                    reads.setdefault(key, Counter())[ast.unparse(node)] += 1
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                references.setdefault(key, set()).add(imports.get(node.id, node.id))
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in {"getattr", "vars"}
                and any(
                    isinstance(arg, ast.Constant) and arg.value in REFERENCE_ATTRIBUTES
                    for arg in node.args
                )
            ):
                reads.setdefault(key, Counter())[ast.unparse(node)] += 1
    registered = set(reads)
    changed = True
    while changed:
        names = {key.rsplit(":", 1)[1].rsplit(".", 1)[-1] for key in registered}
        callers = {key for key, names_used in references.items() if names_used & names}
        changed = not callers <= registered
        registered |= callers
    result: dict[str, Any] = {}
    graph: dict[str, dict[str, str]] = {}
    for key in sorted(registered):
        module, _ = key.split(":", 1)
        node = bodies.get(key, trees[module])
        digest = hashlib.sha256(ast.dump(node, include_attributes=False).encode()).hexdigest()
        if key in reads:
            result[key] = {"reads": dict(sorted(reads[key].items())), "ast_sha256": digest}
        graph.setdefault(module, {})[key] = digest
    # The complete incoming graph is bound per module to keep the checked-in registry
    # compact. New/changed helper and callback paths cannot silently extend a grant.
    result["incoming_graph"] = {
        module: hashlib.sha256(json.dumps(sites, sort_keys=True).encode()).hexdigest()
        for module, sites in sorted(graph.items())
    }
    return result


def test_package_readers_and_every_transitive_incoming_edge_are_registered() -> None:
    expected = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert inventory(package_trees()) == expected["sites"]


@pytest.mark.parametrize(
    "module", ["correction_pipeline.py", "openai_images_correction_route.py", "new_helper.py"]
)
@pytest.mark.parametrize("annotation", ["EditRequest", "bytes", "object"])
def test_new_helper_readers_fail_registration(module: str, annotation: str) -> None:
    trees = package_trees()
    baseline = inventory(trees)
    helper = ast.parse(
        f"def _review_unguarded_reference_reader(request: {annotation}) -> bytes:\n"
        "    return request.references[0].image.data if request.references else b''\n"
    )
    if module not in trees:
        trees[module] = helper
    else:
        trees[module].body.extend(helper.body)
    assert inventory(trees) != baseline


@pytest.mark.parametrize("annotated", [False, True])
def test_sol_s1_parameter_and_return_taint_cannot_escape_as_bytes(annotated: bool) -> None:
    tree = _pipeline_tree()
    annotation = ": EditRequest" if annotated else ""
    tree.body.extend(
        ast.parse(
            f"def _review_unguarded_reference_reader(request{annotation}) -> bytes:\n"
            "    alias = request.references\n"
            "    return alias[0].image.data if alias else b''\n"
        ).body
    )
    run = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "run")
    run.body.append(
        ast.parse(
            "hashlib.sha256(_review_unguarded_reference_reader(work.edit_request)).hexdigest()"
        ).body[0]
    )
    scan = TaintScan(tree)
    assert "_review_unguarded_reference_reader" in scan.return_taint
    assert any("reference" in item for item in scan.violations), scan.violations


def test_adding_a_caller_of_an_existing_reader_requires_registration() -> None:
    trees = package_trees()
    baseline = inventory(trees)
    trees["new_caller.py"] = ast.parse(
        "from image_correction.reference_downscale import cap_request_references as read\n"
        "def new_consumer(request):\n"
        "    return read(request)\n"
    )
    changed = inventory(trees)
    assert "new_caller.py" in changed["incoming_graph"]
    assert changed != baseline
