"""R3-A3 attempt 4 (R3-SOL-F1): one guarded accessor for every automatic-reference consumer.

Invariant (an allowlist, fail closed): automatic reference bytes reach a consumer only
through ``AutoReferenceUse.dispatch`` (``CorrectionPipeline._use`` inside the pipeline),
which checks authority, holds the job's use lease for the whole call and rechecks
afterwards. Purge stays incomplete (HTTP 409) while a lease is held, and leases never nest.

Evidence class: unit and mock_contract. A real project-local ``CorrectionJobStore``,
registry, allocation, support assembly, pipeline, composite and technical verifier run on
tiny synthetic rasters; the editor, SAM, visual verifier and identity judge are labelled
doubles. No network, model, GPU or provider call is made.
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import inspect
import itertools
import os
import re
import textwrap
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast
from unittest import mock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import image_correction.auto_reference_execution as execution_module
import image_correction.correction_pipeline as pipeline_module
from image_correction.audit_plan import EditOperationKind
from image_correction.auto_reference_execution import finalize_auto_reference_result
from image_correction.correction_composition import PipelineTechnicalVerifier
from image_correction.correction_jobs import (
    AutoReferencePurgeError,
    AutoReferenceRevokedError,
    AutoReferenceUse,
    AutoReferenceUseNestedError,
    CorrectionJobStore,
    CorrectionJobStoreError,
    dispatch_auto_reference_use,
)
from image_correction.correction_pipeline import (
    AUTO_REFERENCE_AUTHORITY_REVOKED,
    CapabilityPreflight,
    CorrectionPipeline,
    CorrectionPipelineInput,
    CorrectionPipelineResult,
    EditorExecutor,
    InstructionCompiler,
    PipelineStage,
    PipelineStatus,
    TechnicalVerifier,
    VisualVerifier,
    route_capability_preflight,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.edit_compiler import compile_edit_instruction
from image_correction.reference_downscale import ReferenceCap
from image_correction.support_assembly import assemble_correction_pipeline_input
from tests.unit.auto_reference_doubles import ScriptedJudge
from tests.unit.test_auto_reference_execution import Stored, _prepare, _resolved, _support
from tests.unit.test_auto_reference_revocation import revoke
from tests.unit.test_composite_pipeline import Editor, Visual, _profile, _strategy
from tests.unit.test_correction_pipeline import technical_report
from tests.unit.test_support_assembly import SamExecutor, _approved, _mask


@pytest.fixture(autouse=True)
def assert_source_origin() -> None:
    """Verify the selected source in each worker, including copied-source mutants."""
    import image_correction

    expected = Path(os.environ.get("PYTHONPATH", str(Path(__file__).resolve().parents[2] / "src")))
    assert Path(image_correction.__file__).resolve().is_relative_to(expected.resolve())


# Structural registry: every reader of reference bytes in the pipeline module.

# Constructor parameter -> (stored attribute, class). A consumer receives requests that
# may carry reference bytes and is reachable only through ``_use``; a reference-free
# dependency never receives them (the taint scan proves it). A new parameter fails the
# registry test until it is classified here.
CONSTRUCTOR_REGISTRY: dict[str, tuple[str, str]] = {
    "auto_reference_store": ("_auto_reference_store", "authority_subject"),
    "editor": ("_editor", "consumer"),
    "technical_verifier": ("_technical_verifier", "consumer"),
    "visual_verifier": ("_visual_verifier", "consumer"),
    "capability_preflight": ("_preflight", "consumer"),
    "compiler": ("_compiler", "consumer"),
    "preservation": ("_preservation", "reference_free"),
    "result_gate": ("_result_gate", "reference_free"),
    "monotonic": ("_monotonic", "reference_free"),
    "cancel_requested": ("_cancel_requested", "reference_free"),
    "size_multiple": ("_size_multiple", "reference_free"),
    "reference_cap": ("_reference_cap", "reference_free"),
}
CONSUMER_PROTOCOLS: dict[str, type] = {
    "_editor": EditorExecutor,
    "_technical_verifier": TechnicalVerifier,
    "_visual_verifier": VisualVerifier,
    "_preflight": CapabilityPreflight,
    "_compiler": InstructionCompiler,
}
CONSUMER_ATTRIBUTES = frozenset(
    attribute for attribute, kind in CONSTRUCTOR_REGISTRY.values() if kind == "consumer"
)
# Every function the pipeline module imports that takes a reference carrier.
IMPORTED_REQUEST_READERS = {
    "plan_sent_edit": "consumer",  # decodes oversized references to plan the sent canvas
    "cap_request_references": "consumer",  # decodes and downscales reference bytes
    "compile_edit_instruction": "consumer",  # the default ``compiler`` consumer
    "editor_support_issues": "descriptor_only",
    "reference_input_manifest": "descriptor_only",
}
DESCRIPTOR_ONLY = frozenset(
    name for name, kind in IMPORTED_REQUEST_READERS.items() if kind == "descriptor_only"
)

# Types whose values may carry reference bytes.
CARRIER = re.compile(r"\b(?:EditRequest|CorrectionPipelineInput|SentEdit|EditorReferenceBinding)\b")
CARRIER_CLASSES = frozenset({"CorrectionPipelineInput"})
# Attributes that never hold reference bytes on any carrier; reading one ends the taint.
# Every other attribute of a carrier (``references``, ``image``, ``data``, ``edit_request``,
# ``request`` or anything new) stays tainted: the list is an allowlist.
BYTE_FREE_ATTRIBUTES = frozenset(
    {
        # EditRequest: the source image, plan bindings, masks and capability metadata.
        "source",
        "requirements",
        "preservation",
        "regions",
        "edits",
        "selected_mask_transport",
        "region_guide",
        "native_mask",
        "preservation_mode",
        "canvas",
        "capabilities",
        "seed",
        "strength",
        "request_id",
        "plan_id",
        "plan_sha256",
        "prompt_revision",
        "schema_version",
        "stage",
        # Reference bindings and image payloads: identity and geometry only.
        "descriptor",
        "reference_id",
        "role",
        "role_description",
        "subject",
        "requirement_ids",
        "edit_ids",
        "region_ids",
        "allowed_transfers",
        "do_not_transfer",
        # CorrectionPipelineInput: reviewed identities, masks and controls.
        "job_id",
        "reviewed_plan",
        "config_sha256",
        "support_status",
        "support_reason_code",
        "diagnostic_support_mask_png",
        "preservation_goals",
        "requested_preservation_mode",
        "preservation_strategy",
        "deadline_monotonic",
        "support_envelopes",
        "support_preview_sha256",
        "auto_reference_assignments",
        # SentEdit: masks and the resize record.
        "support_mask_png",
        "reviewed_support_mask_png",
        "sent_support_mask_png",
        "resize",
        "transformed",
    }
)
# Builtins that send nothing anywhere; the value says whether the result keeps the taint.
PURE_BUILTINS = {
    "isinstance": False,
    "type": False,
    "bool": False,
    "len": False,
    "any": False,
    "all": False,
    "range": False,
    "tuple": True,
    "list": True,
    "set": True,
    "frozenset": True,
    "dict": True,
    "sorted": True,
    "enumerate": True,
    "zip": True,
    "max": True,
    "min": True,
}
COPY_METHODS = frozenset({"model_copy"})
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)
_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _names(target: ast.AST) -> set[str]:
    return {node.id for node in ast.walk(target) if isinstance(node, ast.Name)}


def _is_self(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id == "self"


def _consumer_return(expression: ast.AST) -> str:
    """The declared return type of a ``_use`` consumer; unknown consumers are carriers."""

    if isinstance(expression, ast.Attribute) and _is_self(expression.value):
        protocol = CONSUMER_PROTOCOLS.get(expression.attr)
        if protocol is not None:
            return str(inspect.signature(protocol.__call__).return_annotation)
    if isinstance(expression, ast.Name):
        function = getattr(pipeline_module, expression.id, None)
        if inspect.isfunction(function):
            return str(inspect.signature(function).return_annotation)
    return "EditRequest"


class TaintScan:
    """Flow-insensitive taint scan of the pipeline module: reports every unguarded read."""

    def __init__(self, tree: ast.Module) -> None:
        self.violations: list[str] = []
        self.returns: dict[str, str] = {}
        self.methods: dict[str, set[str]] = {}
        self.return_taint: set[str] = set()
        self.parameter_taint: dict[str, set[str]] = {}
        self.accessors = 0
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # A function without a return annotation is assumed to return a carrier.
                text = "EditRequest" if node.returns is None else ast.unparse(node.returns)
                self.returns[node.name] = f"{self.returns.get(node.name, '')} {text}"
            if isinstance(node, ast.ClassDef):
                self.methods[node.name] = {
                    item.name
                    for item in node.body
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                }
        self._propagate_helpers(tree)
        self._body(tree.body, set(), "", None)

    def _propagate_helpers(self, tree: ast.Module) -> None:
        """Fixed point through helper arguments, local aliases and returned bytes."""
        functions = [
            n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        by_name = {n.name: n for n in functions}
        changed = True
        while changed:
            before = (set(self.return_taint), {k: set(v) for k, v in self.parameter_taint.items()})
            for function in functions:
                env = set(self.parameter_taint.get(function.name, set()))
                for p in (
                    *function.args.posonlyargs,
                    *function.args.args,
                    *function.args.kwonlyargs,
                ):
                    if p.annotation is not None and CARRIER.search(ast.unparse(p.annotation)):
                        env.add(p.arg)
                own = list(self._own(function))
                pending = True
                while pending:
                    size = len(env)
                    for item in own:
                        for target, value in self._bindings(item):
                            if self.tainted(value, env):
                                env |= _names(target)
                    pending = len(env) != size
                for item in own:
                    if isinstance(item, ast.Return) and self.tainted(item.value, env):
                        self.return_taint.add(function.name)
                    if not isinstance(item, ast.Call):
                        continue
                    name = (
                        item.func.id
                        if isinstance(item.func, ast.Name)
                        else getattr(item.func, "attr", "")
                    )
                    target = by_name.get(name)
                    if target is None:
                        continue
                    parameters = [
                        p.arg
                        for p in (*target.args.posonlyargs, *target.args.args)
                        if p.arg != "self"
                    ]
                    incoming = self.parameter_taint.setdefault(name, set())
                    for parameter, argument in zip(parameters, item.args, strict=False):
                        if self.tainted(argument, env):
                            incoming.add(parameter)
                    for keyword in item.keywords:
                        if keyword.arg is not None and self.tainted(keyword.value, env):
                            incoming.add(keyword.arg)
            changed = before != (self.return_taint, self.parameter_taint)

    def _body(self, body: list[ast.stmt], env: set[str], prefix: str, cls: str | None) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef):
                self._body(node.body, env, f"{prefix}{node.name}.", node.name)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._function(node, env, f"{prefix}{node.name}", cls)

    def _function(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        outer: set[str],
        qualname: str,
        cls: str | None,
    ) -> None:
        env = set(outer) | self.parameter_taint.get(node.name, set())
        arguments = node.args
        parameters = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
        parameters += [item for item in (arguments.vararg, arguments.kwarg) if item is not None]
        for parameter in parameters:
            text = "" if parameter.annotation is None else ast.unparse(parameter.annotation)
            if CARRIER.search(text) or (parameter.arg == "self" and cls in CARRIER_CLASSES):
                env.add(parameter.arg)
            else:
                if parameter.arg not in self.parameter_taint.get(node.name, set()):
                    env.discard(parameter.arg)
        if qualname == "CorrectionPipeline._use":
            self._accessor(node)
            return
        own = list(self._own(node))
        changed = True
        while changed:
            changed = False
            for item in own:
                for target, value in self._bindings(item):
                    if self.tainted(value, env) and not _names(target) <= env:
                        env |= _names(target)
                        changed = True
        for statement in node.body:
            self._visit(statement, env, qualname, cls)
        for item in own:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._function(item, env, f"{qualname}.{item.name}", cls)

    @staticmethod
    def _own(node: ast.AST) -> Iterator[ast.AST]:
        """Nodes of a function body, stopping at (and yielding) nested definitions."""

        stack = list(ast.iter_child_nodes(node))
        while stack:
            item = stack.pop()
            yield item
            if not isinstance(item, _DEFINITIONS):
                stack.extend(ast.iter_child_nodes(item))

    @staticmethod
    def _bindings(node: ast.AST) -> Iterator[tuple[ast.AST, ast.AST | None]]:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                yield target, node.value
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
            yield node.target, node.value
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            yield node.target, node.iter
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if item.optional_vars is not None:
                    yield item.optional_vars, item.context_expr

    def _accessor(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        """``_use`` hands the private authority to the store's dispatch and nothing else."""

        self.accessors += 1
        calls = [item for item in ast.walk(node) if isinstance(item, ast.Call)]
        dispatch = [
            item
            for item in calls
            if isinstance(item.func, ast.Name) and item.func.id == "dispatch_auto_reference_use"
        ]
        if (
            len(calls) != 3  # subject validation, dispatch and its bool argument
            or len(dispatch) != 1
            or [ast.unparse(item) for item in dispatch[0].args[:3]]
            != [
                "work._auto_reference_use",
                "bool(work.auto_reference_assignments)",
                "consumer",
            ]
        ):
            self.violations.append("CorrectionPipeline._use: the accessor changed shape")

    def tainted(self, node: ast.AST | None, env: set[str]) -> bool:
        if node is None:
            return False
        if isinstance(node, ast.Name):
            return node.id in env
        if isinstance(node, ast.Attribute):
            return node.attr not in BYTE_FREE_ATTRIBUTES and self.tainted(node.value, env)
        if isinstance(node, (ast.Subscript, ast.Starred, ast.Await, ast.NamedExpr)):
            return self.tainted(node.value, env)
        if isinstance(node, ast.Call):
            return self._call_result(node, env)
        if isinstance(node, (ast.Constant, ast.Compare)):
            return False
        if isinstance(node, ast.UnaryOp):
            return not isinstance(node.op, ast.Not) and self.tainted(node.operand, env)
        if isinstance(node, ast.IfExp):
            return self.tainted(node.body, env) or self.tainted(node.orelse, env)
        if isinstance(node, ast.Lambda):
            return self.tainted(node.body, env)
        if isinstance(node, _COMPREHENSIONS):
            inner = set(env)
            for generator in node.generators:
                if self.tainted(generator.iter, inner):
                    inner |= _names(generator.target)
            parts = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
            return any(self.tainted(part, inner) for part in parts)
        return any(
            self.tainted(child, env)
            for child in ast.iter_child_nodes(node)
            if isinstance(child, ast.expr)
        )

    def _arguments(self, call: ast.Call, env: set[str]) -> bool:
        return any(self.tainted(item, env) for item in call.args) or any(
            self.tainted(item.value, env) for item in call.keywords
        )

    def _call_result(self, call: ast.Call, env: set[str]) -> bool:
        func = call.func
        if isinstance(func, ast.Attribute) and _is_self(func.value):
            if func.attr == "_use" and len(call.args) >= 2:
                return CARRIER.search(_consumer_return(call.args[1])) is not None
            if any(func.attr in names for names in self.methods.values()):
                return (
                    func.attr in self.return_taint
                    or CARRIER.search(self.returns.get(func.attr, "EditRequest")) is not None
                )
            return self._arguments(call, env)
        if isinstance(func, ast.Name):
            if func.id in self.returns:
                return (
                    func.id in self.return_taint
                    or CARRIER.search(self.returns[func.id]) is not None
                )
            if func.id in PURE_BUILTINS:
                return PURE_BUILTINS[func.id] and self._arguments(call, env)
            return self._arguments(call, env)
        if isinstance(func, ast.Attribute) and self.tainted(func.value, env):
            return True
        return self._arguments(call, env)

    def _visit(self, node: ast.AST, env: set[str], qualname: str, cls: str | None) -> None:
        if isinstance(node, _DEFINITIONS):
            return
        if isinstance(node, _COMPREHENSIONS):
            inner = set(env)
            for generator in node.generators:
                self._visit(generator.iter, inner, qualname, cls)
                if self.tainted(generator.iter, inner):
                    inner |= _names(generator.target)
                for condition in generator.ifs:
                    self._visit(condition, inner, qualname, cls)
            parts = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
            for part in parts:
                self._visit(part, inner, qualname, cls)
            return
        if isinstance(node, ast.Call):
            self._check_call(node, env, qualname, cls)
        if isinstance(node, ast.Assign) and self.tainted(node.value, env):
            for target in node.targets:
                if isinstance(target, (ast.Attribute, ast.Subscript)):
                    self.violations.append(
                        f"{qualname}: stores a reference carrier in {ast.unparse(target)}"
                    )
        if isinstance(node, ast.Attribute) and node.attr == "_auto_reference_use":
            self.violations.append(f"{qualname}: reads _auto_reference_use outside _use")
        if isinstance(node, ast.Attribute) and node.attr == "data" and self.tainted(node, env):
            self.violations.append(f"{qualname}: reads reference-derived bytes outside _use")
        for child in ast.iter_child_nodes(node):
            self._visit(child, env, qualname, cls)

    def _check_call(self, call: ast.Call, env: set[str], qualname: str, cls: str | None) -> None:
        func = call.func
        carried = self._arguments(call, env)
        if isinstance(func, ast.Attribute) and _is_self(func.value):
            if func.attr == "_use":
                if len(call.args) < 2 or ast.unparse(call.args[0]) != "work":
                    self.violations.append(f"{qualname}: _use needs the input and a consumer")
                return
            if func.attr in CONSUMER_ATTRIBUTES:
                self.violations.append(f"{qualname}: calls self.{func.attr} outside _use")
            elif func.attr not in self.methods.get(cls or "", set()) and carried:
                self.violations.append(f"{qualname}: self.{func.attr} gets a reference carrier")
            return
        if isinstance(func, ast.Name):
            internal = func.id in self.returns or func.id in PURE_BUILTINS
            # Validated result constructors contain candidate bytes and descriptors,
            # never reference carriers. Only these two pinned metadata-copy sites may
            # rebuild one; their executable bodies are in the package registry too.
            if qualname in {"_with_sent_references", "_with_sent_resize"} and func.id in {
                "CorrectionPipelineResult",
                "getattr",
            }:
                return
            if not internal and func.id not in DESCRIPTOR_ONLY and carried:
                self.violations.append(f"{qualname}: {func.id} gets a reference carrier")
            return
        if isinstance(func, ast.Attribute) and self.tainted(func.value, env):
            if func.attr not in COPY_METHODS:
                self.violations.append(f"{qualname}: calls {func.attr} on a reference carrier")
            return
        if carried:
            self.violations.append(f"{qualname}: {ast.unparse(func)} gets a reference carrier")


