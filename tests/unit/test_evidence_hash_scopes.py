"""Evidence manifests equal the full project-import closure of each entry root.

WP12-B2f Attempt 4 retires definitions-only exemptions. Traverse imports at every
level, including conditional imports and literal dynamic imports, plus project
subprocess entry points. Narrow scopes by restructuring imports, never by exempting
modules based on an AST assessment of their import-time behavior.
"""

from __future__ import annotations

import ast
import functools
import itertools
import json
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

import image_correction
from image_correction import (
    editor_concurrency_smoke,
    flux2_private_http,
    flux2_service_concurrency_smoke,
    gemini_reference_smoke,
    gemini_smoke,
    images_edit_capacity_one_qualification,
    images_edit_qualification,
    images_edit_served_evidence,
    json_depth,
    qwen21_qualification,
)
from tests.support.source_root import source_environment

SOURCE = Path(image_correction.__file__).parent
MODULES = frozenset(path.stem for path in SOURCE.glob("*.py"))


def _gemini_module_imports(filename: str, *, module_level: bool) -> set[str]:
    tree = ast.parse((SOURCE / filename).read_text(encoding="utf-8"))
    nodes = tree.body if module_level else list(ast.walk(tree))
    found: set[str] = set()
    for node in nodes:
        # Every spelling: from image_correction.x, from image_correction import x,
        # relative from .x / from . import x, and import image_correction.x.
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level and not module:
                found.update(alias.name for alias in node.names)
            elif node.level:
                found.add(module.split(".")[0])
            elif module == "image_correction":
                found.update(alias.name for alias in node.names)
            elif module.startswith("image_correction."):
                found.add(module.split(".")[1])
        elif isinstance(node, ast.Import):
            found.update(
                alias.name.split(".")[1]
                for alias in node.names
                if alias.name.startswith("image_correction.")
            )
    return {stem + ".py" for stem in found}


GEMINI_SCOPE_FILES = ("gemini_editor.py", "gemini_smoke.py")
GEMINI_DIRECT_SCOPE = sorted(
    set().union(*(_gemini_module_imports(name, module_level=True) for name in GEMINI_SCOPE_FILES))
    | set(GEMINI_SCOPE_FILES)
)
# Reviewed function-level imports outside the base inventory: cli supplies only the smoke
# result type; gemini_reference_smoke runs only on reference routes, whose report hash is
# bound separately into the capability evidence suffix.
GEMINI_REVIEWED_LAZY_IMPORTS = {"cli.py", "gemini_reference_smoke.py"}


def test_gemini_lazy_imports_are_reviewed() -> None:
    lazy = set().union(
        *(_gemini_module_imports(name, module_level=False) for name in GEMINI_SCOPE_FILES)
    ) - set(GEMINI_DIRECT_SCOPE)
    assert lazy == GEMINI_REVIEWED_LAZY_IMPORTS


@pytest.fixture(scope="module")
def _gemini_scope_copy(tmp_path_factory: pytest.TempPathFactory) -> Path:
    copied = tmp_path_factory.mktemp("gemini-scope")
    for source in SOURCE.glob("*.py"):
        shutil.copyfile(source, copied / source.name)
    return copied


@pytest.mark.parametrize("filename", GEMINI_DIRECT_SCOPE)
def test_gemini_smoke_hash_binds_every_call_admission(
    _gemini_scope_copy: Path, monkeypatch: pytest.MonkeyPatch, filename: str
) -> None:
    expected = gemini_smoke._implementation_sha256()
    monkeypatch.setattr(gemini_smoke, "__file__", str(_gemini_scope_copy / "gemini_smoke.py"))
    assert gemini_smoke._implementation_sha256() == expected
    target = _gemini_scope_copy / filename
    real_read_bytes = Path.read_bytes

    def mutated_read_bytes(self: Path) -> bytes:
        data = real_read_bytes(self)
        if self == target:
            return data + b"\n# test-only evidence invalidation\n"
        return data

    monkeypatch.setattr(Path, "read_bytes", mutated_read_bytes)
    assert gemini_smoke._implementation_sha256() != expected


