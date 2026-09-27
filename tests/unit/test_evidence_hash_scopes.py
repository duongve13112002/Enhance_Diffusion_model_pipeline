"""Evidence hash scopes cover every module on the qualified path (P3-d, WP12-B2d, WP12-B2e).

R2 WP12-B2d: the four top scopes (FLUX HTTP, Qwen HTTP, served micro-batch and served
capacity one) must be closed over project imports, derived here from the AST.

R2 WP12-B2e (Opus QA P2-1; PM decision: Codex high, option A): a top scope hashes every
module whose code can run in a process of the qualified path. That is the qualification
driver, the listener it starts, and the correction service that composes and runs the
qualified route, from intake and planning through the sent request to the candidate's
verification and gate. The traversal follows module-level and function-level imports
(``if TYPE_CHECKING`` imports never run) and ``-m image_correction[.<module>]`` subprocess
entry points (P3-5). It stops only at ``SCOPE_EXCLUSIONS``: modules that a hashed module
imports but whose code runs only for another CLI command, another service or another route
type. Each entry names its category, the exact hashed modules that import it and how, and
why it cannot change a qualified outcome. A test pins those importers, so a new import edge
fails here before any live run. An unhashed module that runs at import time in a hashed
process may only define names at its top level.

How the reasons were verified (``tasks/R2_WP12_B2E_TASK.md``): the AST import graph, a
``sys.monitoring`` trace of the qualification, route, coordinator and production-composition
CPU tests (no function of an excluded module ran), and a reading of every call site named
in the table.
"""

from __future__ import annotations

import ast
import itertools
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Literal, NamedTuple

import pytest

import image_correction
from image_correction import (
    editor_concurrency_smoke,
    flux2_private_http,
    flux2_service_concurrency_smoke,
    images_edit_capacity_one_qualification,
    images_edit_qualification,
    images_edit_served_evidence,
    qwen21_qualification,
)

SOURCE = Path(image_correction.__file__).parent
MODULES = frozenset(path.stem for path in SOURCE.glob("*.py"))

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

ExclusionCategory = Literal["cli_only", "other_service", "other_route"]


class Exclusion(NamedTuple):
    """One reviewed scope exclusion.

    ``importers`` are the hashed modules that import it, each as ``<module>:<level>``
    with level ``module`` (import at module level), ``function`` (import inside a
    function) or ``entry`` (``-m`` subprocess entry point).
    """

    category: ExclusionCategory
    importers: frozenset[str]
    reason: str


def _exclusion(category: ExclusionCategory, importers: set[str], reason: str) -> Exclusion:
    return Exclusion(category, frozenset(importers), reason)