def _pipeline_tree() -> ast.Module:
    return ast.parse(Path(pipeline_module.__file__).read_text(encoding="utf-8"))


def _scan(tree: ast.Module) -> TaintScan:
    return TaintScan(ast.fix_missing_locations(tree))


def test_every_reference_read_in_the_pipeline_goes_through_the_accessor() -> None:
    scan = _scan(_pipeline_tree())
    assert scan.accessors == 1
    assert scan.violations == []


def test_constructor_dependencies_are_classified() -> None:
    parameters = inspect.signature(CorrectionPipeline.__init__).parameters
    assert set(parameters) - {"self"} == set(CONSTRUCTOR_REGISTRY)
    init = next(
        node
        for node in ast.walk(_pipeline_tree())
        if isinstance(node, ast.FunctionDef)
        and node.name == "__init__"
        and node.args.kwonlyargs
        and node.args.kwonlyargs[0].arg == "editor"
    )
    stored = {
        target.attr
        for node in ast.walk(init)
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Attribute) and _is_self(target.value)
    }
    assert stored == {attribute for attribute, _ in CONSTRUCTOR_REGISTRY.values()}
    for name, (attribute, kind) in CONSTRUCTOR_REGISTRY.items():
        if kind == "consumer":
            assert CONSUMER_PROTOCOLS[attribute].__name__ in str(parameters[name].annotation)


