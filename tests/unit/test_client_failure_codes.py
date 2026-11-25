"""The enhancer's client-failure vocabulary is the one export of ``qwen_client`` (T93 4E, E1).

``prompt_enhancement._failure_reason`` used to keep a hand copy of 14 codes; 14 of the 24 codes
``qwen_client`` raises were missing, so those failures were recorded as ``refused_unknown``. The
vocabulary now comes from ``qwen_client.QWEN_CLIENT_FAILURE_CODES``, which an AST test binds to
the module's own raise sites.
"""

from __future__ import annotations

import ast
import hashlib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pytest

from image_correction import image_transfer, prompt_enhancement, qwen_client
from image_correction.prompt_enhancement import _LOCAL_MODEL_FAILURE_REASONS, PromptEnhancer
from image_correction.qwen_client import QWEN_CLIENT_FAILURE_CODES, QwenClientError
from tests.support.ast_bindings import Bindings

SRC = Path(qwen_client.__file__).resolve().parent
_RAISERS = {"QwenClientError", "JsonStructureError"}

# The 14 codes ``qwen_client`` raised that the old hand list did not name.
MISSING_BEFORE = (
    "image_budget_exceeded",
    "image_hash_mismatch",
    "image_manifest_mismatch",
    "image_read_failed",
    "invalid_image_path",
    "invalid_repair_response",
    "repair_prompt_failed",
    "repair_validation_failed",
    "request_budget_mismatch",
    "response_schema_required",
    "response_validation_failed",
    "unrepairable_response",
    "unsupported_finish_state",
    "unsupported_image",
)
# The 10 codes the old list named and ``qwen_client`` raises.
KEPT = (
    "deadline_exceeded",
    "model_mismatch",
    "invalid_completion",
    "truncated_response",
    "evidence_write_failed",
    "response_too_large",
    "invalid_json_structure",
    "service_unavailable",
    "runtime_response_mismatch",
    "unexpected_reasoning_output",
)
# Listed by the old hand copy; no raiser of ``QwenClientError`` in ``src`` emits any of them.
UNRAISED = ("invalid_json", "overloaded", "setup_required", "transport_error")
# Raisers outside ``qwen_client`` and whether their codes can reach the enhancer's
# ``_failure_reason``. The cloud audit and concept clients are separate families: their errors are
# read by the audit and concept stages, never by the prompt enhancer (the reader path wraps a
# client failure in ``ModelTextReadingError`` first).
REACHING_RAISERS = {"qwen_requirement_provider.py", "requirement_runtime.py"}
NOT_REACHING_RAISERS = {"audit_provider_clients.py", "concept_provider_clients.py"}

# SHA-256 of the sorted values of ``_LOCAL_MODEL_FAILURE_REASONS`` (row 88): before decision 707
# (35 values, head 53c88409) and after it (38 values). Decision 707 adds the five model-answer
# codes below and removes the two values no raiser can produce; nothing else moves.
ROW_88_VALUES_SHA256_BEFORE_707 = "e1462c2cef88b4f571f3e887c7374f604407c478b15ab5b70f4b7c6b2b60c1cb"
ROW_88_VALUES_SHA256 = "54ae5b24d0679c11d22778bfbc0eb932f524a09ad025209e4acb92c811a2e432"
MODEL_ANSWER_CODES_707 = (
    "response_validation_failed",
    "unsupported_finish_state",
    "invalid_repair_response",
    "repair_validation_failed",
    "unrepairable_response",
)
DEAD_ROW_88_VALUES_707 = ("refused_transport_error", "refused_invalid_json")


def _callee(node: ast.Call) -> str:
    func = node.func
    return func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")


# The only code expressions a raise site may pass through without a literal, pinned by file and
# expression text with the number of sites: ``qwen_client`` re-raises a failure it caught from
# its own request (``error.code`` twice, ``repair_request_error.code`` once). The re-raised code
# is already one of the file's own literals or an ``image_transfer`` code. Anything else that is
# not a literal, a conditional of literals or a resolvable constant fails the drift test.
ALLOWED_PASSTHROUGHS = {
    ("qwen_client.py", "error.code"): 2,
    ("qwen_client.py", "repair_request_error.code"): 1,
}
JSON_STRUCTURE_DEFAULT = "invalid_json_structure"  # ``JsonStructureError()`` default code


