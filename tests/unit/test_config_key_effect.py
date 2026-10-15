"""Ignored-setting detector (decision 337(1), R-255, CLAUDE.md section 5).

Every key of every validated profile model must be read by ``src`` runtime code in a way that can
change behaviour, or carry a reviewed row in ``tests/support/config_effect_allowlist.py``. A new
ignored key fails here, and so does an allowlist row that is no longer needed (the ratchet).
"""

from __future__ import annotations

import ast
import importlib
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

import pytest
from pydantic import BaseModel

import image_correction
from image_correction.config import RuntimeSettings
from tests.support import config_effect_allowlist as allow
from tests.support import config_effect_modules as modules
from tests.support import config_effect_scan as scan
from tests.support.source_root import source_root

REPOSITORY = Path(__file__).resolve().parents[2]
FINDINGS_NOTE = REPOSITORY / "docs" / "note" / "R3-config-effect-findings.md"
DECISIONS_INDEX = REPOSITORY / "tasks" / "DECISIONS_INDEX.md"
DECISIONS_ARCHIVE = REPOSITORY / "tasks" / "archive"
DEFECT_TASK_PATTERN = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
MIN_REASON_LENGTH = 20
GATE_SITE_KINDS = ("validator", "config-internal", "tool")
MIN_TREE_KEYS = 1000  # coverage guard: a broken enumeration must not pass silently
LOCATION_PATTERN = re.compile(r"([\w./]+\.py):(\d+)")


@dataclass(frozen=True)
class Analysis:
    tree: scan.KeyTree
    index: scan.ProjectIndex
    classes: modules.ModuleClasses
    result: scan.ScanResult
    by_ident: dict[str, scan.KeyRef]
    mapped: frozenset[scan.KeyRef]
    resolved: frozenset[scan.KeyRef]
    derivations: frozenset[str]
    verdicts: dict[scan.KeyRef, scan.Verdict]
    unmapped_verdicts: dict[scan.KeyRef, scan.Verdict]


def _project_scripts() -> dict[str, str]:
    project = tomllib.loads((REPOSITORY / "pyproject.toml").read_text(encoding="utf-8"))
    return dict(project["project"]["scripts"])


def _roots() -> dict[str, type[BaseModel]]:
    roots: dict[str, type[BaseModel]] = {"": RuntimeSettings}
    for label, module_name, class_name in allow.EXTRA_ROOTS:
        found = getattr(importlib.import_module(module_name), class_name)
        assert issubclass(found, BaseModel), f"{module_name}.{class_name} is not a model"
        roots[label] = found
    return roots


@pytest.fixture(scope="module")
def analysis() -> Analysis:
    source = source_root()
    origin = Path(image_correction.__file__).resolve()
    assert origin.is_relative_to(source.resolve()), f"image_correction imported from {origin}"
    tree = scan.enumerate_keys(_roots())
    keys = tree.keys()
    by_ident = {key.ident: key for key in keys}
    assert len(by_ident) == len(keys), "two keys share one identifier"
    index = scan.ProjectIndex.from_directory(source)
    hints = {name: target for name, (target, _) in allow.PARAMETER_HINTS.items()}
    classes = modules.classify_modules(
        index,
        scripts=_project_scripts(),
        extra_tools={name for name, _ in allow.EXTRA_TOOL_MODULES},
    )
    result = scan.Scanner(index, keys, hints, classes.non_runtime).scan()
    derivations = frozenset(row.function for row in allow.DERIVATIONS)
    mapped = frozenset(by_ident[row[0]] for row in allow.CONSUMER_MAPPINGS if row[0] in by_ident)
    resolved = frozenset(by_ident[row[0]] for row in allow.RESOLVED_ENTRIES if row[0] in by_ident)
    return Analysis(
        tree=tree,
        index=index,
        classes=classes,
        result=result,
        by_ident=by_ident,
        mapped=mapped,
        resolved=resolved,
        derivations=derivations,
        verdicts=scan.evaluate(
            keys, result, derivations=derivations, mapped=mapped, resolved=resolved
        ),
        unmapped_verdicts=scan.evaluate(keys, result, derivations=derivations),
    )