def test_every_imported_reader_of_a_reference_carrier_is_classified() -> None:
    found = {
        name: value
        for name, value in vars(pipeline_module).items()
        if inspect.isfunction(value)
        and value.__module__ != pipeline_module.__name__
        and any(
            CARRIER.search(str(item.annotation))
            for item in inspect.signature(value).parameters.values()
        )
    }
    assert set(found) == set(IMPORTED_REQUEST_READERS)
    for name in DESCRIPTOR_ONLY:
        # A descriptor-only reader never touches image bytes.
        tree = ast.parse(textwrap.dedent(inspect.getsource(found[name])))
        assert not any(
            isinstance(node, ast.Attribute) and node.attr == "data" for node in ast.walk(tree)
        ), name


class _Unguard(ast.NodeTransformer):
    """Turn ``self._use(work, consumer, *rest)`` back into a direct ``consumer(*rest)``."""

    def __init__(self, consumer: str) -> None:
        self.consumer = consumer
        self.count = 0

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and func.attr == "_use"
            and len(node.args) >= 2
            and ast.unparse(node.args[1]) == self.consumer
        ):
            self.count += 1
            return ast.Call(func=node.args[1], args=node.args[2:], keywords=node.keywords)
        return node


@pytest.mark.parametrize(
    ("consumer", "sites"),
    [
        ("self._visual_verifier", 2),  # the R3-SOL-F1 instance: ordinary and composite
        ("self._technical_verifier", 3),  # raw, transformed raw and the composite final
        ("self._editor", 1),
        ("self._compiler", 1),
        ("self._preflight", 1),
        ("plan_sent_edit", 1),
        ("cap_request_references", 1),
    ],
)
def test_the_scan_reports_each_unguarded_consumer(consumer: str, sites: int) -> None:
    transform = _Unguard(consumer)
    scan = _scan(transform.visit(_pipeline_tree()))
    assert transform.count == sites
    assert len(
        [
            item
            for item in scan.violations
            if consumer.removeprefix("self.") in item.split(": ", 1)[-1]
        ]
    ) == (sites), scan.violations