@dataclass(frozen=True)
class RaiseSites:
    """Every code a module raises ``QwenClientError`` (or a subclass) with, by call shape."""

    raisers: int
    literals: frozenset[str]
    resolved: frozenset[str]
    unresolved: tuple[str, ...]


def _proven_statement(bindings: Bindings, node: ast.Name) -> ast.stmt | None:
    """The one module statement the shared binder proves ``node`` takes its value from.

    ``None`` for a refused read (rebound, conditional, deleted, namespace write, ...), a local
    shadow, a parameter, a class-body name or a name nothing binds (fix round 2, A-F3).
    """
    text = bindings.proven_module_binding(node)
    return None if text is None else ast.parse(text).body[0]


def _transfer_module(statement: ast.stmt | None, name: str) -> bool:
    """``statement`` imports ``name`` (no alias) from ``image_correction.image_transfer``."""
    return (
        isinstance(statement, ast.ImportFrom)
        and (statement.module or "").split(".")[-1] == "image_transfer"
        and any(alias.name == name and alias.asname is None for alias in statement.names)
    )


def _resolve(expr: ast.expr, bindings: Bindings, literals: set[str], resolved: set[str]) -> bool:
    """Collect the codes ``expr`` can take; False when any branch has no proven origin."""

    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        literals.add(expr.value)
        return True
    if isinstance(expr, ast.IfExp):
        # Both branches are evaluated (no short circuit): a half-resolved expression fails.
        body = _resolve(expr.body, bindings, literals, resolved)
        orelse = _resolve(expr.orelse, bindings, literals, resolved)
        return body and orelse
    value: object = None
    if isinstance(expr, ast.Name):
        statement = _proven_statement(bindings, expr)
        if isinstance(statement, ast.Assign | ast.AnnAssign):
            targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
            if [ast.unparse(target) for target in targets] == [expr.id] and isinstance(
                statement.value, ast.Constant
            ):
                value = statement.value.value
        elif _transfer_module(statement, expr.id):
            value = getattr(image_transfer, expr.id, None)
    elif isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
        # ``image_transfer.NAME`` only when ``image_transfer`` is the imported module itself.
        statement = _proven_statement(bindings, expr.value)
        if (
            isinstance(statement, ast.ImportFrom)
            and (statement.module or "").split(".")[-1] == "image_correction"
            and any(
                alias.name == expr.value.id == "image_transfer" and alias.asname is None
                for alias in statement.names
            )
        ):
            value = getattr(image_transfer, expr.attr, None)
    if isinstance(value, str):
        resolved.add(value)
        return True
    return False


def _reference_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
        return node.attr
    return None


def _type_use(node: ast.AST, parents: dict[int, ast.AST]) -> bool:
    """A raiser reference that constructs nothing: an annotation, an ``except`` type, an
    ``isinstance``/``issubclass`` argument or a class base (tuples and ``|`` unions included)."""
    child, current = node, parents.get(id(node))
    while current is not None:
        if isinstance(current, ast.arg) and current.annotation is child:
            return True
        if isinstance(current, ast.FunctionDef | ast.AsyncFunctionDef) and current.returns is child:
            return True
        if isinstance(current, ast.AnnAssign) and current.annotation is child:
            return True
        if isinstance(current, ast.stmt | ast.arg):
            break
        child, current = current, parents.get(id(current))
    child, current = node, parents.get(id(node))
    while isinstance(current, ast.Tuple) or (
        isinstance(current, ast.BinOp) and isinstance(current.op, ast.BitOr)
    ):
        child, current = current, parents.get(id(current))
    if isinstance(current, ast.ExceptHandler):
        return current.type is child
    if isinstance(current, ast.Call) and _callee(current) in ("isinstance", "issubclass"):
        return child in current.args[1:]
    return isinstance(current, ast.ClassDef) and child in current.bases