def _describe(verdict: scan.Verdict) -> str:
    where = "; ".join(
        f"{site.file}:{site.line} ({site.function}, {site.kind})" for site in verdict.sites[:3]
    )
    return f"{verdict.key.ident} [{verdict.status}] {where or 'no read site'}"


def _exempt_by_key() -> dict[str, allow.Exemption]:
    return {row.key: row for row in allow.EXEMPTIONS}


def _is_pin(analysis: Analysis, key: scan.KeyRef) -> bool:
    annotation = analysis.tree.classes[key.owner].model_fields[key.field].annotation
    return scan.is_single_value_literal(annotation)


def _undecided(numbers: list[str]) -> list[str]:
    """Decision numbers that are rows of neither ``tasks/DECISIONS_INDEX.md`` nor the verbatim
    archive of its closed ranges (``tasks/archive/DECISIONS_INDEX-*.md``, token economy)."""

    sources = [DECISIONS_INDEX, *sorted(DECISIONS_ARCHIVE.glob("DECISIONS_INDEX-*.md"))]
    index_text = "\n".join(path.read_text(encoding="utf-8") for path in sources)
    return [
        number for number in numbers if not re.search(rf"^\| {number} \|", index_text, re.MULTILINE)
    ]


def _test_function(reference: str) -> tuple[Path | None, str]:
    """Source of ``path::name`` plus the same-file helpers it reaches, or ``(None, reason)``."""

    relative, _, name = reference.partition("::")
    path = (REPOSITORY / relative).resolve()
    if not path.is_relative_to(REPOSITORY / "tests") or not path.is_file():
        return None, f"{relative} is not a test file"
    source = path.read_text(encoding="utf-8")
    functions = {
        node.name: node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)
    }
    test = functions.get(name)
    if test is None:
        return None, f"{relative} has no function {name}"
    lines = source.splitlines()
    pending, seen, parts = [test], {name}, []
    while pending:
        item = pending.pop()
        first = min([item.lineno, *(decorator.lineno for decorator in item.decorator_list)])
        parts.append("\n".join(lines[first - 1 : item.end_lineno]))
        for call in ast.walk(item):
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
                helper = call.func.id
                if helper in functions and helper not in seen:
                    seen.add(helper)
                    pending.append(functions[helper])
    return path, "\n".join(parts)


def _module_variable(module: scan.ModuleInfo, name: str) -> ast.AST | None:
    for node in module.tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            return node
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == name
        ):
            return node
    return None


def test_tree_enumeration_covers_the_profile(analysis: Analysis) -> None:
    assert len(analysis.tree.keys()) >= MIN_TREE_KEYS
    unscannable = sorted(
        key.ident
        for key in analysis.tree.paths
        if key.owner.rpartition(".")[0] not in analysis.index.modules
    )
    assert not unscannable, f"keys whose class lives outside the scanned source: {unscannable[:5]}"
    assert analysis.result.sites, "the scanner found no read site at all"


def test_every_key_is_effective_or_explained(analysis: Analysis) -> None:
    exempt = _exempt_by_key()
    unexplained = [
        _describe(verdict)
        for verdict in analysis.verdicts.values()
        if not verdict.effective and verdict.key.ident not in exempt
    ]
    assert not unexplained, (
        f"{len(unexplained)} profile key(s) validated by config.py have no runtime effect and no "
        "allowlist row (wire the key into runtime code, or add a reviewed row to "
        "tests/support/config_effect_allowlist.py):\n  " + "\n  ".join(sorted(unexplained))
    )


def test_exemptions_are_not_stale(analysis: Analysis) -> None:
    stale: list[str] = []
    for row in allow.EXEMPTIONS:
        key = analysis.by_ident.get(row.key)
        if key is None:
            stale.append(f"{row.key}: not a key of any scanned profile model")
        elif analysis.verdicts[key].effective:
            stale.append(
                f"{row.key}: now effective via {analysis.verdicts[key].via}; remove the "
                f"{row.category} row"
            )
    assert not stale, "stale allowlist rows:\n  " + "\n  ".join(stale)


