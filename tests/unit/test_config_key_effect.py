"""Ignored-setting detector (decision 337(1), R-255, CLAUDE.md section 5).

Every key of every validated profile model must be read by ``src`` runtime code in a way that can
change behaviour, or carry a reviewed row in ``tests/support/config_effect_allowlist.py``. A new
ignored key fails here, and so does an allowlist row that is no longer needed (the ratchet).
"""

from __future__ import annotations

import ast
import importlib
import re
from dataclasses import dataclass
from pathlib import Path

import pytest
from pydantic import BaseModel

import image_correction
from image_correction.config import RuntimeSettings
from tests.support import config_effect_allowlist as allow
from tests.support import config_effect_scan as scan
from tests.support.source_root import source_root

REPOSITORY = Path(__file__).resolve().parents[2]
FINDINGS_NOTE = REPOSITORY / "docs" / "note" / "R3-config-effect-findings.md"
DECISIONS_INDEX = REPOSITORY / "tasks" / "DECISIONS_INDEX.md"
DEFECT_TASK_PATTERN = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
MIN_REASON_LENGTH = 20
MIN_TREE_KEYS = 1000  # coverage guard: a broken enumeration must not pass silently
LOCATION_PATTERN = re.compile(r"([\w./]+\.py):(\d+)")


@dataclass(frozen=True)
class Analysis:
    tree: scan.KeyTree
    index: scan.ProjectIndex
    result: scan.ScanResult
    by_ident: dict[str, scan.KeyRef]
    mapped: frozenset[scan.KeyRef]
    derivations: frozenset[str]
    verdicts: dict[scan.KeyRef, scan.Verdict]
    unmapped_verdicts: dict[scan.KeyRef, scan.Verdict]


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
    tool_modules = {name for name, _ in allow.TOOL_MODULES}
    result = scan.Scanner(index, keys, hints, tool_modules).scan()
    derivations = frozenset(row.function for row in allow.DERIVATIONS)
    mapped = frozenset(by_ident[row[0]] for row in allow.CONSUMER_MAPPINGS if row[0] in by_ident)
    return Analysis(
        tree=tree,
        index=index,
        result=result,
        by_ident=by_ident,
        mapped=mapped,
        derivations=derivations,
        verdicts=scan.evaluate(keys, result, derivations=derivations, mapped=mapped),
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
    """Decision numbers that are not rows of ``tasks/DECISIONS_INDEX.md``."""

    index_text = DECISIONS_INDEX.read_text(encoding="utf-8")
    return [
        number for number in numbers if not re.search(rf"^\| {number} \|", index_text, re.MULTILINE)
    ]


def _test_function(reference: str) -> tuple[Path | None, str]:
    """Source of ``path::name`` plus the same-file helpers it calls, or ``(None, reason)``."""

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
    called = {
        call.func.id
        for call in ast.walk(test)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
    }
    lines = source.splitlines()
    parts = []
    for item in (test, *(functions[helper] for helper in sorted(called) if helper in functions)):
        first = min([item.lineno, *(decorator.lineno for decorator in item.decorator_list)])
        parts.append("\n".join(lines[first - 1 : item.end_lineno]))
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
        elif not scan.mentions_token(module, node, row.key.rpartition(".")[2]):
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
            site.kind == "validator" and site.function == validator
            for site in analysis.verdicts[key].sites
        ):
            problems.append(f"{row.key}: the scan sees no validator read in {validator}")
        path, text = _test_function(reference)
        if path is None:
            problems.append(f"{row.key}: {text}")
        elif "raises" not in text or key.field not in text:
            problems.append(f"{row.key}: {reference} asserts no refusal naming {key.field}")
    assert not problems, "\n".join(problems)


def test_tool_consumers_exist_and_read_the_field(analysis: Analysis) -> None:
    problems = []
    for row in allow.EXEMPTIONS:
        if not row.category.startswith(allow.TOOL_PREFIX):
            continue
        relative = row.category.removeprefix(allow.TOOL_PREFIX)
        path = (REPOSITORY / relative).resolve()
        field_name = row.key.rpartition(".")[2]
        if not path.is_relative_to(REPOSITORY) or relative.startswith("src/"):
            problems.append(f"{row.key}: {relative} is not a tool outside src")
        elif not path.is_file():
            problems.append(f"{row.key}: {relative} does not exist")
        elif not re.search(rf"\.{re.escape(field_name)}\b", path.read_text(encoding="utf-8")):
            problems.append(f"{row.key}: {relative} never reads .{field_name}")
    assert not problems, "\n".join(problems)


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
        reduced = scan.evaluate(keys, analysis.result, derivations=without, mapped=analysis.mapped)
        flipped = [
            key.ident
            for key in keys
            if analysis.verdicts[key].effective and not reduced[key].effective
        ]
        if not flipped:
            problems.append(f"{row.function}: no key depends on it (dead or not live); remove it")
    assert not problems, "\n".join(problems)


def test_tool_modules_exist_and_hold_reads(analysis: Analysis) -> None:
    problems = []
    seen_modules = {site.module for site in analysis.result.sites if site.kind == "tool"}
    for name, reason in allow.TOOL_MODULES:
        if name not in analysis.index.modules:
            problems.append(f"{name}: module not found")
        elif len(reason.strip()) < MIN_REASON_LENGTH:
            problems.append(f"{name}: reason missing or too short")
        elif name not in seen_modules:
            problems.append(f"{name}: reads no watched key; remove it from TOOL_MODULES")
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