_AST_FIELDS: dict[type[ast.AST], tuple[str, ...]] = {}
_IMPORT_NODE_TYPES = (ast.ImportFrom, ast.Import, ast.Call)
_ENTRY_NODE_TYPES = (ast.List, ast.Tuple, ast.Set, ast.Call)
_FUNCTION_NODE_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef)


@functools.cache
def _parsed_tree(source_dir: Path, filename: str) -> ast.AST:
    return ast.parse((source_dir / filename).read_text(encoding="utf-8"))


def _iter_ast(root: ast.AST) -> Iterator[ast.AST]:
    stack = [root]
    fields_of = _AST_FIELDS
    while stack:
        node = stack.pop()
        yield node
        kind = type(node)
        fields = fields_of.get(kind)
        if fields is None:
            fields = fields_of[kind] = kind._fields
        for field in fields:
            child = getattr(node, field, None)
            if isinstance(child, list):
                stack.extend(item for item in child if isinstance(item, ast.AST))
            elif isinstance(child, ast.AST):
                stack.append(child)


def test_shared_json_guard_is_scoped_with_every_static_caller() -> None:
    assert Path(json_depth.__file__).parent == SOURCE
    callers: set[str] = set()
    declared_lists: list[tuple[str, int, set[str]]] = []
    for path in SOURCE.glob("*.py"):
        filename = path.name
        for node in _iter_ast(_parsed_tree(SOURCE, filename)):
            if isinstance(node, ast.ImportFrom) and node.module == "image_correction.json_depth":
                callers.add(filename)
            elif isinstance(node, ast.Tuple | ast.List | ast.Set):
                declared = {
                    item.value
                    for item in node.elts
                    if isinstance(item, ast.Constant) and isinstance(item.value, str)
                }
                if declared:
                    declared_lists.append((filename, node.lineno, declared))
    for filename, lineno, declared in declared_lists:
        if declared & callers:
            assert "json_depth.py" in declared, (filename, lineno)


# The Images Edit correction path: a change to any of these must stale HTTP evidence.
HTTP_REQUIRED = {
    "images_edit_endpoint.py",
    "openai_images_editor.py",
    "openai_images_correction_route.py",
    "composite_transport.py",
    "deterministic_composite.py",
    "correction_pipeline.py",
    "correction_production.py",
    "correction_composition.py",
    "editor_service.py",
    "image_headers.py",
    "masking.py",
}
# R2 WP12-B2d (Codex review): the Qwen HTTP scope omitted these four imported modules.
QWEN_HTTP_REQUIRED = HTTP_REQUIRED | {
    "external_openai_services.py",
    "flux_prompt_tokens.py",
    "reference_downscale.py",
    "flux_reference_prompt.py",
}
# The editor service listener serves /v1/images/edits beside /v1/edit.
SERVICE_REQUIRED = {"editor_service.py", "images_edit_endpoint.py"}

# Historical record only: these 16 withdrawn exemptions must stay hashed.
WITHDRAWN_B2F_EXCLUSIONS = frozenset(
    {
        "correction_review_operator",
        "embedding_live_smoke",
        "embedding_server",
        "knowledge_runtime",
        "knowledge_server",
        "llama_build",
        "qwen21_acquisition",
        "qwen_embedding_artifacts",
        "sam3_smoke",
        "service_contracts",
        "vlm_gateway",
        "sam3_service",
        "knowledge_api",
        "openai_embeddings",
        "gemini_correction_route",
        "gemini_editor",
    }
)

# R2 WP12-B2e (option A): the modules each top scope gained when the WP12-B2d exclusions
# of correction-path, planning, verification and VLM modules were withdrawn.
NEWLY_SCOPED = frozenset(
    {
        "audit_plan",
        "audit_service",
        "commit_identity",
        "correction_api",
        "correction_gate",
        "correction_jobs",
        "correction_jobs_api",
        "correction_runtime",
        "evaluation_replay",
        "gemini_call_ledger",
        "gemini_flash_lite_planner",
        "gemini_requirement_provider",
        "immutables",
        "observation_audit",
        "observation_verify",
        "orchestration",
        "planner_schema_diagnostics",
        "planner_wire_schema",
        "production_prompt_formats",
        "prompt_segments",
        "prompts",
        "qwen_requirement_provider",
        "qwen_service",
        "reference_bundles",
        "reference_pipeline",
        "reference_retrieval",
        "requirement_ledger",
        "requirement_planner",
        "requirement_reconciliation",
        "requirement_runtime",
        "result_gate",
        "reviewed_authorizations",
        "sam3_client",
        "support_assembly",
        "technical_verifier",
        "verification_contracts",
        "visual_composition",
        "visual_verifier",
        "vlm_evidence",
        "vlm_prompts",
        "vlm_runtime",
    }
)