@pytest.mark.parametrize(
    ("function", "statement"),
    [
        ("_run_edit", "hashlib.sha256(edit_request.references[0].image.data)"),
        ("_run_edit", "self._audit_log(request)"),
        ("_run_sent", "self._last = sent"),
        ("run", "authority = work._auto_reference_use"),
        ("_cap_references", "request.references[0].image.data.hex()"),
        ("_exceeds_resolution", "print([item.image for item in request.references])"),
    ],
)
def test_the_scan_reports_a_new_unguarded_read(function: str, statement: str) -> None:
    tree = _pipeline_tree()
    target = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == function
    )
    target.body.insert(0, ast.parse(statement).body[0])
    assert _scan(tree).violations


def test_identity_bytes_reach_the_judge_only_through_the_accessor() -> None:
    source = Path(execution_module.__file__)
    tree = ast.parse(source.read_text(encoding="utf-8"))
    dispatches = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "dispatch_auto_reference_use"
    ]
    assert len(dispatches) == 1
    dispatch = dispatches[0]
    readers = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Name)
        and node.id == "finalize_result"
        and isinstance(node.ctx, ast.Load)
    ]
    # The identity reader is referenced once: as the dispatched consumer.
    assert readers == [dispatch.args[2]]
    guarded = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "guarded_judge"
    )
    raw_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "judge"
    ]
    assert raw_calls and all(any(call is item for item in ast.walk(guarded)) for call in raw_calls)
    wrapped = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Name)
        and node.id == "guarded_judge"
        and isinstance(node.ctx, ast.Load)
    ]
    assert wrapped and all(any(item is node for item in ast.walk(dispatch)) for node in wrapped)
    # No other module runs the identity judgement or the identity reader directly.
    src = Path(pipeline_module.__file__).parent
    for path in sorted(src.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if path.name not in {"auto_reference_audit.py", "auto_references.py"}:
            assert "run_identity_judgement" not in text, path.name
        if path.name not in {"auto_references.py", "auto_reference_execution.py"}:
            assert not re.search(r"\bfinalize_result\b", text), path.name
    # Each route hands its raw judge only to the guarded seam.
    for name in ("gemini_correction_route.py", "openai_images_correction_route.py"):
        route = ast.parse((src / name).read_text(encoding="utf-8"))
        seams = [
            keyword.value
            for node in ast.walk(route)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "finalize_auto_reference_result"
            for keyword in node.keywords
            if keyword.arg == "judge"
        ]
        judges = [
            node
            for node in ast.walk(route)
            if isinstance(node, ast.Attribute) and node.attr == "complete_inline"
        ]
        assert (
            len(seams) == 1
            and judges
            and all(
                any(any(item is node for item in ast.walk(seam)) for seam in seams)
                for node in judges
            )
        ), name


# Route-level registry: the modules around the pipeline. Automatic reference bytes enter
# an attempt only through these calls, each from exactly the listed (module, scope).
ENTRY_CALLS: dict[str, set[tuple[str, str]]] = {
    "auto_reference_material": {
        ("auto_reference_execution.py", "prepare_auto_reference_support"),
        ("reviewed_authorizations.py", "ReviewedExecutionRegistry.auto_reference_use"),
    },
    "prepare_auto_reference_support": {
        ("gemini_correction_route.py", "GeminiCorrectionRouteExecutor.execute"),
        ("openai_images_correction_route.py", "OpenAIImagesCorrectionRouteExecutor.execute"),
    },
    # Minted only by the registry; the store lease is entered only by ``dispatch``.
    "AutoReferenceUse": {
        ("reviewed_authorizations.py", "ReviewedExecutionRegistry.auto_reference_use"),
    },
    "auto_reference_use": {
        ("auto_reference_execution.py", "prepare_auto_reference_support"),
        ("reviewed_authorizations.py", "ReviewedExecutionRegistry._dispatch_auto_reference_grant"),
    },
}
ROUTE_LEVEL_MODULES = (
    "auto_reference_execution.py",
    "candidate_coordinator.py",
    "correction_composition.py",
    "correction_jobs_api.py",
    "correction_runtime.py",
    "gemini_correction_route.py",
    "openai_images_correction_route.py",
)
# Every read of a reference container or of the pipeline's edit request in those modules
# (outside the taint-scanned pipeline), with its count. A new read fails until classified.
ROUTE_LEVEL_SITES: dict[tuple[str, str, str], int] = {
    # Configuration blocks and durable bundle identity (digest and expiry), never bytes.
    ("auto_reference_execution.py", "prepare_auto_reference_support", "correction.references"): 1,
    ("auto_reference_execution.py", "finalize_auto_reference_result", "correction.references"): 1,
    ("correction_jobs_api.py", "correction_jobs_app_from_runtime", "correction.references"): 1,
    (
        "gemini_correction_route.py",
        "GeminiCorrectionRouteExecutor._revalidate",
        "correction.references",
    ): 2,
    (
        "gemini_correction_route.py",
        "GeminiCorrectionRouteExecutor._revalidate",
        "assets.references",
    ): 1,
    (
        "openai_images_correction_route.py",
        "OpenAIImagesCorrectionRouteExecutor._revalidate",
        "correction.references",
    ): 2,
    (
        "openai_images_correction_route.py",
        "OpenAIImagesCorrectionRouteExecutor._revalidate",
        "assets.references",
    ): 1,
    (
        "correction_runtime.py",
        "DurableCorrectionRuntime.recover_submission",
        "assets.references",
    ): 1,
    (
        "correction_runtime.py",
        "DurableCorrectionRuntime._require_fork_binding",
        "assets.references",
    ): 2,
    # Preparation joins the allocated images to the reviewed support evidence before any
    # dispatch; finalization only tests whether references are carried (``bool``).
    (
        "auto_reference_execution.py",
        "prepare_auto_reference_support",
        "evidence.reference_images",
    ): 2,
    ("auto_reference_execution.py", "prepare_auto_reference_support", "prepared.images"): 1,
    ("auto_reference_execution.py", "finalize_auto_reference_result", "prepared.images"): 1,
    ("auto_reference_execution.py", "finalize_auto_reference_result", "prepared.identity_items"): 1,
    # Byte-free uses of the assembled request (None checks, mask guide, ``model_copy``).
    ("gemini_correction_route.py", "GeminiCorrectionRouteExecutor.execute", "work.edit_request"): 4,
    ("correction_composition.py", "ReviewedCorrectionComposer.compose", "work.edit_request"): 1,
    # Inside the editor consumer, which only the pipeline's dispatch calls (handoffs below).
    (
        "openai_images_correction_route.py",
        "OpenAIImagesCorrectionRouteExecutor.execute.edit",
        "request.references",
    ): 1,
}
ROUTE_LEVEL_ATTRIBUTES = frozenset(
    {"references", "reference_images", "images", "identity_items", "edit_request"}
)
# Consumers built outside the pipeline reach the reference bytes only once the pipeline
# dispatches them: each may be referenced only in the listed positions.
CONSUMER_HANDOFFS: dict[tuple[str, str], set[str]] = {
    ("gemini_correction_route.py", "edit"): {"CorrectionEditorRoute(editor=)"},
    ("gemini_correction_route.py", "visual"): {
        "CorrectionEditorRoute(visual_verifier=)",
        ".close",
        ".complete_inline",
        "compare",
    },
    ("openai_images_correction_route.py", "edit"): {"CorrectionEditorRoute(editor=)"},
    ("openai_images_correction_route.py", "visual"): {
        "CorrectionEditorRoute(visual_verifier=)",
        ".close",
        ".complete_inline",
    },
    ("openai_images_correction_route.py", "self._compile_instruction"): {
        "CorrectionEditorRoute(compiler=)"
    },
    ("openai_images_correction_route.py", "self._run_call"): {
        "call in OpenAIImagesCorrectionRouteExecutor.execute.edit"
    },
    ("correction_composition.py", "editor_with_exact_placement_support"): {
        "CorrectionPipeline(editor=)"
    },
    ("correction_composition.py", "route.editor"): {
        "call in ReviewedCorrectionComposer.compose.editor_with_exact_placement_support"
    },
    ("correction_composition.py", "route.compiler"): {"CorrectionPipeline(compiler=)"},
    ("correction_composition.py", "route.visual_verifier"): {
        "CorrectionPipeline(visual_verifier=)"
    },
    # The composer's alias of the assembled request: None and identity comparisons only.
    ("correction_composition.py", "edit_request"): {"compare", ".capabilities"},
}
# A byte-free use of the assembled request: a None check, a mask field or a copy.
EDIT_REQUEST_USES = frozenset({"compare", ".region_guide", ".model_copy"})
# The one alias of the assembled request, whose uses are pinned in CONSUMER_HANDOFFS.
EDIT_REQUEST_ALIASES = {("correction_composition.py", "ReviewedCorrectionComposer.compose")}


@dataclass
class _Located:
    scope: str
    node: ast.AST
    parent: ast.AST
    grandparent: ast.AST | None


def _located(tree: ast.Module) -> Iterator[_Located]:
    """Every node with its enclosing qualified scope, parent and grandparent."""

    def walk(node: ast.AST, scope: str, parent: ast.AST | None) -> Iterator[_Located]:
        for child in ast.iter_child_nodes(node):
            yield _Located(scope, child, node, parent)
            inner = scope
            if isinstance(child, _DEFINITIONS):
                inner = f"{scope}.{child.name}" if scope else child.name
            yield from walk(child, inner, node)

    yield from walk(tree, "", None)


def _context(item: _Located) -> str:
    parent = item.parent
    if isinstance(parent, ast.keyword) and isinstance(item.grandparent, ast.Call):
        return f"{ast.unparse(item.grandparent.func)}({parent.arg}=)"
    if isinstance(parent, ast.Call) and parent.func is item.node:
        return f"call in {item.scope}"
    if isinstance(parent, ast.Attribute):
        return f".{parent.attr}"
    if isinstance(parent, ast.Compare):
        return "compare"
    return type(parent).__name__


def _module_tree(name: str) -> ast.Module:
    src = Path(pipeline_module.__file__).parent
    return ast.parse((src / name).read_text(encoding="utf-8"))


def test_automatic_references_enter_only_through_the_registered_calls() -> None:
    src = Path(pipeline_module.__file__).parent
    found: dict[str, set[tuple[str, str]]] = {name: set() for name in ENTRY_CALLS}
    for path in sorted(src.glob("*.py")):
        for item in _located(_module_tree(path.name)):
            node = item.node
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name in found:
                found[name].add((path.name, item.scope))
    assert found == ENTRY_CALLS


def test_route_level_reference_reads_are_enumerated() -> None:
    sites: dict[tuple[str, str, str], int] = {}
    for module in ROUTE_LEVEL_MODULES:
        for item in _located(_module_tree(module)):
            node = item.node
            if isinstance(node, ast.Attribute) and node.attr in ROUTE_LEVEL_ATTRIBUTES:
                key = (module, item.scope, ast.unparse(node))
                sites[key] = sites.get(key, 0) + 1
                if node.attr == "edit_request":
                    context = _context(item)
                    aliased = context == "Assign" and (module, item.scope) in EDIT_REQUEST_ALIASES
                    assert aliased or context in EDIT_REQUEST_USES, key
    assert sites == ROUTE_LEVEL_SITES


def test_route_consumers_are_handed_only_to_the_pipeline() -> None:
    found: dict[tuple[str, str], set[str]] = {key: set() for key in CONSUMER_HANDOFFS}
    for module in {module for module, _ in CONSUMER_HANDOFFS}:
        for item in _located(_module_tree(module)):
            node = item.node
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                text = node.id
            elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                text = ast.unparse(node)
            else:
                continue
            if (module, text) in found:
                found[(module, text)].add(_context(item))
    assert found == CONSUMER_HANDOFFS


@pytest.mark.parametrize(
    ("module", "function", "statement"),
    [
        (
            "gemini_correction_route.py",
            "execute",
            "leak = work.edit_request.references",
        ),
        (
            "openai_images_correction_route.py",
            "execute",
            "edit(request, instruction)",
        ),
        (
            "correction_composition.py",
            "compose",
            "route.editor(edit_request, None)",
        ),
        (
            "auto_reference_execution.py",
            "finalize_auto_reference_result",
            "leak = prepared.images['x'].data",
        ),
    ],
)
def test_the_route_registry_reports_a_new_reader(
    module: str, function: str, statement: str
) -> None:
    tree = _module_tree(module)
    target = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function
    )
    target.body.append(ast.parse(statement).body[0])
    sites: dict[tuple[str, str, str], int] = {}
    handoffs: set[str] = set()
    for item in _located(tree):
        node = item.node
        if isinstance(node, ast.Attribute) and node.attr in ROUTE_LEVEL_ATTRIBUTES:
            key = (module, item.scope, ast.unparse(node))
            sites[key] = sites.get(key, 0) + 1
        if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
            text = node.id if isinstance(node, ast.Name) else ast.unparse(node)
            if (module, text) in CONSUMER_HANDOFFS:
                handoffs.add(f"{text}: {_context(item)}")
    expected_sites = {key: count for key, count in ROUTE_LEVEL_SITES.items() if key[0] == module}
    expected_handoffs = {
        f"{text}: {context}"
        for (owner, text), contexts in CONSUMER_HANDOFFS.items()
        if owner == module
        for context in contexts
    }
    assert sites != expected_sites or handoffs != expected_handoffs