# R2 WP12-B2e: the only modules the top scopes may leave unhashed although a hashed module
# imports them. Test-only classification: these are review records, not runtime values.
SCOPE_EXCLUSIONS: dict[str, Exclusion] = {
    "correction_review_operator": _exclusion(
        "cli_only",
        {"cli:module"},
        "Only _correction_review_register (correction-review-register) calls it, in its own "
        "CLI process. Route execution re-validates the plan it registers through the hashed "
        "reviewed_authorizations.",
    ),
    "embedding_live_smoke": _exclusion(
        "cli_only",
        {"cli:module"},
        "Only _embedding_live_smoke (embedding-live-smoke) calls it; it qualifies the "
        "embedding service, not an editor route.",
    ),
    "embedding_server": _exclusion(
        "cli_only",
        {"cli:module"},
        "Only _embedding_serve (embedding-serve) calls it; the embedding service runs in its "
        "own process.",
    ),
    "knowledge_runtime": _exclusion(
        "cli_only",
        {"cli:module"},
        "Only the embedding and knowledge commands (_embedding_bootstrap, "
        "_embedding_live_smoke, _embedding_serve, _knowledge_serve) use it.",
    ),
    "knowledge_server": _exclusion(
        "cli_only",
        {"cli:module"},
        "Only _knowledge_serve (knowledge-serve) calls it; the curator service runs in its "
        "own process.",
    ),
    "llama_build": _exclusion(
        "cli_only",
        {"cli:module"},
        "Only _qwen_bootstrap (qwen-bootstrap) calls it, to build llama.cpp before any "
        "service starts; the built binary is verified by the hashed artifact code.",
    ),
    "qwen21_acquisition": _exclusion(
        "cli_only",
        {"cli:module"},
        "Only _qwen21_bootstrap (qwen21-bootstrap) calls it, and only it starts its own -m "
        "child. The hashed Qwen-Image editor verifies the acquired artifacts before use.",
    ),
    "qwen_embedding_artifacts": _exclusion(
        "cli_only",
        {"cli:module"},
        "Only _embedding_bootstrap (embedding-bootstrap) calls it.",
    ),
    "sam3_smoke": _exclusion(
        "cli_only",
        {"cli:module"},
        "Only _sam3_live_smoke (sam3-live-smoke) calls it; it qualifies the SAM service.",
    ),
    "service_contracts": _exclusion(
        "cli_only",
        {"cli:module"},
        "Only the service-info command of cli.main calls it, to describe an unconfigured service.",
    ),
    "vlm_gateway": _exclusion(
        "cli_only",
        {"cli:function"},
        "Imported only inside _vlm_serve (vlm-serve); the VLM gateway runs in its own "
        "process, and correction reaches a VLM through the hashed qwen_client.",
    ),
    "sam3_service": _exclusion(
        "other_service",
        {"managed_service_server:module"},
        "Only serve_sam3_service (segmentation-serve) builds or calls it; editor-serve names "
        "its class only in postponed annotations. Correction reaches SAM through the hashed "
        "sam3_client over the SAM network protocol.",
    ),
    "knowledge_api": _exclusion(
        "other_service",
        {"service_boundary:function"},
        "Imported only inside GatewayKeyActorAuthorizer.__init__, the knowledge authorizer "
        "that only knowledge_server constructs; correction uses "
        "gateway_key_request_authorizer.",
    ),
    "openai_embeddings": _exclusion(
        "other_service",
        {"external_openai_services:module"},
        "Used only by the embedding factories (embedding_config_from_settings, "
        "embedding_client_from_settings, async_embedding_client_from_settings) of the "
        "knowledge embedding binding; no project module calls them, and the Images Edit "
        "factories never do.",
    ),
    "gemini_correction_route": _exclusion(
        "other_route",
        {"correction_production:module"},
        "correction_production_from_settings builds GeminiCorrectionRouteExecutor only for "
        "a route whose protocol is not openai_images_edit; it never builds, sends or judges "
        "another route's request or candidate.",
    ),
    "gemini_editor": _exclusion(
        "other_route",
        {"correction_production:module"},
        "_load_route_capabilities calls gemini_editor_capabilities_from_settings only in "
        "its gemini_interactions branch.",
    ),
}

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

TOP_SCOPES: dict[str, tuple[str, ...]] = {
    "flux-http": flux2_private_http.IMPLEMENTATION_FILES,
    "qwen-http": qwen21_qualification.HTTP_IMPLEMENTATION_FILES,
    "served": images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES,
    "capacity-one": images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES,
}
# Base and service scopes, and the top scopes whose reports bind (and so re-validate) them.
# The FLUX and SDXL base digests are computed by flux2_smoke._implementation_sha256 and
# editor_smoke._implementation_sha256 over these two files each.
BOUND_SCOPES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "qwen-base": (
        qwen21_qualification.BASE_IMPLEMENTATION_FILES,
        ("qwen-http", "served", "capacity-one"),
    ),
    "qwen-service": (qwen21_qualification.SERVICE_IMPLEMENTATION_FILES, ("qwen-http", "served")),
    "flux-base": (("flux2_smoke.py", "flux2_editor.py"), ("flux-http", "served")),
    "flux-service": (
        flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES,
        ("flux-http", "served"),
    ),
    "sdxl-base": (("editor_smoke.py", "local_editor.py"), ("served",)),
    "sdxl-service": (editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES, ("served",)),
}
# The package and its entry point: ``-m image_correction`` runs __main__.py.
_PACKAGE = "image_correction"
_PACKAGE_ENTRY = "__main__"


def _is_type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _is_main_guard(test: ast.expr) -> bool:
    return (
        isinstance(test, ast.Compare)
        and isinstance(test.left, ast.Name)
        and test.left.id == "__name__"
        and len(test.comparators) == 1
        and isinstance(test.comparators[0], ast.Constant)
        and test.comparators[0].value == "__main__"
    )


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