# R3-COUNT-ROUTES (37f84502) added these modules to the correction path; every top scope
# hashes them (R3-P3-FIXES: count_source_counter.py was missed by the merge).
COUNT_ROUTE_MODULES = frozenset(
    {
        "claude_count_route",
        "count_route_reading",
        "count_source_counter",
        "generation_count_projection",
        "process_origin",
        "sam_count_route",
    }
)
# R3-OCR-READERS (4db16e03, 58380a7b): config.py imports these for the OCR reader and
# resource profile schema, so every top scope hashes them (CI run 38740003507).
OCR_READER_MODULES = frozenset(
    {"ocr_identity", "ocr_settings", "ocr_worker_wire", "resource_settings"}
)
# R3-SAM-COUNT-SWEEP (5ac383c2) is an offline tool outside every qualified path: no top
# scope may reach, and so none may hash, its modules.
SAM_COUNT_SWEEP_MODULES = frozenset(
    {
        "sam_count_dump",
        "sam_count_dump_records",
        "sam_count_sweep",
        "sam_count_sweep_profile",
        "sam_mask_rle",
        "sam_phrase_variants",
    }
)

TOP_SCOPES: dict[str, tuple[str, ...]] = {
    "gemini-reference": gemini_reference_smoke.IMPLEMENTATION_FILES,
    "flux-http": flux2_private_http.IMPLEMENTATION_FILES,
    "qwen-http": qwen21_qualification.HTTP_IMPLEMENTATION_FILES,
    "served": images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES,
    "capacity-one": images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES,
}
# Roots are independent of the manifests under test; seeding from a manifest would
# miss unreachable extra entries. Package initialization is always part of the closure.
TOP_SCOPE_ROOTS = {
    "gemini-reference": "gemini_reference_smoke",
    "flux-http": "flux2_private_http",
    "qwen-http": "qwen21_qualification",
    "served": "images_edit_qualification",
    "capacity-one": "images_edit_capacity_one_qualification",
}
# F4 decoding and in-process placement authority are both execution dependencies.
F4_REQUIRED = frozenset({"reviewed_placement.py", "placement_authority.py"})
# Base and service scopes, and the top scopes whose reports bind (and so re-validate) them.
# The FLUX and SDXL base digests are computed by flux2_smoke._implementation_sha256 and
# editor_smoke._implementation_sha256, including precision ownership dependencies.
BOUND_SCOPES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "qwen-base": (
        qwen21_qualification.BASE_IMPLEMENTATION_FILES,
        ("qwen-http", "served", "capacity-one"),
    ),
    "qwen-service": (qwen21_qualification.SERVICE_IMPLEMENTATION_FILES, ("qwen-http", "served")),
    "flux-base": (
        (
            "flux2_smoke.py",
            "flux2_editor.py",
            "editor_safetensors.py",
            "editor_package_identity.py",
            "resources.py",
            "editor_contracts.py",
        ),
        ("flux-http", "served"),
    ),
    "flux-service": (
        flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES,
        ("flux-http", "served"),
    ),
    "sdxl-base": (
        ("editor_smoke.py", "local_editor.py", "resources.py", "editor_contracts.py"),
        ("served",),
    ),
    "sdxl-service": (editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES, ("served",)),
}
# The package and its entry point: ``-m image_correction`` runs __main__.py.
_PACKAGE = "image_correction"
_PACKAGE_ENTRY = "__main__"