def test_exemption_rows_are_well_formed() -> None:
    seen: set[str] = set()
    problems: list[str] = []
    for row in (*allow.EXEMPTIONS, *allow.PINS):
        if row.key in seen:
            problems.append(f"{row.key}: duplicate row")
        seen.add(row.key)
        if len(row.reason.strip()) < MIN_REASON_LENGTH:
            problems.append(f"{row.key}: reason missing or too short")
        category = row.category
        if category.startswith(allow.DEFECT_PREFIX):
            if not DEFECT_TASK_PATTERN.match(category.removeprefix(allow.DEFECT_PREFIX)):
                problems.append(f"{row.key}: known-defect needs a task id, got {category!r}")
        elif category.startswith(allow.TOOL_PREFIX):
            if not category.removeprefix(allow.TOOL_PREFIX):
                problems.append(f"{row.key}: consumed-by-tool needs a path")
        elif category not in allow.TEST_ONLY_CATEGORIES:
            problems.append(f"{row.key}: unknown category {category!r}")
    assert not problems, "\n".join(problems)


def test_documented_unused_rows_cite_a_recorded_decision() -> None:
    missing = []
    for row in allow.EXEMPTIONS:
        if row.category != "documented-unused-with-decision":
            continue
        numbers = re.findall(r"\d+", row.evidence)
        if not numbers or _undecided(numbers):
            missing.append(f"{row.key}: evidence {row.evidence!r} is not a decision in the index")
    assert not missing, "\n".join(missing)


# Loader roots (``EXTRA_ROOTS``): a schema marker of a root document is consumed by the loader that
# validates the document, so that loader may stand for the function using the marker (R2-2).
ROOT_DOCUMENTS = frozenset(f"{module}.{name}" for _, module, name in allow.EXTRA_ROOTS)


def _validates(node: ast.AST, owner: str) -> bool:
    """Whether ``node`` calls ``<owner>.model_validate*`` (the loader of a root document)."""

    return any(
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr.startswith("model_validate")
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == owner
        for call in ast.walk(node)
    )


def test_schema_pinned_rows_cite_decisions_and_a_function_using_the_marker(
    analysis: Analysis,
) -> None:
    problems = []
    for row in (*allow.EXEMPTIONS, *allow.PINS):
        if row.category != allow.SCHEMA_PINNED:
            continue
        key = analysis.by_ident.get(row.key)
        if key is None:
            problems.append(f"{row.key}: not a key of any scanned profile model")
            continue
        if not _is_pin(analysis, key):
            problems.append(f"{row.key}: schema-pinned applies only to single-value Literals")
        decisions, _, rest = row.evidence.partition("|")
        numbers = decisions.split(",")
        if not all(number.isdigit() for number in numbers) or _undecided(numbers):
            problems.append(f"{row.key}: decisions {decisions!r} are not rows of the index")
        file, _, target = rest.partition("|")
        module = scan.module_for_file(analysis.index, file)
        node = scan.find_function(analysis.index, module, target) if module else None
        if module is None or node is None:
            problems.append(f"{row.key}: {file}|{target} names no function")
        elif not scan.mentions_token(module, node, row.key.rpartition(".")[2]) and not (
            key.owner in ROOT_DOCUMENTS and _validates(node, key.owner.rpartition(".")[2])
        ):
            problems.append(f"{row.key}: {file}:{target} never mentions the field")
    assert not problems, "\n".join(problems)