def _import_edges(stem: str) -> dict[str, set[str]]:
    """Every project module ``stem`` reaches, with the levels at which it does.

    Imports under ``if TYPE_CHECKING`` never execute and are not followed.
    """

    edges: dict[str, set[str]] = {}

    def add(targets: set[str], level: str) -> None:
        for target in targets - {stem}:
            edges.setdefault(target, set()).add(level)

    def visit(node: ast.AST, in_function: bool) -> None:
        if isinstance(node, ast.If) and _is_type_checking(node.test):
            for child in node.orelse:
                visit(child, in_function)
            return
        add(_import_targets(node), "function" if in_function else "module")
        add(_entry_targets(node), "entry")
        inner = in_function or isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        for child in ast.iter_child_nodes(node):
            visit(child, inner)

    visit(ast.parse((SOURCE / f"{stem}.py").read_text(encoding="utf-8")), False)
    return edges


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
            if target not in SCOPE_EXCLUSIONS and target not in seen:
                seen.add(target)
                stack.append(target)
    return seen


def _hashed_union() -> set[str]:
    return set().union(*(_stems(files) for files in TOP_SCOPES.values()))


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


def test_scope_exclusions_name_existing_modules_outside_every_top_scope() -> None:
    assert set(SCOPE_EXCLUSIONS) <= MODULES, sorted(set(SCOPE_EXCLUSIONS) - MODULES)
    for name, files in TOP_SCOPES.items():
        assert not _stems(files) & set(SCOPE_EXCLUSIONS), name
    for module, exclusion in SCOPE_EXCLUSIONS.items():
        assert exclusion.category in {"cli_only", "other_service", "other_route"}, module
        assert exclusion.importers and exclusion.reason.strip(), module


def test_every_exclusion_is_imported_exactly_where_its_reason_says() -> None:
    """A new import edge to an excluded module, or a stale entry, fails here (WP12-B2e).

    The recorded importers are the only hashed modules that reach each exclusion, and the
    only levels at which they do; an exclusion that no hashed module reaches is removed.
    """

    hashed = _hashed_union()
    observed: dict[str, set[str]] = {}
    for stem in hashed:
        for target, levels in _import_edges(stem).items():
            if target in SCOPE_EXCLUSIONS:
                observed.setdefault(target, set()).update(f"{stem}:{level}" for level in levels)
    assert {name: set(item.importers) for name, item in SCOPE_EXCLUSIONS.items()} == observed


def test_top_scopes_hash_every_module_the_wp12_b2d_exclusions_withheld() -> None:
    """R2 WP12-B2e option A: the correction-path modules are hashed by all four scopes."""

    assert not NEWLY_SCOPED & set(SCOPE_EXCLUSIONS)
    for name, files in TOP_SCOPES.items():
        assert not NEWLY_SCOPED - _stems(files), (name, sorted(NEWLY_SCOPED - _stems(files)))


def _import_time_unhashed_modules() -> set[str]:
    """Unhashed modules whose top level runs when a hashed module is imported."""

    hashed = _hashed_union()
    frontier = [
        target
        for stem in hashed
        for target, levels in _import_edges(stem).items()
        if target not in hashed and "module" in levels
    ]
    seen = set(frontier)
    while frontier:
        for target, levels in _import_edges(frontier.pop()).items():
            if target not in hashed and "module" in levels and target not in seen:
                seen.add(target)
                frontier.append(target)
    return seen


def _defines_names_only(stem: str) -> list[str]:
    """Return every top-level statement of module ``stem`` that does more than define names."""

    return _offending_top_level(
        ast.parse((SOURCE / f"{stem}.py").read_text(encoding="utf-8")), stem
    )