def scan_raise_sites(source: str) -> RaiseSites:
    """Read every raise-call shape: positional or ``code=``, conditionals, names, defaults.

    A code name counts only when the shared binder proves its one module binding; a raiser is
    ``QwenClientError``, ``JsonStructureError``, an import alias or a subclass of one, and any
    other reference to a raiser (an alias, ``partial``, an argument, a return value) is an
    unresolved site, because a call through it is invisible here.
    """

    tree = ast.parse(source)
    bindings = Bindings(tree)
    parents = {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    raisers = set(_RAISERS)
    grown = True
    while grown:
        before = len(raisers)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                raisers |= {a.asname for a in node.names if a.name in raisers and a.asname}
            elif isinstance(node, ast.ClassDef) and any(
                _reference_name(base) in raisers for base in node.bases
            ):
                raisers.add(node.name)
        grown = len(raisers) > before
    literals: set[str] = set()
    resolved: set[str] = set()
    unresolved: list[str] = []
    raise_calls = 0
    for node in ast.walk(tree):
        name = _reference_name(node)
        if name not in raisers:
            continue
        parent = parents.get(id(node))
        if not (isinstance(parent, ast.Call) and parent.func is node):
            if not _type_use(node, parents):
                unresolved.append(f"raiser reference: {ast.unparse(parent or node)}")
            continue
        raise_calls += 1
        keywords = {keyword.arg: keyword.value for keyword in parent.keywords}
        if any(isinstance(arg, ast.Starred) for arg in parent.args) or None in keywords:
            unresolved.append(ast.unparse(parent))  # ``*args`` or ``**kwargs`` hides the code
            continue
        if parent.args:
            expr: ast.expr | None = parent.args[0]
        else:
            expr = keywords.get("code")
        if expr is None:
            if name == "JsonStructureError":
                literals.add(JSON_STRUCTURE_DEFAULT)
            else:
                unresolved.append(ast.unparse(parent))  # no code at all
            continue
        if not _resolve(expr, bindings, literals, resolved):
            unresolved.append(ast.unparse(expr))
    return RaiseSites(
        raise_calls, frozenset(literals), frozenset(resolved), tuple(sorted(unresolved))
    )


def _raise_sites(path: Path) -> RaiseSites:
    return scan_raise_sites(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("code", sorted(QWEN_CLIENT_FAILURE_CODES))
def test_every_exported_client_failure_code_is_a_recognised_client_failure(code: str) -> None:
    reason = PromptEnhancer._failure_reason(QwenClientError(code, "redacted"))
    assert reason == "refused_" + code


@pytest.mark.parametrize("code", sorted(image_transfer.IMAGE_TRANSFER_CODES))
def test_every_image_transfer_code_a_client_passes_through_is_recognised(code: str) -> None:
    assert PromptEnhancer._failure_reason(QwenClientError(code, "redacted")) == "refused_" + code


@pytest.mark.parametrize("code", [*UNRAISED, "audit_cloud_not_allowed", "", "Deadline_Exceeded"])
def test_an_input_the_unknown_tests_use_is_outside_the_export(code: str) -> None:
    assert code not in QWEN_CLIENT_FAILURE_CODES


@pytest.mark.parametrize("code", ["audit_cloud_not_allowed", "", "Deadline_Exceeded", "x" * 300])
def test_a_code_outside_the_vocabulary_stays_unknown(code: str) -> None:
    assert PromptEnhancer._failure_reason(QwenClientError(code, "m")) == "refused_unknown"


def test_a_code_added_to_qwen_client_is_recognised_without_editing_the_enhancer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert PromptEnhancer._failure_reason(QwenClientError("brand_new_code", "m")) == (
        "refused_unknown"
    )
    monkeypatch.setattr(
        qwen_client, "QWEN_CLIENT_FAILURE_CODES", QWEN_CLIENT_FAILURE_CODES | {"brand_new_code"}
    )
    assert PromptEnhancer._failure_reason(QwenClientError("brand_new_code", "m")) == (
        "refused_brand_new_code"
    )


def test_the_enhancer_keeps_no_second_hand_list_of_client_codes() -> None:
    assert not hasattr(prompt_enhancement, "_CLIENT_FAILURE_CODES")
    tree = ast.parse(Path(prompt_enhancement.__file__).read_text(encoding="utf-8"))
    codes = set(QWEN_CLIENT_FAILURE_CODES)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Set, ast.List, ast.Tuple)):
            strings = {e.value for e in node.elts if isinstance(e, ast.Constant)}
            assert len(strings & codes) < 5 or node.lineno in _ROW_88_LINES, node.lineno