def _import_targets(node: ast.AST) -> set[str]:
    """Project modules one import statement or ``import_module`` literal names."""

    found: set[str] = set()
    if isinstance(node, ast.ImportFrom):
        module = node.module or ""
        if node.level == 1 and not module:
            found.update(alias.name for alias in node.names)
        elif node.level == 1:
            found.add(module.split(".")[0])
        elif module == _PACKAGE:
            found.update(alias.name for alias in node.names)
        elif module.startswith(_PACKAGE + "."):
            found.add(module.split(".")[1])
    elif isinstance(node, ast.Import):
        prefix = _PACKAGE + "."
        found.update(
            alias.name.split(".")[1] for alias in node.names if alias.name.startswith(prefix)
        )
    elif isinstance(node, ast.Call):
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if name == "import_module" and node.args and isinstance(node.args[0], ast.Constant):
            value = node.args[0].value
            if isinstance(value, str) and value.startswith(_PACKAGE + "."):
                found.add(value.split(".")[1])
            elif isinstance(value, str) and value.startswith("."):
                found.add(value.lstrip(".").split(".")[0])
    return found & MODULES


def _entry_targets(node: ast.AST) -> set[str]:
    """Project modules a ``"-m", "image_correction[.<module>]"`` argument pair starts (P3-5).

    The pair is read from any list, tuple or call-argument sequence of literals; the bare
    package runs ``__main__``.
    """

    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        items = node.elts
    elif isinstance(node, ast.Call):
        items = node.args
    else:
        return set()
    values = [item.value if isinstance(item, ast.Constant) else None for item in items]
    found: set[str] = set()
    for flag, module in itertools.pairwise(values):
        if flag != "-m" or not isinstance(module, str):
            continue
        if module == _PACKAGE:
            found.add(_PACKAGE_ENTRY)
        elif module.startswith(_PACKAGE + "."):
            found.add(module.split(".")[1])
    return found & MODULES


@functools.cache
def _cached_import_edges(
    source_dir: Path, modules: frozenset[str], stem: str
) -> dict[str, frozenset[str]]:
    edges: dict[str, set[str]] = {}
    fields_of = _AST_FIELDS
    stack: list[tuple[ast.AST, bool]] = [(_parsed_tree(source_dir, f"{stem}.py"), False)]
    while stack:
        node, in_function = stack.pop()
        kind = type(node)
        if kind in _IMPORT_NODE_TYPES:
            for target in _import_targets(node) - {stem}:
                edges.setdefault(target, set()).add("function" if in_function else "module")
        if kind in _ENTRY_NODE_TYPES:
            for target in _entry_targets(node) - {stem}:
                edges.setdefault(target, set()).add("entry")
        inner = in_function or kind in _FUNCTION_NODE_TYPES
        fields = fields_of.get(kind)
        if fields is None:
            fields = fields_of[kind] = kind._fields
        for field in fields:
            child = getattr(node, field, None)
            if isinstance(child, list):
                for item in child:
                    if isinstance(item, ast.AST):
                        stack.append((item, inner))
            elif isinstance(child, ast.AST):
                stack.append((child, inner))
    return {target: frozenset(levels) for target, levels in edges.items()}


def _import_edges(stem: str) -> dict[str, set[str]]:
    """Every project module ``stem`` reaches, with the levels at which it does.

    Include conditional imports without evaluating guards or trusting sentinel names.
    """

    return {
        target: set(levels)
        for target, levels in _cached_import_edges(SOURCE, MODULES, stem).items()
    }


def _project_imports(stem: str) -> set[str]:
    """Every project module ``stem`` imports or starts, at any level."""

    return set(_import_edges(stem))


def _stems(files: tuple[str, ...]) -> set[str]:
    return {name.removesuffix(".py") for name in files}


def _closure(seed: set[str]) -> set[str]:
    seen = set(seed)
    stack = list(seed)
    while stack:
        for target in _project_imports(stack.pop()):
            if target not in seen:
                seen.add(target)
                stack.append(target)
    return seen


def test_qualified_scopes_do_not_import_any_dino_module() -> None:
    """DINO never widens any qualified scope, even through nested imports."""
    scopes = {**TOP_SCOPES, **{name: values[0] for name, values in BOUND_SCOPES.items()}}
    for name, files in scopes.items():
        reached = _closure(_stems(files))
        assert not {stem for stem in reached if stem.startswith("dino_")}, name