# Runtime harness: a real store, registry, allocation, assembly and pipeline.

MASK_BOX = (1, 1, 5, 6)
SELECTORS = ("owner", "record_ids", "rights_policy_ids", "blob_ids")
OPERATIONS = (EditOperationKind.ADD, EditOperationKind.REPLACE)
# Every consumer of the automatic reference bytes, in dispatch order.
ORDINARY = ("preflight", "cap", "compiler", "editor", "technical", "visual", "identity")
COMPOSITE = (
    "preflight",
    "plan",
    "cap",
    "compiler",
    "editor",
    "technical",
    "technical_final",
    "visual",
    "identity",
)
STAGES = {
    "preflight": PipelineStage.PREFLIGHT,
    "plan": PipelineStage.PREFLIGHT,
    "cap": PipelineStage.PREFLIGHT,
    "compiler": PipelineStage.COMPILE,
    "editor": PipelineStage.EDIT,
    "technical": PipelineStage.TECHNICAL_VERIFY,
    "technical_final": PipelineStage.TECHNICAL_VERIFY,
    "visual": PipelineStage.VISUAL_VERIFY,
}
# A cap far above the 4x4 labelled references: the cap reader runs and resizes nothing.
REFERENCE_CAP = ReferenceCap(
    max_pixels=1024, size_multiple=1, max_decode_pixels=4096, max_aspect_error=0.05
)