def _row_88_lines() -> set[int]:
    tree = ast.parse(Path(prompt_enhancement.__file__).read_text(encoding="utf-8"))
    lines: set[int] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            getattr(t, "id", "") == "_LOCAL_MODEL_FAILURE_REASONS" for t in node.targets
        ):
            lines |= {n.lineno for n in ast.walk(node.value) if hasattr(n, "lineno")}
    return lines


_ROW_88_LINES = _row_88_lines()


QWEN_CLIENT_SOURCE = (SRC / "qwen_client.py").read_text(encoding="utf-8")


def _drift(
    source: str,
    export: frozenset[str] = QWEN_CLIENT_FAILURE_CODES,
    file_name: str = "qwen_client.py",
) -> tuple[set[str], Counter[str]]:
    """Codes raised but not exported (or exported but never raised), and unpinned expressions."""

    sites = scan_raise_sites(source)
    derived = sites.literals | sites.resolved | image_transfer.IMAGE_TRANSFER_CODES
    pinned = Counter(
        {expr: n for (name, expr), n in ALLOWED_PASSTHROUGHS.items() if name == file_name}
    )
    unpinned = (Counter(sites.unresolved) - pinned) + (pinned - Counter(sites.unresolved))
    return set(derived ^ export), unpinned


def test_the_export_is_exactly_the_raise_sites_of_qwen_client_plus_the_transfer_codes() -> None:
    assert _drift(QWEN_CLIENT_SOURCE) == (set(), Counter())
    sites = scan_raise_sites(QWEN_CLIENT_SOURCE)
    # 24 literal codes plus the 6 transfer codes a refused fit passes through.
    assert len(sites.literals) == 24 and len(QWEN_CLIENT_FAILURE_CODES) == 30
    assert sites.resolved <= image_transfer.IMAGE_TRANSFER_CODES


def test_the_three_re_raised_codes_are_pinned_by_expression_and_count() -> None:
    sites = scan_raise_sites(QWEN_CLIENT_SOURCE)

    assert Counter(sites.unresolved) == Counter({"error.code": 2, "repair_request_error.code": 1})
    assert ALLOWED_PASSTHROUGHS == {
        ("qwen_client.py", "error.code"): 2,
        ("qwen_client.py", "repair_request_error.code"): 1,
    }


_EXTRA_SHAPES = {
    "keyword": 'raise QwenClientError(code="zz_new_code", message="m")',
    "keyword_after_message": 'raise QwenClientError(message="m", code="zz_new_code")',
    "conditional_positional": (
        'raise QwenClientError("zz_new_code" if flag else "deadline_exceeded", "m")'
    ),
    "conditional_keyword": (
        'raise QwenClientError(code="deadline_exceeded" if flag else "zz_new_code", message="m")'
    ),
    "json_structure_positional": 'raise JsonStructureError("zz_new_code")',
    "json_structure_keyword": 'raise JsonStructureError(code="zz_new_code")',
    "qualified_transfer_name": (
        "from image_correction import image_transfer\n"
        "raise QwenClientError(image_transfer.IMAGE_TRANSFER_UNFITTABLE, 'm')"
    ),
    "module_constant": 'ZZ = "zz_new_code"\nraise QwenClientError(ZZ, "m")',
    "annotated_constant": 'ZZ: Final = "zz_new_code"\nraise QwenClientError(ZZ, "m")',
}


