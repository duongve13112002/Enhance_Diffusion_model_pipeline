"""Secondary exact call-site allowlists; the primary gate is the live store lease.

Attempt 7 adds the release-gate inventory: the private reader has exactly three callers
inside the access layer, every transport invocation that can carry automatic material
runs through ``release_to_transport`` or its async twin, wire recipes are built only by
the three qualified consumers, and the gate-consumer modules start threads only through
the admitted seams or on byte-free paths.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

import pytest

import image_correction

EXPECTED = Counter(
    {
        ("auto_reference_access.py", "_read", "read_auto_reference_image"): 1,
        ("correction_jobs.py", "read_artifact", "_read_artifact_record"): 1,
        ("correction_jobs.py", "read_auto_reference_image", "_read_artifact_record"): 1,
        ("correction_jobs.py", "_read_artifact_record", "_read_stable_artifact"): 1,
        # Integrity reads compare content/digest and export metadata/counts only.
        ("correction_jobs.py", "add_artifact", "_read_stable_artifact"): 2,
        ("correction_jobs.py", "_purge_auto_reference_images_locked", "_read_stable_artifact"): 1,
        (
            "reviewed_authorizations.py",
            "_dispatch_auto_reference_grant",
            "bound_auto_reference_lease",
        ): 1,
    }
)
DOORS = {row[2] for row in EXPECTED}

# The release gate inventory (A7): callers of the private reader, every transport
# invocation carrying automatic material, and every wire-recipe construction.
GATE_EXPECTED = Counter(
    {
        ("auto_reference_access.py", "verify_material", "_read"): 1,
        ("auto_reference_access.py", "_encode", "_read"): 1,
        ("auto_reference_access.py", "transformed_reference", "_read"): 2,
        ("openai_images_editor.py", "_invoke_transport", "release_to_transport_async"): 1,
        ("openai_images_editor.py", "edit", "release_to_transport"): 1,
        ("gemini_editor.py", "edit", "release_to_transport_async"): 1,
        ("qwen_client.py", "request_inline_completion", "release_to_transport"): 1,
        ("qwen_client.py", "request_inline_completion", "release_to_transport_async"): 1,
        ("openai_images_editor.py", "_multipart_file", "ReferenceWireValue"): 1,
        ("gemini_editor.py", "_image_block", "ReferenceWireValue"): 1,
        ("qwen_client.py", "_build_inline_messages", "ReferenceWireValue"): 1,
    }
)
GATE_NAMES = {row[2] for row in GATE_EXPECTED}

# Modules that hold automatic material between preparation and transport. They may start
# threads only through the admitted seams; the listed byte-free seams are the exceptions.
GATE_CONSUMER_MODULES = (
    "auto_reference_access.py",
    "auto_reference_audit.py",
    "auto_reference_execution.py",
    "auto_references.py",
    "gemini_editor.py",
    "openai_images_editor.py",
    "qwen_client.py",
    "visual_composition.py",
    "visual_verifier.py",
)
THREAD_SEAMS = {"to_thread", "run_in_executor", "ThreadPoolExecutor", "Thread", "Timer"}
EXPECTED_SEAMS = Counter(
    {
        # The managed pool enters and leaves its context off the loop; no bytes cross.
        ("qwen_client.py", "_release", "to_thread"): 1,
        ("qwen_client.py", "lease", "to_thread"): 1,
    }
)
ADMITTED_SEAMS = {"submit_ephemeral_cpu_work", "run_admitted_thread", "run_non_abandonable_thread"}


def _owner_walk(trees):
    def walk(node, filename, owner="<module>"):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            owner = node.name
        yield node, filename, owner
        for child in ast.iter_child_nodes(node):
            yield from walk(child, filename, owner)

    for name, tree in trees.items():
        yield from walk(tree, name)


def call_sites(trees):
    found = Counter()
    for node, filename, owner in _owner_walk(trees):
        if isinstance(node, ast.Attribute) and node.attr in DOORS:
            found[(filename, owner, node.attr)] += 1
    return found


def _called_name(node):
    if isinstance(node, ast.Call):
        func = node.func
        return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    return None


def gate_sites(trees):
    found = Counter()
    for node, filename, owner in _owner_walk(trees):
        name = _called_name(node)
        if name in GATE_NAMES:
            found[(filename, owner, name)] += 1
    return found


def thread_seams(trees):
    found = Counter()
    for node, filename, owner in _owner_walk(trees):
        if filename not in GATE_CONSUMER_MODULES:
            continue
        name = _called_name(node)
        if name in THREAD_SEAMS:
            found[(filename, owner, name)] += 1
    return found


def package_trees():
    root = Path(image_correction.__file__).parent
    return {
        path.relative_to(root).as_posix(): ast.parse(path.read_text(encoding="utf-8"))
        for path in root.rglob("*.py")
    }


def test_only_the_materializer_can_call_the_store_automatic_image_door():
    assert call_sites(package_trees()) == EXPECTED


@pytest.mark.parametrize("door", sorted(DOORS))
def test_an_added_reader_or_alias_changes_the_exact_allowlist(door):
    trees = package_trees()
    trees["future_reader.py"] = ast.parse(f"def helper(store):\n    return store.{door}\n")
    assert call_sites(trees) != EXPECTED


def test_removing_the_only_image_door_is_detected():
    trees = package_trees()
    trees["auto_reference_access.py"] = ast.parse("")
    assert call_sites(trees) != EXPECTED


def test_every_byte_return_and_transport_path_goes_through_the_release_gate():
    trees = package_trees()
    assert gate_sites(trees) == GATE_EXPECTED
    assert thread_seams(trees) == EXPECTED_SEAMS


@pytest.mark.parametrize("name", sorted(GATE_NAMES | THREAD_SEAMS))
def test_an_added_gate_caller_or_thread_seam_changes_the_inventory(name):
    trees = package_trees()
    trees["qwen_client.py"] = ast.parse(
        f"def helper(value):\n    return {name}(value)\n"
        if name not in THREAD_SEAMS
        else f"import asyncio\nasync def helper(value):\n    return asyncio.{name}(value)\n"
    )
    assert gate_sites(trees) != GATE_EXPECTED or thread_seams(trees) != EXPECTED_SEAMS


def test_release_recipe_exposes_no_byte_returning_method():
    """ATK-BYP-02: the wire recipe has no resolver; only the gate's private encoder reads."""
    tree = package_trees()["auto_reference_access.py"]
    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
    methods = {
        node.name
        for node in classes["ReferenceWireValue"].body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert methods == {"__init__", "image", "encoding", "__setattr__", "__repr__", "__reduce_ex__"}
    carrier = {
        node.name
        for node in classes["AutomaticReferenceImage"].body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert carrier == set()


def test_critical_section_computes_no_encoding_after_the_checks():
    """ATK-TOC-01: encodings happen in the release constructor, never under the gate lock."""
    tree = package_trees()["auto_reference_access.py"]
    release = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "_Release"
    )
    section = next(
        node
        for node in release.body
        if isinstance(node, ast.FunctionDef) and node.name == "critical_section"
    )
    called = {_called_name(node) for node in ast.walk(section)} - {None}
    assert called == {"_check_release"}
    constructor = next(
        node
        for node in release.body
        if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    )
    assert "_resolve" in {_called_name(node) for node in ast.walk(constructor)}