def test_every_single_value_literal_is_pinned_for_a_reason(analysis: Analysis) -> None:
    """Decision 315: a single-value ``Literal`` is a defect unless a reviewed row says otherwise."""

    pinned = {row.key: row for row in allow.PINS}
    exempt = _exempt_by_key()
    pin_categories = (allow.SCHEMA_PINNED, allow.EVIDENCE_IDENTITY, allow.DEFECT_PREFIX)
    problems = []
    for key in analysis.tree.paths:
        if not _is_pin(analysis, key):
            continue
        row = exempt.get(key.ident)
        if key.ident in pinned and row is not None:
            problems.append(f"{key.ident}: in both PINS and EXEMPTIONS")
        elif key.ident in pinned:
            if not analysis.verdicts[key].effective:
                problems.append(f"{key.ident}: ignored pin; its row belongs in EXEMPTIONS")
        elif row is None or not row.category.startswith(pin_categories):
            problems.append(
                f"{key.ident}: single-value Literal pin with no reviewed row (make the value a "
                "profile choice, or add a known-defect, schema-pinned or evidence-identity row)"
            )
    for row in allow.PINS:
        listed = analysis.by_ident.get(row.key)
        if listed is None or not _is_pin(analysis, listed):
            problems.append(f"{row.key}: PINS row is not a single-value Literal key")
        elif not (
            row.category == allow.SCHEMA_PINNED or row.category.startswith(allow.DEFECT_PREFIX)
        ):
            problems.append(f"{row.key}: a PINS row is schema-pinned or a known-defect")
    assert not problems, f"{len(problems)} pin problem(s):\n  " + "\n  ".join(sorted(problems))


def test_validation_gates_name_the_validator_and_a_refusal_test(analysis: Analysis) -> None:
    problems = []
    for row in allow.EXEMPTIONS:
        if row.category != allow.VALIDATION_GATE:
            continue
        key = analysis.by_ident.get(row.key)
        if key is None:
            continue
        file, _, rest = row.evidence.partition("|")
        validator, _, reference = rest.partition("|")
        module = scan.module_for_file(analysis.index, file)
        node = scan.find_function(analysis.index, module, validator) if module else None
        if module is None or node is None:
            problems.append(f"{row.key}: validator {file}|{validator} not found")
            continue
        if not scan.mentions_token(module, node, key.field):
            problems.append(f"{row.key}: validator {validator} never reads {key.field}")
        if not any(
            site.kind in GATE_SITE_KINDS and site.function == validator
            for site in analysis.verdicts[key].sites
        ):
            problems.append(f"{row.key}: the scan sees no gate read in {validator}")
        path, text = _test_function(reference)
        owner = key.owner.rpartition(".")[2]
        names = {owner, validator.rpartition(".")[2], validator.partition(".")[0]}
        if path is None:
            problems.append(f"{row.key}: {text}")
        elif "raises" not in text or key.field not in text:
            problems.append(f"{row.key}: {reference} asserts no refusal naming {key.field}")
        elif not any(re.search(rf"\b{re.escape(name)}\b", text) for name in names):
            problems.append(f"{row.key}: {reference} never names {owner} or {validator}")
    assert not problems, "\n".join(problems)


def test_tool_consumers_exist_and_read_the_field(analysis: Analysis) -> None:
    """A tool consumer is a script outside ``src`` or a non-runtime ``src`` module (F1)."""

    problems = []
    for row in allow.EXEMPTIONS:
        if not row.category.startswith(allow.TOOL_PREFIX):
            continue
        relative = row.category.removeprefix(allow.TOOL_PREFIX)
        path = (REPOSITORY / relative).resolve()
        key = analysis.by_ident.get(row.key)
        field_name = row.key.rpartition(".")[2]
        if not path.is_relative_to(REPOSITORY) or not path.is_file():
            problems.append(f"{row.key}: {relative} does not exist inside the repository")
        elif relative.startswith("src/"):
            inside = relative.removeprefix("src/image_correction/")
            module = scan.module_for_file(analysis.index, inside)
            if module is None or module.name not in analysis.classes.non_runtime:
                problems.append(f"{row.key}: {relative} is a runtime module, not a tool")
            elif key is not None and any(
                site.kind == "tool" and site.module == module.name
                for site in analysis.verdicts[key].sites
            ):
                continue
            elif not row.evidence:
                problems.append(f"{row.key}: the scan sees no tool read in {relative}")
            else:
                problems.extend(_by_name_tool_read(analysis, row, path, relative))
        elif "|" in row.evidence:
            problems.extend(_by_name_tool_read(analysis, row, path, relative))
        elif row.evidence:
            # Read through a component that ``resolve_runtime_settings`` stores under this name.
            config_module = analysis.index.modules["image_correction.config"]
            if row.evidence not in path.read_text("utf-8"):
                problems.append(f"{row.key}: {relative} never reads the component {row.evidence}")
            elif not _names_entry(config_module, row.evidence):
                problems.append(f"{row.key}: config.py never stores the component {row.evidence}")
        elif not re.search(rf"(?:\.|\[['\"]){re.escape(field_name)}\b", path.read_text("utf-8")):
            problems.append(f"{row.key}: {relative} never reads {field_name}")
    assert not problems, "\n".join(problems)