@pytest.mark.parametrize(
    "shape",
    [
        "keyword",
        "keyword_after_message",
        "conditional_positional",
        "conditional_keyword",
        "json_structure_positional",
        "json_structure_keyword",
        "module_constant",
        "annotated_constant",
    ],
)
def test_an_unexported_code_fails_the_drift_test_in_every_call_shape(shape: str) -> None:
    extra = _EXTRA_SHAPES[shape]

    codes, unpinned = _drift(QWEN_CLIENT_SOURCE + "\n" + extra + "\n")

    assert codes == {"zz_new_code"}
    assert not unpinned


def test_an_exported_transfer_name_adds_no_drift() -> None:
    extra = _EXTRA_SHAPES["qualified_transfer_name"]

    assert _drift(QWEN_CLIENT_SOURCE + "\n" + extra + "\n") == (set(), Counter())


@pytest.mark.parametrize(
    "extra",
    [
        "raise QwenClientError(unknown_name, 'm')",
        "raise QwenClientError(f'{x}_failed', 'm')",
        "raise QwenClientError(other.code, 'm')",
        "raise QwenClientError(*pair)",
        "raise QwenClientError(**fields)",
        "raise QwenClientError(message='no code')",
        "raise QwenClientError('deadline_exceeded' if flag else dynamic, 'm')",
        "raise QwenClientError(error.code + '_x', 'm')",
    ],
)
def test_an_unresolved_code_expression_fails_the_drift_test(extra: str) -> None:
    _codes, unpinned = _drift(QWEN_CLIENT_SOURCE + "\n" + extra + "\n")

    assert unpinned


# Fix round 2 (Codex x-t93r4 A-F3): a code or a raiser whose origin the shared binder cannot prove.
@pytest.mark.parametrize(
    "extra",
    [
        pytest.param(
            'ZZ = "deadline_exceeded"\n\n\ndef shadowed():\n    ZZ = "zz_new_code"\n'
            '    raise QwenClientError(ZZ, "m")\n',
            id="local-shadow-of-a-module-constant",
        ),
        pytest.param(
            'ZZ = "deadline_exceeded"\nZZ = "zz_new_code"\nraise QwenClientError(ZZ, "m")\n',
            id="rebound-module-constant",
        ),
        pytest.param(
            'if flag:\n    ZZ = "zz_new_code"\nelse:\n    ZZ = "deadline_exceeded"\n'
            'raise QwenClientError(ZZ, "m")\n',
            id="conditional-module-constant",
        ),
        pytest.param(
            'ZZ = "deadline_exceeded"\nglobals()["ZZ"] = "zz_new_code"\n'
            'raise QwenClientError(ZZ, "m")\n',
            id="namespace-write-over-a-constant",
        ),
        pytest.param(
            'def parameter(ZZ="zz_new_code"):\n    raise QwenClientError(ZZ, "m")\n',
            id="parameter-code",
        ),
        pytest.param(
            "raise QwenClientError(image_transfer.IMAGE_TRANSFER_UNFITTABLE, 'm')\n",
            id="transfer-module-never-imported",
        ),
        pytest.param(
            "from elsewhere import image_transfer\n"
            "raise QwenClientError(image_transfer.IMAGE_TRANSFER_UNFITTABLE, 'm')\n",
            id="transfer-module-from-another-package",
        ),
        pytest.param(
            'Error = QwenClientError\nraise Error("zz_new_code", "m")\n', id="constructor-alias"
        ),
        pytest.param(
            'import functools\nraise functools.partial(QwenClientError, "zz_new_code")("m")\n',
            id="partial-of-the-raiser",
        ),
        pytest.param('make(QwenClientError, "zz_new_code")\n', id="raiser-passed-as-argument"),
        pytest.param("def factory():\n    return QwenClientError\n", id="raiser-returned"),
    ],
)
def test_a_code_or_raiser_without_a_proven_origin_fails_the_drift_test(extra: str) -> None:
    _codes, unpinned = _drift(QWEN_CLIENT_SOURCE + "\n" + extra)

    assert unpinned, extra