def lease_held(store: CorrectionJobStore) -> bool:
    """Observe the job's use lease from a separate open, as a concurrent purge would."""

    try:
        with store._auto_reference_lease("job-1"):
            return False
    except AutoReferencePurgeError:
        return True


@dataclass
class Recorder:
    """Wraps every consumer; optionally revokes inside one, or after one at a stage boundary."""

    store: CorrectionJobStore
    revoke: Callable[[], None]
    during: str | None = None
    after: str | None = None
    entered: list[str] = field(default_factory=list)
    revoked: bool = False
    pending: bool = False

    def wrap(self, stage: str, consumer: Callable[..., Any]) -> Callable[..., Any]:
        def call(*args: Any, **kwargs: Any) -> Any:
            # The invariant itself: bytes reach a consumer only before revocation and
            # only while the job's use lease is held.
            assert self.store.auto_reference_purge_state("job-1") == "none", stage
            assert lease_held(self.store), stage
            self.entered.append(stage)
            if self.during == stage and not self.revoked:
                with pytest.raises(AutoReferencePurgeError, match="active"):
                    self.revoke()
                assert self.store.auto_reference_purge_state("job-1") == "started"
                self.revoked = True
            try:
                return consumer(*args, **kwargs)
            finally:
                if self.after == stage:
                    self.pending = True

        return call

    def control(self) -> bool:
        """The pipeline's cancellation predicate, used as a lease-free stage boundary."""

        if self.pending and not lease_held(self.store):
            self.pending = False
            self.revoke()
            assert self.store.auto_reference_purge_state("job-1") == "completed"
            self.revoked = True
        return False


@dataclass
class Attempt:
    stored: Stored
    support: Any
    prepared: Any
    work: CorrectionPipelineInput
    composite: bool

    @property
    def order(self) -> tuple[str, ...]:
        return COMPOSITE if self.composite else ORDINARY


def attempt_for(root: Path, operation: EditOperationKind, *, composite: bool) -> Attempt:
    executor = SamExecutor((_mask(MASK_BOX),))
    support = _support(operation)
    if operation is EditOperationKind.REPLACE:
        support = _approved(support, executor)
    verdict = "mismatch" if operation is EditOperationKind.REPLACE else "absent"
    stored = Stored(root, support, verdict=verdict)
    routed, prepared = _prepare(stored, support, _resolved())
    work = assemble_correction_pipeline_input(
        routed,
        sam_executor=executor,
        preservation_strategy=_strategy() if composite else NATIVE_ONLY_PRESERVATION,
    )
    assert work.support_status.value == "ready", work.support_reason_code
    assert work.auto_reference_assignments and prepared.use is not None
    return Attempt(stored, routed, prepared, work, composite)


def bound_technical(request: Any, result: Any, **_kwargs: Any) -> Any:
    """Labelled double: a passing technical report bound to this source and candidate."""

    assert result.candidate is not None
    return technical_report().model_copy(
        update={
            "source_sha256": request.source.descriptor.sha256,
            "candidate_sha256": result.candidate.descriptor.sha256,
        }
    )


@contextmanager
def library_readers(recorder: Recorder) -> Iterator[None]:
    with ExitStack() as stack:
        for name, stage in (("plan_sent_edit", "plan"), ("cap_request_references", "cap")):
            original = getattr(pipeline_module, name)
            stack.enter_context(
                mock.patch.object(pipeline_module, name, recorder.wrap(stage, original))
            )
        yield


def run_attempt(
    attempt: Attempt, recorder: Recorder
) -> tuple[CorrectionPipelineResult, CorrectionPipelineResult | AutoReferenceRevokedError]:
    strategy = _strategy() if attempt.composite else NATIVE_ONLY_PRESERVATION
    technical = PipelineTechnicalVerifier(_profile(strategy)) if attempt.composite else None
    editor = Editor()

    def technical_stage(*args: Any, **kwargs: Any) -> Any:
        stage = "technical_final" if kwargs.get("final_candidate") is not None else "technical"
        verifier = bound_technical if technical is None else technical
        return recorder.wrap(stage, verifier)(*args, **kwargs)

    pipeline = CorrectionPipeline(
        auto_reference_store=attempt.stored.store,
        editor=recorder.wrap("editor", lambda request, _instruction: editor(request)),
        technical_verifier=technical_stage,
        visual_verifier=recorder.wrap("visual", Visual(attempt.work)),
        preservation=strategy,
        capability_preflight=recorder.wrap("preflight", route_capability_preflight(None)),
        compiler=recorder.wrap("compiler", compile_edit_instruction),
        cancel_requested=recorder.control,
        reference_cap=REFERENCE_CAP,
    )
    with library_readers(recorder):
        result = pipeline.run(attempt.work)
    # The lease-free gap between the pipeline and the identity dispatch.
    recorder.control()
    try:
        final = finalize_auto_reference_result(
            result,
            attempt.prepared,
            registry=attempt.stored.registry,
            authorization=attempt.stored.authorization,
            resolved=_resolved(),
            support=attempt.support,
            judge=recorder.wrap("identity", ScriptedJudge(default="match")),
            owner_run_id="job-1.auto-reference-identity",
            deadline_monotonic=float("inf"),
        )
    except AutoReferenceRevokedError as error:
        return result, error
    return result, final