def _by_name_tool_read(
    analysis: Analysis, row: allow.Exemption, path: Path, relative: str
) -> list[str]:
    """A by-name read in a config function (``file|function``) that only the tool calls."""

    field_name = row.key.rpartition(".")[2]
    file, _, function = row.evidence.partition("|")
    owner_module = scan.module_for_file(analysis.index, file)
    node = (
        scan.find_function(analysis.index, owner_module, function)
        if owner_module is not None
        else None
    )
    if owner_module is None or node is None or row.key not in analysis.by_ident:
        return [f"{row.key}: evidence {row.evidence!r} names no function"]
    if not scan.reads_field_by_name(owner_module, node, field_name, (owner_module,)):
        return [f"{row.key}: {row.evidence} does not read {field_name!r}"]
    if function.rpartition(".")[2] not in path.read_text(encoding="utf-8"):
        return [f"{row.key}: {relative} never calls {function}"]
    return []


def test_evidence_identity_rows_name_a_function_that_mentions_the_key(
    analysis: Analysis,
) -> None:
    problems = []
    for row in allow.EXEMPTIONS:
        if row.category != "evidence-identity":
            continue
        file, _, rest = row.evidence.partition("|")
        target, _, token = rest.partition("|")
        token = token or row.key.rpartition(".")[2]
        module = scan.module_for_file(analysis.index, file)
        if module is None or not target:
            problems.append(f"{row.key}: evidence {row.evidence!r} names no source file or target")
            continue
        node: ast.AST | None = scan.find_function(analysis.index, module, target)
        node = node or _module_variable(module, target)
        if node is None:
            problems.append(f"{row.key}: {target} not found in {file}")
        elif not scan.mentions_token(module, node, token):
            problems.append(f"{row.key}: {file}:{target} never mentions {token!r}")
    assert not problems, "\n".join(problems)


def test_consumer_mappings_are_needed_and_real(analysis: Analysis) -> None:
    problems = []
    seen: set[str] = set()
    for ident, file, function, reason, token in allow.CONSUMER_MAPPINGS:
        if ident in seen:
            problems.append(f"{ident}: duplicate mapping row")
        seen.add(ident)
        key = analysis.by_ident.get(ident)
        module = scan.module_for_file(analysis.index, file)
        if len(reason.strip()) < MIN_REASON_LENGTH:
            problems.append(f"{ident}: reason missing or too short")
        if key is None:
            problems.append(f"{ident}: not a key of any scanned profile model")
            continue
        if analysis.unmapped_verdicts[key].effective:
            problems.append(f"{ident}: effective without the row; remove it")
        if module is None:
            problems.append(f"{ident}: {file} not found")
            continue
        if module.name not in analysis.classes.runtime:
            problems.append(f"{ident}: consumer {file} is not a runtime module (F1)")
        node = scan.find_function(analysis.index, module, function)
        if node is None:
            problems.append(f"{ident}: function {function} not found in {file}")
        else:
            name = token or key.field
            owner_module = analysis.index.modules.get(key.owner.rpartition(".")[0])
            tables = (owner_module,) if owner_module is not None else ()
            if not scan.reads_field_by_name(module, node, name, tables):
                problems.append(f"{ident}: {file}:{function} does not read {name!r}")
        if ident in _exempt_by_key():
            problems.append(f"{ident}: both mapped and exempt")
    assert not problems, "\n".join(problems)