@pytest.mark.parametrize(
    "extra",
    [
        pytest.param(
            "from image_correction.qwen_client import QwenClientError as E\n"
            'raise E("zz_new_code", "m")\n',
            id="import-alias",
        ),
        pytest.param(
            "class LocalError(QwenClientError):\n    pass\n\n\n"
            'raise LocalError("zz_new_code", "m")\n',
            id="subclass",
        ),
        pytest.param(
            'class Deeper(JsonStructureError):\n    pass\n\n\nraise Deeper(code="zz_new_code")\n',
            id="subclass-of-a-subclass",
        ),
    ],
)
def test_a_code_raised_through_an_alias_or_subclass_is_collected(extra: str) -> None:
    codes, unpinned = _drift(QWEN_CLIENT_SOURCE + "\n" + extra)

    assert codes == {"zz_new_code"} and not unpinned


def test_type_uses_of_the_raiser_add_no_site_and_no_drift() -> None:
    extra = (
        "def typed(error: QwenClientError) -> QwenClientError | None:\n"
        "    held: QwenClientError = error\n"
        "    try:\n        pass\n"
        "    except (QwenClientError, ValueError):\n        pass\n"
        "    except QwenClientError | OSError:\n        pass\n"
        "    if isinstance(error, (QwenClientError, OSError)) or issubclass(type(error), "
        "QwenClientError):\n        return held\n"
        "    return None\n"
    )
    before = scan_raise_sites(QWEN_CLIENT_SOURCE)
    after = scan_raise_sites(QWEN_CLIENT_SOURCE + "\n" + extra)

    assert after == before and _drift(QWEN_CLIENT_SOURCE + "\n" + extra) == (set(), Counter())


def test_a_function_reading_the_module_constant_is_resolved_through_the_binder() -> None:
    extra = 'ZZ = "zz_new_code"\n\n\ndef reader():\n    raise QwenClientError(ZZ, "m")\n'

    assert _drift(QWEN_CLIENT_SOURCE + "\n" + extra) == ({"zz_new_code"}, Counter())


def test_a_pinned_passthrough_that_disappears_or_multiplies_fails_the_drift_test() -> None:
    more = "raise QwenClientError(error.code, 'm')"
    fewer = QWEN_CLIENT_SOURCE.replace("repair_request_error.code,", "'deadline_exceeded',", 1)

    assert _drift(QWEN_CLIENT_SOURCE + "\n" + more + "\n")[1]
    assert _drift(fewer)[1]


def test_an_exported_code_that_no_site_raises_fails_the_drift_test() -> None:
    export = QWEN_CLIENT_FAILURE_CODES | {"zz_exported_only"}

    assert _drift(QWEN_CLIENT_SOURCE, export)[0] == {"zz_exported_only"}


def test_a_raised_code_missing_from_the_export_fails_the_drift_test() -> None:
    export = QWEN_CLIENT_FAILURE_CODES - {"unsupported_image"}

    assert _drift(QWEN_CLIENT_SOURCE, export)[0] == {"unsupported_image"}


def test_the_14_missing_codes_the_10_kept_ones_and_the_transfer_codes_are_the_export() -> None:
    assert len(MISSING_BEFORE) == 14 and len(KEPT) == 10
    assert (
        set(MISSING_BEFORE) | set(KEPT) | image_transfer.IMAGE_TRANSFER_CODES
        == QWEN_CLIENT_FAILURE_CODES
    )


def test_every_other_raiser_in_src_is_classified_as_reaching_or_not() -> None:
    seen: dict[str, RaiseSites] = {}
    for path in sorted(SRC.rglob("*.py")):
        if path.name == "qwen_client.py":
            continue
        sites = _raise_sites(path)
        if sites.raisers:
            seen[path.relative_to(SRC).as_posix()] = sites
    # A new raiser fails here until it is classified (fail closed).
    assert set(seen) == REACHING_RAISERS | NOT_REACHING_RAISERS, sorted(seen)
    for name in REACHING_RAISERS:
        # A raiser that reaches the enhancer names every code it raises: no unresolved shape,
        # and each code is in the export.
        assert not seen[name].unresolved, (name, seen[name].unresolved)
        assert seen[name].literals | seen[name].resolved <= QWEN_CLIENT_FAILURE_CODES, name