def check_revoked_attempt(
    attempt: Attempt,
    recorder: Recorder,
    result: CorrectionPipelineResult,
    final: CorrectionPipelineResult | AutoReferenceRevokedError,
) -> None:
    assert recorder.revoked
    if recorder.during is not None:
        # Nothing was dispatched after the consumer that was active at revocation.
        assert recorder.entered[-1] == recorder.during
        stop = recorder.during
    else:
        stop = next(stage for stage in attempt.order if stage not in recorder.entered)
    if stop in STAGES:
        assert result.status is PipelineStatus.FAILED
        assert result.reason_codes == (AUTO_REFERENCE_AUTHORITY_REVOKED,)
        assert result.terminal_stage is STAGES[stop]
        # The invalidated stage left no candidate, report or composite behind.
        assert result.editor_result is None and result.technical_report is None
        assert result.visual_report is None and result.composite is None
    else:
        # Every pipeline consumer had returned; the identity dispatch is refused instead.
        assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert isinstance(final, AutoReferenceRevokedError)
    store = attempt.stored.store
    if store.auto_reference_purge_state("job-1") == "started":
        # Every lease drained with the attempt, so the refused purge now completes.
        store.purge_auto_reference_images("job-1", reason="rights_revoked")
    assert store.auto_reference_purge_state("job-1") == "completed"
    assert not lease_held(store)


@pytest.mark.parametrize("composite", [False, True], ids=["ordinary", "composite"])
@pytest.mark.parametrize("operation", OPERATIONS, ids=lambda item: item.value)
def test_every_reference_consumer_runs_inside_one_dispatch(
    tmp_path: Path, operation: EditOperationKind, composite: bool
) -> None:
    attempt = attempt_for(tmp_path, operation, composite=composite)
    recorder = Recorder(attempt.stored.store, lambda: None)
    result, final = run_attempt(attempt, recorder)
    assert recorder.entered == list(attempt.order)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert isinstance(final, CorrectionPipelineResult)
    assert final.auto_references is not None and final.auto_references.identity_calls == 1
    assert attempt.stored.store.auto_reference_purge_state("job-1") == "none"
    assert not lease_held(attempt.stored.store)


@pytest.mark.parametrize("composite", [False, True], ids=["ordinary", "composite"])
@pytest.mark.parametrize("timing", ["before_visual", "active_visual"])
@pytest.mark.parametrize("selector", SELECTORS)
@pytest.mark.parametrize("operation", OPERATIONS, ids=lambda item: item.value)
def test_revoked_references_never_reach_visual_verification(
    tmp_path: Path,
    operation: EditOperationKind,
    selector: str,
    timing: str,
    composite: bool,
) -> None:
    """The 16 reproduced R3-SOL-F1 combinations, on the ordinary and composite branches."""

    attempt = attempt_for(tmp_path, operation, composite=composite)
    last_technical = "technical_final" if composite else "technical"
    recorder = Recorder(
        attempt.stored.store,
        lambda: revoke(attempt.stored, selector),
        during="visual" if timing == "active_visual" else None,
        after=last_technical if timing == "before_visual" else None,
    )
    result, final = run_attempt(attempt, recorder)
    assert recorder.entered.count("visual") == (timing == "active_visual")
    assert result.terminal_stage is PipelineStage.VISUAL_VERIFY
    check_revoked_attempt(attempt, recorder, result, final)


def revocation_points(composite: bool) -> list[tuple[str, str]]:
    """Every interleaving point: inside each consumer, or in each lease-free gap."""

    order = COMPOSITE if composite else ORDINARY
    points = [("during", stage) for stage in order]
    return points + [("after", stage) for stage in ("prepare", *order[:-1])]


def run_revocation(
    root: Path,
    operation: EditOperationKind,
    selector: str,
    composite: bool,
    point: tuple[str, str],
) -> None:
    mode, stage = point
    attempt = attempt_for(root, operation, composite=composite)
    recorder = Recorder(
        attempt.stored.store,
        lambda: revoke(attempt.stored, selector),
        during=stage if mode == "during" else None,
        after=stage if mode == "after" else None,
    )
    # A revocation right after preparation lands at the first (PLAN) boundary check.
    recorder.pending = stage == "prepare"
    result, final = run_attempt(attempt, recorder)
    check_revoked_attempt(attempt, recorder, result, final)


EVERY_POINT = [
    (composite, point) for composite in (False, True) for point in revocation_points(composite)
]


@pytest.mark.parametrize(
    ("index", "composite", "point"),
    [(index, *item) for index, item in enumerate(EVERY_POINT)],
    ids=[
        f"{'composite' if composite else 'ordinary'}-{mode}-{stage}"
        for composite, (mode, stage) in EVERY_POINT
    ],
)
def test_every_revocation_point_is_refused(
    tmp_path: Path, index: int, composite: bool, point: tuple[str, str]
) -> None:
    """Deterministic sweep of every point; selectors and operations rotate across it."""

    operation = OPERATIONS[index % len(OPERATIONS)]
    selector = SELECTORS[index % len(SELECTORS)]
    run_revocation(tmp_path, operation, selector, composite, point)


def test_revocation_interleavings_never_dispatch_revoked_bytes(tmp_path: Path) -> None:
    counter = itertools.count()

    @settings(max_examples=24)
    @given(
        operation=st.sampled_from(OPERATIONS),
        selector=st.sampled_from(SELECTORS),
        composite=st.booleans(),
        data=st.data(),
    )
    def check(
        operation: EditOperationKind, selector: str, composite: bool, data: st.DataObject
    ) -> None:
        point = data.draw(st.sampled_from(revocation_points(composite)))
        root = tmp_path / f"example-{next(counter)}"
        run_revocation(root, operation, selector, composite, point)

    check()


def test_dispatch_never_nests_or_waits(tmp_path: Path) -> None:
    support = _support()
    stored = Stored(tmp_path, support)
    _, prepared = _prepare(stored, support, _resolved())
    use = prepared.use
    assert isinstance(use, AutoReferenceUse)

    def outer() -> str:
        with pytest.raises(AutoReferenceUseNestedError):
            use.dispatch(pytest.fail, "a nested dispatch must not run")
        # A second accessor for the job meets the held lease: refused, never blocked.
        material = stored.registry.auto_reference_material(stored.authorization)
        assert material is not None
        other = stored.registry.auto_reference_use(stored.authorization, material)
        assert other is not None and other is not use
        with pytest.raises(AutoReferenceRevokedError, match="unavailable"):
            other.dispatch(pytest.fail, "a second lease must not be taken")
        return "outer"

    assert use.dispatch(outer) == "outer"
    assert use.dispatch(lambda: "released") == "released"
    assert stored.store.auto_reference_purge_state("job-1") == "none"