def test_derivations_exist_are_live_and_needed(analysis: Analysis) -> None:
    keys = analysis.tree.keys()
    problems = []
    for row in allow.DERIVATIONS:
        # Longest module prefix that is a scanned module; the remainder is the qualname.
        parts = row.function.split(".")
        module = next(
            (
                analysis.index.modules[".".join(parts[:cut])]
                for cut in range(len(parts) - 1, 0, -1)
                if ".".join(parts[:cut]) in analysis.index.modules
            ),
            None,
        )
        if module is None:
            problems.append(f"{row.function}: module not found")
            continue
        local = row.function.removeprefix(module.name + ".")
        if scan.find_function(analysis.index, module, local) is None:
            problems.append(f"{row.function}: function not found")
            continue
        without = analysis.derivations - {row.function}
        reduced = scan.evaluate(
            keys,
            analysis.result,
            derivations=without,
            mapped=analysis.mapped,
            resolved=analysis.resolved,
        )
        flipped = [
            key.ident
            for key in keys
            if analysis.verdicts[key].effective and not reduced[key].effective
        ]
        if not flipped:
            problems.append(f"{row.function}: no key depends on it (dead or not live); remove it")
    assert not problems, "\n".join(problems)


def test_extra_tool_modules_are_real_and_not_already_tools(analysis: Analysis) -> None:
    problems = []
    for name, reason in allow.EXTRA_TOOL_MODULES:
        if name not in analysis.index.modules:
            problems.append(f"{name}: module not found")
        elif len(reason.strip()) < MIN_REASON_LENGTH:
            problems.append(f"{name}: reason missing or too short")
        elif modules.is_tool_name(name):
            problems.append(f"{name}: the name already marks a tool; remove the row")
    assert not problems, "\n".join(problems)


def test_module_classes_partition_the_source_and_tool_names_never_count(
    analysis: Analysis,
) -> None:
    classes = analysis.classes
    everything = set(analysis.index.modules)
    parts = (classes.runtime, classes.tools, classes.unreachable)
    assert set().union(*parts) == everything
    assert sum(len(part) for part in parts) == len(everything), "a module is in two classes"
    assert classes.entry <= classes.runtime
    assert classes.entry, "no production entry point was found"
    named = {name for name in everything if modules.is_tool_name(name)}
    assert named, "no smoke, probe, qualification, parity or comparison module found"
    assert not named & classes.runtime, (
        f"tool-named modules counted as runtime: {named & classes.runtime}"
    )
    assert named <= classes.tools


def test_unreachable_modules_are_reviewed_exactly(analysis: Analysis) -> None:
    """F1: an unimported module never counts; a new one needs a review row."""

    computed = {name.removeprefix("image_correction.") for name in analysis.classes.unreachable}
    reviewed = {name for name, _ in allow.REVIEWED_UNREACHABLE}
    assert len(reviewed) == len(allow.REVIEWED_UNREACHABLE), "duplicate reviewed module"
    assert computed == reviewed, (
        f"unreviewed unreachable modules: {sorted(computed - reviewed)}; "
        f"reviewed but now reachable or gone: {sorted(reviewed - computed)}"
    )
    assert all(len(reason.strip()) >= MIN_REASON_LENGTH for _, reason in allow.REVIEWED_UNREACHABLE)


def test_the_load_bearing_runtime_modules_are_reached(analysis: Analysis) -> None:
    """Canaries for the import walk: the listeners and the correction runtime are runtime."""

    reached = {name.removeprefix("image_correction.") for name in analysis.classes.runtime}
    missing = {
        "config",
        "cli",
        "correction_runtime",
        "managed_service_server",
        "qwen_service",
        "editor_service",
        "knowledge_runtime",
    } - reached
    assert not missing, f"the import walk lost runtime modules: {sorted(missing)}"


def _real_class(qualified: str) -> type | None:
    module, _, name = qualified.rpartition(".")
    found = getattr(importlib.import_module(module), name, None)
    return found if isinstance(found, type) else None