def test_no_raiser_of_qwen_client_error_emits_the_four_codes_the_old_list_named_alone() -> None:
    emitted: set[str] = set()
    for path in sorted(SRC.rglob("*.py")):
        sites = _raise_sites(path)
        emitted |= sites.literals | sites.resolved
    assert not emitted & set(UNRAISED)
    assert not QWEN_CLIENT_FAILURE_CODES & set(UNRAISED)


@pytest.mark.parametrize("code", UNRAISED)
def test_a_code_no_raiser_emits_is_no_longer_a_recognised_client_failure(code: str) -> None:
    assert PromptEnhancer._failure_reason(QwenClientError(code, "m")) == "refused_unknown"


def _values_digest(values: set[str] | frozenset[str]) -> str:
    return hashlib.sha256("\n".join(sorted(values)).encode()).hexdigest()


def test_row_88_is_the_decision_707_set_and_only_the_model_answer_codes_were_added() -> None:
    assert _values_digest(_LOCAL_MODEL_FAILURE_REASONS) == ROW_88_VALUES_SHA256
    assert len(_LOCAL_MODEL_FAILURE_REASONS) == 38
    added = {"refused_" + code for code in MODEL_ANSWER_CODES_707}
    assert added <= _LOCAL_MODEL_FAILURE_REASONS
    assert not set(DEAD_ROW_88_VALUES_707) & _LOCAL_MODEL_FAILURE_REASONS
    # The delta is exact: undoing it gives the 35 values of the old pin, so nothing else moved.
    before = (_LOCAL_MODEL_FAILURE_REASONS - added) | set(DEAD_ROW_88_VALUES_707)
    assert len(before) == 35 and _values_digest(before) == ROW_88_VALUES_SHA256_BEFORE_707


def test_the_other_newly_recognised_codes_still_do_not_escalate() -> None:
    # Image-transfer and image-budget codes and the setup, identity and evidence codes stay out
    # (decision 456 for the image and budget ones; decision 707 lists only the five answers).
    stay_out = set(MISSING_BEFORE) - set(MODEL_ANSWER_CODES_707)
    stay_out |= set(image_transfer.IMAGE_TRANSFER_CODES)
    stay_out |= {"image_budget_exceeded", "request_budget_mismatch", "model_mismatch"}
    assert {"refused_" + code for code in stay_out}.isdisjoint(_LOCAL_MODEL_FAILURE_REASONS) is True


def test_the_two_removed_values_are_unreachable_from_every_raiser() -> None:
    # ``_failure_reason`` yields ``refused_<code>`` only for a code in the client export, and no
    # exported code spells either removed value; a code outside the export gives refused_unknown.
    produced = {"refused_" + code for code in QWEN_CLIENT_FAILURE_CODES}
    produced |= {"refused_unknown", "invalid_output", "enhancer_failed"}
    assert not set(DEAD_ROW_88_VALUES_707) & produced
    for value in DEAD_ROW_88_VALUES_707:
        code = value.removeprefix("refused_")
        assert PromptEnhancer._failure_reason(QwenClientError(code, "m")) == "refused_unknown"
    # No source file spells either value as a whole string literal (``refused_invalid_json`` is
    # a prefix of the live ``refused_invalid_json_structure``, so match the quoted form).
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for value in DEAD_ROW_88_VALUES_707:
            assert f'"{value}"' not in text and f"'{value}'" not in text, (path.name, value)


def test_every_client_reason_in_row_88_names_an_exported_code() -> None:
    # Derived from the source, no copy: a ``refused_<code>`` value whose code the client no
    # longer exports (the shape of the two values decision 707 removed) fails here.
    client_reasons = {v for v in _LOCAL_MODEL_FAILURE_REASONS if v.startswith("refused_")}
    assert client_reasons
    stale = {
        v for v in client_reasons if v.removeprefix("refused_") not in QWEN_CLIENT_FAILURE_CODES
    }
    assert not stale, sorted(stale)