@pytest.mark.parametrize(
    ("scope", "required"),
    [
        (flux2_private_http.IMPLEMENTATION_FILES, HTTP_REQUIRED),
        (qwen21_qualification.HTTP_IMPLEMENTATION_FILES, QWEN_HTTP_REQUIRED),
        (qwen21_qualification.SERVICE_IMPLEMENTATION_FILES, SERVICE_REQUIRED),
        (flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES, SERVICE_REQUIRED),
        (editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES, SERVICE_REQUIRED),
    ],
    ids=["flux-http", "qwen-http", "qwen-service", "flux-service", "local-service"],
)
def test_evidence_hash_scope_names_every_required_module(
    scope: tuple[str, ...], required: set[str]
) -> None:
    assert required <= set(scope), sorted(required - set(scope))
    assert len(scope) == len(set(scope))
    for name in scope:
        assert (SOURCE / name).is_file(), name


def test_top_scopes_hash_every_module_the_wp12_b2d_exclusions_withheld() -> None:
    """R2 WP12-B2e option A: the correction-path modules are hashed by all four scopes."""

    for name, files in TOP_SCOPES.items():
        if name == "gemini-reference":
            continue
        assert not NEWLY_SCOPED - _stems(files), (name, sorted(NEWLY_SCOPED - _stems(files)))


@pytest.mark.parametrize("name", sorted(TOP_SCOPES))
def test_top_scopes_hash_the_count_route_modules_and_not_the_offline_sweep(name: str) -> None:
    stems = _stems(TOP_SCOPES[name])
    assert not COUNT_ROUTE_MODULES - stems, (name, sorted(COUNT_ROUTE_MODULES - stems))
    assert not SAM_COUNT_SWEEP_MODULES & stems, (name, sorted(SAM_COUNT_SWEEP_MODULES & stems))
    # Neither set is reached from the other side by accident: the closure of the root
    # (above) decides, and no root imports the offline sweep.
    assert not SAM_COUNT_SWEEP_MODULES & _closure({TOP_SCOPE_ROOTS[name], "__init__"}), name


@pytest.mark.parametrize("name", sorted(TOP_SCOPES))
def test_top_scopes_hash_the_ocr_reader_and_resource_settings_modules(name: str) -> None:
    stems = _stems(TOP_SCOPES[name])
    assert not OCR_READER_MODULES - stems, (name, sorted(OCR_READER_MODULES - stems))
    assert _closure({TOP_SCOPE_ROOTS[name], "__init__"}) >= OCR_READER_MODULES, name


@pytest.mark.parametrize("stem", sorted(WITHDRAWN_B2F_EXCLUSIONS))
def test_withdrawn_exclusion_stays_hashed(stem: str) -> None:
    for name, files in TOP_SCOPES.items():
        if name == "gemini-reference":
            continue
        assert f"{stem}.py" in files, (name, stem)


@pytest.mark.parametrize("name", sorted(TOP_SCOPES))
def test_top_scope_equals_full_project_import_closure(name: str) -> None:
    """No exclusion or unreachable addition is permitted in an evidence manifest."""

    assert TOP_SCOPES.keys() == TOP_SCOPE_ROOTS.keys()
    files = TOP_SCOPES[name]
    assert len(files) == len(set(files)), name
    assert all((SOURCE / item).is_file() for item in files), name
    expected = {f"{stem}.py" for stem in _closure({TOP_SCOPE_ROOTS[name], "__init__"})}
    declared = set(files)
    assert declared == expected, (
        name,
        {"missing": sorted(expected - declared), "extra": sorted(declared - expected)},
    )