def test_every_validated_model_is_a_scanned_root_or_a_skipped_root(analysis: Analysis) -> None:
    """F3: search the ``model_validate`` and ``load_*`` sites for roots nobody scanned."""

    scanned = set(analysis.tree.classes)
    skipped = [name for name, _ in allow.SKIPPED_ROOTS]
    unlisted = []
    covered: set[str] = set()
    for qualified, validating in modules.discover_validated_classes(analysis.index).items():
        real = _real_class(qualified)
        if real is None or not issubclass(real, BaseModel):
            continue
        if f"{real.__module__}.{real.__qualname__}" in scanned:
            continue
        relative = qualified.removeprefix("image_correction.")
        hits = [name for name in skipped if relative == name or relative.startswith(name + ".")]
        covered.update(hits)
        if not hits:
            unlisted.append(f"{relative} (validated in {', '.join(validating)})")
    assert not unlisted, (
        "a pydantic model that src validates from data is neither a scanned root "
        "(allowlist EXTRA_ROOTS) nor a reviewed skipped root (SKIPPED_ROOTS):\n  "
        + "\n  ".join(unlisted)
    )
    unused = [name for name in skipped if name not in covered and "(" not in name]
    assert not unused, f"skipped roots that no src model matches: {unused}"


def test_whole_module_skipped_roots_name_only_non_runtime_modules(analysis: Analysis) -> None:
    """R2-1: a runtime module's records are reviewed one class at a time, never wholesale."""

    problems = []
    for name, _ in allow.SKIPPED_ROOTS:
        if "(" in name:
            continue
        module = f"image_correction.{name}"
        if module in analysis.index.modules:
            if module in analysis.classes.runtime:
                problems.append(f"{name}: runtime module skipped wholesale; list its classes")
        elif module.rpartition(".")[0] not in analysis.index.modules:
            problems.append(f"{name}: names neither a module nor a module.Class")
    assert not problems, "\n".join(problems)


def test_extra_roots_are_validated_by_a_discovered_loader(analysis: Analysis) -> None:
    found = modules.discover_validated_classes(analysis.index)
    for _label, module_name, class_name in allow.EXTRA_ROOTS:
        assert f"{module_name}.{class_name}" in found, f"{class_name} is validated by no src loader"


def _names_entry(module: scan.ModuleInfo, entry: str) -> bool:
    """Whether the module names the entry, also as the tail of an f-string key ``...:entry``."""

    return scan.mentions_token(module, module.tree, entry) or any(
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value.endswith(f":{entry}")
        for node in ast.walk(module.tree)
    )


def test_resolved_entries_are_read_by_a_runtime_consumer(analysis: Analysis) -> None:
    """F2: a key stored by ``resolve_runtime_settings`` counts while runtime reads it."""

    config_module = analysis.index.modules["image_correction.config"]
    resolver = scan.find_function(analysis.index, config_module, "resolve_runtime_settings")
    keys = analysis.tree.keys()
    without = scan.evaluate(
        keys, analysis.result, derivations=analysis.derivations, mapped=analysis.mapped
    )
    problems = []
    seen: set[str] = set()
    for ident, output, entry, consumer, reason in allow.RESOLVED_ENTRIES:
        key = analysis.by_ident.get(ident)
        if ident in seen:
            problems.append(f"{ident}: duplicate resolved row")
        seen.add(ident)
        if len(reason.strip()) < MIN_REASON_LENGTH:
            problems.append(f"{ident}: reason missing or too short")
        if key is None:
            problems.append(f"{ident}: not a key of any scanned profile model")
            continue
        if without[key].effective:
            problems.append(f"{ident}: effective without the row; remove it")
        if ident in _exempt_by_key():
            problems.append(f"{ident}: both resolved and exempt")
        if not any(
            site.function == "resolve_runtime_settings" and site.module == config_module.name
            for site in analysis.verdicts[key].sites
        ) and not (
            # By name: a getattr over the owner whose module-level name table lists the field.
            key.owner == "image_correction.config.PathSettings"
            and scan.reads_field_by_name(config_module, resolver, key.field)
        ):
            problems.append(f"{ident}: resolve_runtime_settings does not read it")
        if entry and not _names_entry(config_module, entry):
            problems.append(f"{ident}: config.py never names the entry {entry!r}")
        module = scan.module_for_file(analysis.index, consumer)
        if module is None or module.name not in analysis.classes.runtime:
            problems.append(f"{ident}: consumer {consumer} is not a runtime module")
            continue
        if not scan.mentions_token(module, module.tree, output):
            problems.append(f"{ident}: {consumer} never reads the output {output!r}")
        if entry and not scan.mentions_token(module, module.tree, entry):
            problems.append(f"{ident}: {consumer} never names the entry {entry!r}")
    assert resolver is not None, "resolve_runtime_settings not found"
    assert not problems, "\n".join(problems)


