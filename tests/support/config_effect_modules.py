"""Which ``src`` modules can make a profile key effective (decision 337(1), R-255, F1).

A read counts as an effect only inside a *runtime* module: one that production code can reach.
The rule fails closed in two steps:

1. A module whose name marks a smoke, probe, qualification, parity or comparison tool, or that is
   on the reviewed ``extra_tools`` list, never counts, however it is imported.
2. Every other module counts only when it is reachable from an entry point through imports (also
   inside functions; ``TYPE_CHECKING`` blocks excluded) or ``image_correction.<module>`` string
   references, without passing through a tool module. Entry points are the ``[project.scripts]``
   targets, ``__main__.py`` and every non-tool module with an ``if __name__ == "__main__"`` guard
   (worker and service processes that the supervisors start with ``-m``).

A new module that nothing imports, and a new smoke or probe, therefore never turn a key effective;
a runtime module that production reaches only by a route this graph cannot see shows up as an
unexplained ignored key and needs a reviewed row.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field

from tests.support.config_effect_scan import ROOT_PACKAGE, ModuleInfo, ProjectIndex

# Test-only vocabulary: name fragments that mark a module as a driver, not a service.
TOOL_NAME_PATTERN = re.compile(r"(smoke|probe|qualification|parity|comparison)")
_MODULE_STRING = re.compile(rf"^{ROOT_PACKAGE}(\.[A-Za-z_][A-Za-z0-9_]*)+$")


@dataclass(frozen=True)
class ModuleClasses:
    """Partition of the scanned modules; ``non_runtime`` is what the scanner treats as a tool."""

    entry: frozenset[str]
    runtime: frozenset[str]
    tools: frozenset[str]
    unreachable: frozenset[str]
    graph: Mapping[str, frozenset[str]] = field(default_factory=dict)

    @property
    def non_runtime(self) -> frozenset[str]:
        return self.tools | self.unreachable


def is_tool_name(module: str) -> bool:
    return TOOL_NAME_PATTERN.search(module.rpartition(".")[2]) is not None


def _is_type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _walk_runtime(tree: ast.AST) -> Iterable[ast.AST]:
    """All nodes except those under ``if TYPE_CHECKING:``."""

    stack = [tree]
    while stack:
        node = stack.pop()
        yield node
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.If) and _is_type_checking(child.test):
                stack.extend(child.orelse)
                continue
            stack.append(child)


def _longest_module(name: str, modules: Collection[str]) -> str | None:
    parts = name.split(".")
    for cut in range(len(parts), 0, -1):
        candidate = ".".join(parts[:cut])
        if candidate in modules:
            return candidate
    return None


def _parents(module: str, modules: Collection[str]) -> set[str]:
    parts = module.split(".")
    prefixes = {".".join(parts[:cut]) for cut in range(1, len(parts))}
    return prefixes & set(modules)


def _imports(info: ModuleInfo, modules: Collection[str]) -> set[str]:
    package = info.name if info.is_package else info.name.rpartition(".")[0]
    found: set[str] = set()
    for node in _walk_runtime(info.tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base_parts = package.split(".")
                base = ".".join(base_parts[: len(base_parts) - (node.level - 1)])
                base = f"{base}.{node.module}" if node.module else base
            else:
                base = node.module or ""
            names = [base]
            names += [f"{base}.{alias.name}" for alias in node.names]
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and _MODULE_STRING.match(node.value)
        ):
            names = [node.value]
        for name in names:
            target = _longest_module(name, modules)
            if target is not None and target != info.name:
                found.add(target)
    return found


def _has_main_guard(tree: ast.Module) -> bool:
    for node in tree.body:
        if isinstance(node, ast.If) and isinstance(node.test, ast.Compare):
            left = node.test.left
            if isinstance(left, ast.Name) and left.id == "__name__":
                return True
    return False


def script_modules(scripts: Mapping[str, str]) -> set[str]:
    """Module names of ``[project.scripts]`` targets (``pkg.module:function``)."""

    return {target.partition(":")[0] for target in scripts.values()}


def classify_modules(
    index: ProjectIndex,
    *,
    scripts: Mapping[str, str],
    extra_tools: Collection[str] = (),
) -> ModuleClasses:
    modules = set(index.modules)
    tools = {name for name in modules if is_tool_name(name)} | set(extra_tools)
    graph: dict[str, frozenset[str]] = {}
    for name, info in index.modules.items():
        edges = _imports(info, modules)
        for target in list(edges):
            edges |= _parents(target, modules)
        graph[name] = frozenset(edges | _parents(name, modules))
    entry = {
        name
        for name, info in index.modules.items()
        if name not in tools and (name.endswith(".__main__") or _has_main_guard(info.tree))
    } | (script_modules(scripts) & modules)
    reached: set[str] = set()
    pending = [name for name in sorted(entry) if name not in tools]
    while pending:
        name = pending.pop()
        if name in reached or name in tools:
            continue
        reached.add(name)
        pending.extend(sorted(graph[name] - reached - tools))
    return ModuleClasses(
        entry=frozenset(entry),
        runtime=frozenset(reached),
        tools=frozenset(tools),
        unreachable=frozenset(modules - reached - tools),
        graph=graph,
    )


LOADER_NAME = re.compile(r"^(load|parse|read)_")
# Calls that turn text or a file into data; a loader that validates a model reads its input so.
_READ_CALLS = frozenset(
    {
        "safe_load",
        "load_strict_yaml",
        "read_text",
        "read_bytes",
        "loads",
        "loads_bounded",
        "strict_generation_json",
        "model_validate_json",
    }
)


def _annotation_names(annotation: ast.expr | None) -> set[str]:
    if annotation is None:
        return set()
    names: set[str] = set()
    for node in ast.walk(annotation):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(ast.unparse(node))
    return names


def _call_name(call: ast.Call) -> str:
    func = call.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def discover_validated_classes(index: ProjectIndex) -> dict[str, list[str]]:
    """Project classes that ``src`` validates from data: the roots a profile loader could have.

    Three sources (F3): every ``<Class>.model_validate*`` call whose receiver is a project class,
    the class that a ``load_*``, ``parse_*`` or ``read_*`` function names as its bounded
    ``validate_json_bounded`` model, and the class such a function that reads text or a file
    names as its return annotation. Maps the class qualified name to the modules that
    validate it. Receivers the tracker cannot type (``cls``, ``type(self)``, factories) are not
    classes of this index and are not reported.
    """

    found: dict[str, set[str]] = {}
    for info in index.modules.values():
        for node in ast.walk(info.tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr.startswith("model_validate")
            ):
                resolved = index.resolve_name(info.name, ast.unparse(node.func.value))
                if resolved in index.classes:
                    found.setdefault(resolved, set()).add(info.name)
        for node in info.tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not LOADER_NAME.match(node.name):
                continue
            calls = [child for child in ast.walk(node) if isinstance(child, ast.Call)]
            for call in calls:
                if _call_name(call) == "validate_json_bounded" and call.args:
                    resolved = index.resolve_name(info.name, ast.unparse(call.args[0]))
                    if resolved in index.classes:
                        found.setdefault(resolved, set()).add(info.name)
            if not any(_call_name(call) in _READ_CALLS for call in calls):
                continue
            for name in _annotation_names(node.returns):
                resolved = index.resolve_name(info.name, name)
                if resolved in index.classes:
                    found.setdefault(resolved, set()).add(info.name)
    return {name: sorted(modules) for name, modules in sorted(found.items())}
