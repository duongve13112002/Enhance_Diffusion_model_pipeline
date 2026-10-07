"""Secondary exact call-site allowlist; the primary gate is the live store lease."""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

import pytest

import image_correction

EXPECTED = Counter(
    {
        ("auto_reference_access.py", "materialize", "read_auto_reference_image"): 1,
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


def call_sites(trees):
    found = Counter()

    def walk(node, filename, owner="<module>"):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            owner = node.name
        if isinstance(node, ast.Attribute) and node.attr in DOORS:
            found[(filename, owner, node.attr)] += 1
        for child in ast.iter_child_nodes(node):
            walk(child, filename, owner)

    for name, tree in trees.items():
        walk(tree, name)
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