def test_parameter_hints_name_real_classes(analysis: Analysis) -> None:
    missing = [
        f"{name}: {target}"
        for name, (target, _) in allow.PARAMETER_HINTS.items()
        if target not in analysis.index.classes
    ]
    assert not missing, f"parameter hints name unknown classes: {missing}"


def test_skipped_roots_are_explained() -> None:
    for name, reason in allow.SKIPPED_ROOTS:
        assert name.strip()
        assert len(reason.strip()) >= MIN_REASON_LENGTH, name


def test_deferrals_are_effective_recorded_and_still_pending(analysis: Analysis) -> None:
    note = FINDINGS_NOTE.read_text(encoding="utf-8").splitlines()
    source = source_root() / "image_correction"
    problems = []
    for row in allow.DEFERRALS:
        key = analysis.by_ident.get(row.key)
        if key is None or not analysis.verdicts[key].effective:
            problems.append(
                f"{row.key}: not an effective key (an ignored key is an EXEMPTIONS row)"
            )
        if not DEFECT_TASK_PATTERN.match(row.task):
            problems.append(f"{row.key}: deferral needs a task id, got {row.task!r}")
        if not row.decision.isdigit() or _undecided([row.decision]):
            problems.append(f"{row.key}: decision {row.decision!r} is not in the index")
        if len(row.reason.strip()) < MIN_REASON_LENGTH:
            problems.append(f"{row.key}: reason missing or too short")
        file, _, token = row.site.partition("|")
        path = source / file
        if not file or not token or not path.is_file():
            problems.append(f"{row.key}: site {row.site!r} is not file|token in src")
        elif token not in path.read_text(encoding="utf-8"):
            problems.append(f"{row.key}: {token} left {file}; the deferral landed, remove the row")
        cited = [
            line
            for line in note
            if f"`{row.key}`" in line and "deferred" in line.lower() and file in line
        ]
        if not cited or not LOCATION_PATTERN.search(cited[0]):
            problems.append(f"{row.key}: the findings note does not cite it as deferred at {file}")
    assert not problems, "\n".join(problems)


def test_findings_note_lists_every_known_defect_with_a_location(analysis: Analysis) -> None:
    note = FINDINGS_NOTE.read_text(encoding="utf-8")
    lines = note.splitlines()
    source = source_root() / "image_correction"
    problems = []
    for row in (*allow.EXEMPTIONS, *allow.PINS):
        if not row.category.startswith(allow.DEFECT_PREFIX):
            continue
        token = f"`{row.key}`"
        cited = [line for line in lines if token in line and LOCATION_PATTERN.search(line)]
        if not cited:
            problems.append(f"{row.key}: not in the findings note with a file:line citation")
            continue
        for file, number in LOCATION_PATTERN.findall(cited[0]):
            candidates = [source / file, REPOSITORY / file]
            existing = next((path for path in candidates if path.is_file()), None)
            if existing is None:
                problems.append(f"{row.key}: cited file {file} does not exist")
            elif int(number) > len(existing.read_text(encoding="utf-8").splitlines()):
                problems.append(f"{row.key}: {file}:{number} is beyond the end of the file")
    assert not problems, "\n".join(problems)