@pytest.mark.parametrize("name", sorted(TOP_SCOPES))
@pytest.mark.parametrize("missing", sorted(F4_REQUIRED))
def test_f4_scope_rejects_missing_proposal_or_authority(
    name: str, missing: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T13: neither data decoding nor registry authority may escape evidence hashing."""

    files = TOP_SCOPES[name]
    assert set(files) >= F4_REQUIRED
    monkeypatch.setitem(TOP_SCOPES, name, tuple(item for item in files if item != missing))
    with pytest.raises(AssertionError, match="missing") as failure:
        test_top_scope_equals_full_project_import_closure(name)
    assert missing in str(failure.value)


@pytest.mark.parametrize("name", sorted(TOP_SCOPES))
@pytest.mark.parametrize("mutation", ["drop", "add"])
def test_closure_equality_rejects_mutated_manifest(
    name: str, mutation: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Invoke the actual regression on a copied manifest, never mutate source files."""

    test_top_scope_equals_full_project_import_closure(name)
    copied = list(TOP_SCOPES[name])
    if mutation == "drop":
        changed = "gemini_editor.py"
        copied.remove(changed)
        diagnostic = "missing"
    else:
        # Use an existing module outside this closure so existence checks still pass.
        changed = f"{sorted(MODULES - _stems(tuple(copied)))[0]}.py"
        copied.append(changed)
        diagnostic = "extra"
    monkeypatch.setitem(TOP_SCOPES, name, tuple(copied))
    with pytest.raises(AssertionError) as failure:
        test_top_scope_equals_full_project_import_closure(name)
    assert f"{diagnostic!r}: {[changed]!r}" in str(failure.value)


@pytest.mark.parametrize("missing", ["commit_identity.py", "resources.py", "paths.py"])
def test_d2_inventory_rejects_each_missing_ledger_dependency(
    missing: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = list(TOP_SCOPES["gemini-reference"])
    files.remove(missing)
    monkeypatch.setitem(TOP_SCOPES, "gemini-reference", tuple(files))
    with pytest.raises(AssertionError, match="missing"):
        test_top_scope_equals_full_project_import_closure("gemini-reference")


def test_subprocess_entry_points_are_followed() -> None:
    """P3-5: ``-m`` children are scope edges, derived rather than asserted by hand."""

    snippet = ast.parse(
        'command = [python, "-m", "image_correction", "editor-serve"]\n'
        'child = ("-m", "image_correction.editor_worker", "--parent-pid")\n'
        'run(python, "-m", "image_correction.not_a_module")\n'
        'other = ["-m", "json.tool"]\n'
    )
    found: set[str] = set()
    for node in ast.walk(snippet):
        found |= _entry_targets(node)
    assert found == {"__main__", "editor_worker"}
    # The served qualifier starts its listener through the diagnostics wrapper (B3 key fix).
    assert _import_edges("images_edit_qualification")["owned_service_diagnostics"] >= {"entry"}
    assert "__main__" not in _import_edges("images_edit_qualification")
    assert "entry" in _import_edges("qwen21_qualification")["flux2_private_http"]
    assert "entry" in _import_edges("editor_process")["editor_worker"]


def test_served_scopes_bind_the_package_entry_point_their_listener_runs() -> None:
    # The served drivers start ``python -m image_correction.owned_service_diagnostics ...
    # editor-serve``, which runs the wrapper and then ``cli.main`` (derived by
    # test_subprocess_entry_points_are_followed); the package __main__.py is not run.
    for name in ("served", "capacity-one"):
        assert "owned_service_diagnostics.py" in TOP_SCOPES[name]
        assert "cli.py" in TOP_SCOPES[name]
        assert "__main__.py" not in TOP_SCOPES[name]
    served = images_edit_qualification.IMPLEMENTATION_FILES
    capacity_one = images_edit_capacity_one_qualification.IMPLEMENTATION_FILES
    assert TOP_SCOPES["served"] == served
    assert TOP_SCOPES["capacity-one"] == capacity_one
    assert set(TOP_SCOPES["capacity-one"]) == {
        "images_edit_capacity_one_qualification.py",
        *TOP_SCOPES["served"],
    }


@pytest.mark.parametrize("name", sorted(BOUND_SCOPES))
def test_base_and_service_scope_imports_are_hashed_by_every_binding_scope(name: str) -> None:
    files, binders = BOUND_SCOPES[name]
    members = _stems(files)
    direct: set[str] = set()
    for stem in members:
        direct |= _project_imports(stem)
    uncovered = {
        item
        for item in direct - members
        if not all(item in _stems(TOP_SCOPES[binder]) for binder in binders)
    }
    assert not uncovered, sorted(uncovered)
    for binder in binders:
        assert members <= _stems(TOP_SCOPES[binder]), (name, binder)


def _copy_scope(project_tmp: Path, files: tuple[str, ...]) -> Path:
    copy = project_tmp / "image_correction"
    copy.mkdir()
    for name in files:
        shutil.copyfile(SOURCE / name, copy / name)
    return copy


def _memory_backed_reads(
    monkeypatch: pytest.MonkeyPatch, copy: Path, files: tuple[str, ...]
) -> dict[Path, bytes]:
    contents = {copy / name: (copy / name).read_bytes() for name in files}
    real_read_bytes = Path.read_bytes

    def read_bytes(self: Path) -> bytes:
        data = contents.get(self)
        return real_read_bytes(self) if data is None else data

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    return contents


def test_qwen_http_digest_changes_with_every_scoped_file(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A byte change in any Qwen HTTP scope file, including the WP12-B2e additions, stales it."""

    files = qwen21_qualification.HTTP_IMPLEMENTATION_FILES
    assert {f"{name}.py" for name in NEWLY_SCOPED} <= set(files)
    copy = _copy_scope(project_tmp, files)
    try:
        monkeypatch.setattr(qwen21_qualification, "__file__", str(copy / "qwen21_qualification.py"))
        before = qwen21_qualification._files_sha256(files)
        with monkeypatch.context() as source:
            source.setattr(
                qwen21_qualification, "__file__", str(SOURCE / "qwen21_qualification.py")
            )
            assert qwen21_qualification._files_sha256(files) == before
        with monkeypatch.context() as memory_reads:
            contents = _memory_backed_reads(memory_reads, copy, files)
            for name in files:
                target = copy / name
                original = contents[target]
                contents[target] = original + b"\n"
                try:
                    assert qwen21_qualification._files_sha256(files) != before, name
                finally:
                    contents[target] = original
        assert qwen21_qualification._files_sha256(files) == before
    finally:
        monkeypatch.undo()
        shutil.rmtree(copy, ignore_errors=True)


def test_flux_http_digest_changes_with_every_newly_scoped_file(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """WP12-B2e: an edit to a newly hashed correction-path module stales the FLUX HTTP report.

    ``validate_flux_http_report`` compares the report's recorded digest with this one, so a
    changed digest refuses the report.
    """

    files = flux2_private_http.IMPLEMENTATION_FILES
    newly = sorted(f"{name}.py" for name in NEWLY_SCOPED)
    assert set(newly) <= set(files)
    copy = _copy_scope(project_tmp, files)
    try:
        monkeypatch.setattr(flux2_private_http, "__file__", str(copy / "flux2_private_http.py"))
        before = flux2_private_http.implementation_sha256()
        with monkeypatch.context() as source:
            source.setattr(flux2_private_http, "__file__", str(SOURCE / "flux2_private_http.py"))
            assert flux2_private_http.implementation_sha256() == before
        with monkeypatch.context() as memory_reads:
            contents = _memory_backed_reads(memory_reads, copy, files)
            for name in newly:
                target = copy / name
                original = contents[target]
                contents[target] = original + b"\n"
                try:
                    assert flux2_private_http.implementation_sha256() != before, name
                finally:
                    contents[target] = original
        assert flux2_private_http.implementation_sha256() == before
    finally:
        monkeypatch.undo()
        shutil.rmtree(copy, ignore_errors=True)


# Runs in a fresh interpreter: for each entry module (comma-separated first argument) and
# each blocked module (the other arguments), drop every loaded project module, refuse to
# import the blocked one and import the entry. The first blocked name is a control that
# no module matches. Compiled project code objects stay cached in memory across iterations,
# and modules never requested during the clean control import are known unreached.
_IMPORT_BLOCK_PROBE = """
import importlib
import importlib.abc
import importlib.machinery
import json
import os
import pathlib
import sys
import image_correction

assert pathlib.Path(image_correction.__file__).resolve().parent == (
    pathlib.Path(os.environ["PYTHONPATH"]) / "image_correction"
)

_code_cache = {}

class _CachingLoader(importlib.machinery.SourceFileLoader):
    def get_code(self, fullname):
        code = _code_cache.get(fullname)
        if code is None:
            code = super().get_code(fullname)
            _code_cache[fullname] = code
        return code

class _CachingFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname != "image_correction" and not fullname.startswith("image_correction."):
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
        if spec is not None and isinstance(spec.loader, importlib.machinery.SourceFileLoader):
            spec.loader = _CachingLoader(spec.loader.name, spec.loader.path)
        return spec

sys.meta_path.insert(0, _CachingFinder())
control = sys.argv[2]
results = {}
for entry in sys.argv[1].split(","):
    results[entry] = {}
    reached = None
    for blocked in sys.argv[2:]:
        if reached is not None and f"image_correction.{blocked}" not in reached:
            results[entry][blocked] = results[entry][control]
            continue
        for loaded in [name for name in sys.modules if name.split(".")[0] == "image_correction"]:
            del sys.modules[loaded]
        requested = set()

        class Block(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None, _blocked=blocked, _req=requested):
                if name.startswith("image_correction."):
                    _req.add(name)
                if name == "image_correction." + _blocked:
                    raise ImportError("blocked by the WP12-B2d severity probe: " + name)
                return None

        finder = Block()
        sys.meta_path.insert(0, finder)
        try:
            importlib.import_module("image_correction." + entry)
            results[entry][blocked] = "imported"
        except ImportError:
            results[entry][blocked] = "import_error"
        finally:
            sys.meta_path.remove(finder)
        if blocked == control:
            reached = requested
print(json.dumps(results))
"""


def test_severity_of_the_four_previously_unhashed_qwen_http_modules_part_one() -> None:
    """WP12-B2d severity, part 1: which Qwen HTTP entry cannot even import without each.

    * ``flux2_private_http`` is the serve child the Qwen HTTP driver runs with ``-m`` and
      ``qwen21_qualification`` is that driver: both import ``reference_downscale`` and
      ``flux_reference_prompt``, but not the other two.
    * ``correction_production`` composes the production Qwen route from the HTTP report,
      and ``cli`` starts it: both import all four, except that since R3-A1
      ``correction_production`` compiles every projection through
      ``reference_prompt_compiler`` and no longer imports the thin
      ``flux_reference_prompt`` wrapper (``cli`` still does, through qualification).

    Part 2, in ``test_qwen21_qualification.py``, traces the Qwen flows and shows that no
    function of these modules runs there, so an edit to one could break an import (a loud
    failure) but not change what the exercised Qwen path computes.
    """

    control = "not_a_project_module"
    omitted = sorted(name.removesuffix(".py") for name in QWEN_HTTP_REQUIRED - HTTP_REQUIRED)
    entries = ("flux2_private_http", "qwen21_qualification", "correction_production", "cli")
    completed = subprocess.run(
        [sys.executable, "-c", _IMPORT_BLOCK_PROBE, ",".join(entries), control, *omitted],
        env=source_environment(),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    results = json.loads(completed.stdout.strip().splitlines()[-1])
    qualification = {
        control: "imported",
        "external_openai_services": "imported",
        "flux_prompt_tokens": "imported",
        "flux_reference_prompt": "import_error",
        "reference_downscale": "import_error",
    }
    # Since n7gen1 the production composition reaches the FLUX counter only through the
    # prompt-budget registry, which imports it lazily, so its absence no longer breaks the
    # import (the hash scope still lists it: the registry loads it at run time).
    production = {
        control: "imported",
        **dict.fromkeys(omitted, "import_error"),
        "flux_prompt_tokens": "imported",
    }
    assert results == {
        "flux2_private_http": qualification,
        "qwen21_qualification": qualification,
        "correction_production": {**production, "flux_reference_prompt": "imported"},
        "cli": production,
    }


@pytest.mark.parametrize(
    "module", [flux2_service_concurrency_smoke, editor_concurrency_smoke], ids=["flux", "local"]
)
def test_service_hash_reads_exactly_the_declared_scope(
    module: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = module._service_implementation_sha256()  # type: ignore[attr-defined]
    files = module.SERVICE_IMPLEMENTATION_FILES  # type: ignore[attr-defined]
    monkeypatch.setattr(module, "SERVICE_IMPLEMENTATION_FILES", tuple(files[:-1]))
    assert module._service_implementation_sha256() != before  # type: ignore[attr-defined]