def _offending_top_level(tree: ast.Module, stem: str) -> list[str]:
    definitions = (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    offending: list[str] = []
    for index, node in enumerate(tree.body):
        if isinstance(node, (*definitions, ast.TypeAlias)):
            continue
        if index == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        if isinstance(node, ast.If) and (_is_type_checking(node.test) or _is_main_guard(node.test)):
            continue
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if all(isinstance(target, ast.Name) for target in targets):
                continue
        offending.append(f"{stem}:{node.lineno}")
    return offending


def test_unhashed_modules_that_run_at_import_only_define_names() -> None:
    """An excluded module imported at module level cannot change a hashed process on import.

    Its top level, and that of every unhashed module it imports at module level, holds
    only a docstring, imports, definitions, assignments to plain names and ``TYPE_CHECKING``
    or ``__main__`` guards. Assigned values are reviewed definitions (compiled patterns,
    frozen constants and pydantic field specifications).
    """

    modules = _import_time_unhashed_modules()
    module_level = {
        name
        for name, item in SCOPE_EXCLUSIONS.items()
        if any(importer.endswith(":module") for importer in item.importers)
    }
    assert module_level <= modules, sorted(module_level - modules)
    offending = [line for stem in sorted(modules) for line in _defines_names_only(stem)]
    assert not offending, offending


def test_the_definitions_only_check_refuses_a_side_effect() -> None:
    probe = ast.parse(
        '"""Probe."""\n'
        "import os\n"
        'PATTERN = compile("x")\n'
        'os.environ["X"] = "1"\n'
        'print("loaded")\n'
        "for item in ():\n"
        "    pass\n"
        'if __name__ == "__main__":\n'
        "    main()\n"
    )
    assert _offending_top_level(probe, "probe") == ["probe:4", "probe:5", "probe:6"]


@pytest.mark.parametrize("name", sorted(TOP_SCOPES))
def test_top_scope_is_closed_over_project_imports(name: str) -> None:
    files = TOP_SCOPES[name]
    assert len(files) == len(set(files)), name
    assert all((SOURCE / item).is_file() for item in files), name
    declared = _stems(files)
    # Every import of a package module executes the package's __init__.py first.
    assert "__init__" in declared
    missing = _closure(declared) - declared
    assert not missing, sorted(missing)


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
    assert _import_edges("images_edit_qualification")["__main__"] >= {"entry"}
    assert "entry" in _import_edges("qwen21_qualification")["flux2_private_http"]
    assert "entry" in _import_edges("editor_process")["editor_worker"]


def test_served_scopes_bind_the_package_entry_point_their_listener_runs() -> None:
    # The served drivers start ``python -m image_correction editor-serve``, which runs
    # __main__.py (derived by test_subprocess_entry_points_are_followed).
    for name in ("served", "capacity-one"):
        assert "__main__.py" in TOP_SCOPES[name]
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
        for item in direct - members - set(SCOPE_EXCLUSIONS)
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
        for name in files:
            original = (copy / name).read_bytes()
            (copy / name).write_bytes(original + b"\n")
            try:
                assert qwen21_qualification._files_sha256(files) != before, name
            finally:
                (copy / name).write_bytes(original)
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
        for name in newly:
            original = (copy / name).read_bytes()
            (copy / name).write_bytes(original + b"\n")
            try:
                assert flux2_private_http.implementation_sha256() != before, name
            finally:
                (copy / name).write_bytes(original)
        assert flux2_private_http.implementation_sha256() == before
    finally:
        monkeypatch.undo()
        shutil.rmtree(copy, ignore_errors=True)


# Runs in a fresh interpreter: for each entry module (comma-separated first argument) and
# each blocked module (the other arguments), drop every loaded project module, refuse to
# import the blocked one and import the entry. The first blocked name is a control that
# no module matches.
_IMPORT_BLOCK_PROBE = """
import importlib
import importlib.abc
import json
import sys

results = {}
for entry in sys.argv[1].split(","):
    results[entry] = {}
    for blocked in sys.argv[2:]:
        for loaded in [name for name in sys.modules if name.split(".")[0] == "image_correction"]:
            del sys.modules[loaded]

        class Block(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None, _blocked=blocked):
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
print(json.dumps(results))
"""


def test_severity_of_the_four_previously_unhashed_qwen_http_modules_part_one() -> None:
    """WP12-B2d severity, part 1: which Qwen HTTP entry cannot even import without each.

    * ``flux2_private_http`` is the serve child the Qwen HTTP driver runs with ``-m`` and
      ``qwen21_qualification`` is that driver: both import ``reference_downscale`` and
      ``flux_reference_prompt``, but not the other two.
    * ``correction_production`` composes the production Qwen route from the HTTP report,
      and ``cli`` starts it: both import all four.

    Part 2, in ``test_qwen21_qualification.py``, traces the Qwen flows and shows that no
    function of these modules runs there, so an edit to one could break an import (a loud
    failure) but not change what the exercised Qwen path computes.
    """

    control = "not_a_project_module"
    omitted = sorted(name.removesuffix(".py") for name in QWEN_HTTP_REQUIRED - HTTP_REQUIRED)
    entries = ("flux2_private_http", "qwen21_qualification", "correction_production", "cli")
    completed = subprocess.run(
        [sys.executable, "-c", _IMPORT_BLOCK_PROBE, ",".join(entries), control, *omitted],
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
    production = {control: "imported", **dict.fromkeys(omitted, "import_error")}
    assert results == {
        "flux2_private_http": qualification,
        "qwen21_qualification": qualification,
        "correction_production": production,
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