def test_a_failed_consumer_is_invalidated_by_a_revocation(tmp_path: Path) -> None:
    failure = RuntimeError("test-owned consumer failure")

    def fail() -> None:
        raise failure

    support = _support()
    kept = Stored(tmp_path / "kept", support)
    _, prepared = _prepare(kept, support, _resolved())
    with pytest.raises(RuntimeError) as unchanged:
        prepared.use.dispatch(fail)
    assert unchanged.value is failure

    revoked = Stored(tmp_path / "revoked", support)
    _, prepared = _prepare(revoked, support, _resolved())

    def revoke_then_fail() -> None:
        with pytest.raises(AutoReferencePurgeError, match="active"):
            revoke(revoked)
        raise failure

    with pytest.raises(AutoReferenceRevokedError) as invalidated:
        prepared.use.dispatch(revoke_then_fail)
    assert invalidated.value.__cause__ is failure
    revoked.store.purge_auto_reference_images("job-1", reason="rights_revoked")
    assert revoked.store.auto_reference_purge_state("job-1") == "completed"


def test_identity_split_calls_stop_once_a_revocation_commits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One dispatch covers every split identity call; none follows a committed revocation."""

    from tests.unit.test_auto_references import _passed

    support = _support()
    stored = Stored(tmp_path, support)
    _, prepared = _prepare(stored, support, _resolved())
    sent: list[int] = []

    def judge(**kwargs: Any) -> tuple[str, str]:
        sent.append(len(kwargs["images"]))
        with pytest.raises(AutoReferencePurgeError, match="active"):
            revoke(stored)
        return "{}", hashlib.sha256(b"{}").hexdigest()

    def split_finalize(result: Any, _prepared: Any, *, judge: Any, **_kwargs: Any) -> Any:
        # Labelled double for ``finalize_result``: a judgement split into two calls.
        for _ in range(2):
            judge(
                system_text="system",
                user_text="user",
                images=(),
                owner_run_id="job-1.auto-reference-identity",
                response_schema={},
            )
        return result

    monkeypatch.setattr(execution_module, "finalize_result", split_finalize)
    with pytest.raises(AutoReferenceRevokedError):
        finalize_auto_reference_result(
            _passed(),
            prepared,
            registry=stored.registry,
            authorization=stored.authorization,
            resolved=_resolved(),
            support=support,
            judge=judge,
            owner_run_id="job-1.auto-reference-identity",
            deadline_monotonic=float("inf"),
        )
    assert sent == [0]


def test_lost_authority_ends_the_identity_judgement() -> None:
    from image_correction.auto_reference_audit import run_identity_judgement
    from tests.unit.test_auto_reference_audit import CANDIDATE, _items

    calls: list[str] = []

    def judge(**kwargs: Any) -> tuple[str, str]:
        calls.append(kwargs["user_text"])
        raise AutoReferenceRevokedError("test-owned revocation")

    with pytest.raises(AutoReferenceRevokedError):
        run_identity_judgement(
            judge,
            candidate=CANDIDATE,
            items=_items(2),
            max_references_per_call=1,
            max_extra_calls=1,
            owner_run_id="job-1.identity",
        )
    # A revocation is never one more failed call: the second group is not sent.
    assert len(calls) == 1


def test_the_accessor_refuses_missing_or_foreign_authority(tmp_path: Path) -> None:
    assert dispatch_auto_reference_use(None, False, lambda value: value, "unchanged") == "unchanged"
    with pytest.raises(AutoReferenceRevokedError, match="missing"):
        dispatch_auto_reference_use(None, True, pytest.fail, "must not run")
    with pytest.raises(AutoReferenceRevokedError, match="invalid"):
        dispatch_auto_reference_use(cast(Any, object()), True, pytest.fail, "must not run")
    support = _support()
    with pytest.raises(ValueError, match="use authority is invalid"):
        replace(support, auto_reference_use=cast(Any, lambda: None))
    stored = Stored(tmp_path, support)
    _, prepared = _prepare(stored, support, _resolved())
    use = prepared.use
    assert isinstance(use, AutoReferenceUse)
    with pytest.raises(AutoReferenceRevokedError, match="not registry minted"):
        AutoReferenceUse(stored.registry, _key=object())
    # The Gemini route copies the input with a new request id; the authority follows the
    # copy, and only a rebuild from public fields loses it.
    executor = SamExecutor((_mask(MASK_BOX),))
    replace_support = _approved(_support(EditOperationKind.REPLACE), executor)
    replaced = Stored(tmp_path / "replace", replace_support, verdict="mismatch")
    routed, prepared = _prepare(replaced, replace_support, _resolved())
    work = assemble_correction_pipeline_input(
        routed, sam_executor=executor, preservation_strategy=NATIVE_ONLY_PRESERVATION
    )
    assert work.edit_request is not None
    copied = work.model_copy(
        update={"edit_request": work.edit_request.model_copy(update={"request_id": "other"})}
    )
    assert copied._auto_reference_use is prepared.use
    rebuilt = CorrectionPipelineInput(
        **{name: getattr(work, name) for name in type(work).model_fields}
    )
    assert rebuilt._auto_reference_use is None


@pytest.mark.asyncio
async def test_http_revocation_is_409_while_a_consumer_is_active(tmp_path: Path) -> None:
    import httpx

    from image_correction.correction_jobs_api import create_correction_jobs_app
    from tests.unit.test_correction_jobs_api import api_limits, authorize
    from tests.unit.test_correction_runtime import composed_runtime

    # This legacy helper derives its root from the .tmp/tests/<case> layout.
    runtime_path = tmp_path / ".tmp" / "tests" / "runtime"
    runtime_path.mkdir(parents=True)
    runtime = composed_runtime(runtime_path)
    stored = Stored(tmp_path / "authority", _support())
    _, prepared = _prepare(stored, _support(), _resolved())
    runtime._store = stored.store
    job = stored.store.get_job("job-1")
    assert job is not None
    blob = next(
        a
        for a in stored.store.artifacts_for_job(job.job_id)
        if a.kind.value == "auto_reference_image"
    )
    blob_path = runtime.store.artifact_path(blob.artifact_id)
    use = prepared.use
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda *_: None,
        review_resolver=lambda *_: None,
        review_importer=lambda *_: ("unused", False),
        authorize_request=authorize,
    )
    entered = threading.Event()
    release = threading.Event()

    def consumer() -> str:
        entered.set()
        assert release.wait(15)
        return "returned"

    url = f"/v1/correction/jobs/{job.job_id}/automatic-references/revoke"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(use.dispatch, consumer)
            try:
                assert await asyncio.to_thread(entered.wait, 15)
                busy = await client.post(
                    url, headers={"x-actor": job.actor_id}, json={"expected_etag": job.etag}
                )
                assert busy.status_code == 409
                assert busy.json() == {"error": "auto_reference_revocation_incomplete"}
                assert runtime.store.auto_reference_purge_state(job.job_id) == "started"
                # Reads are refused at once; the bytes stay until the consumer returns.
                assert blob_path.exists()
                with pytest.raises(CorrectionJobStoreError, match="purged"):
                    runtime.store.read_artifact(blob.artifact_id)
            finally:
                release.set()
            with pytest.raises(AutoReferenceRevokedError):
                future.result(timeout=15)
        current = runtime.store.get_job(job.job_id)
        assert current is not None
        drained = await client.post(
            url, headers={"x-actor": job.actor_id}, json={"expected_etag": current.etag}
        )
        assert drained.status_code == 204
    assert runtime.store.auto_reference_purge_state(job.job_id) == "completed"
    assert not blob_path.exists()
