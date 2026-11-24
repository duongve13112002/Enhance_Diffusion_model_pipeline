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

# SHA-256 of the sorted values of ``_LOCAL_MODEL_FAILURE_REASONS`` (row 88) at head 53c88409:
# this turn must not add an escalation trigger (user rule, decision 700).
ROW_88_VALUES_SHA256 = "e1462c2cef88b4f571f3e887c7374f604407c478b15ab5b70f4b7c6b2b60c1cb"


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


def _module_strings(tree: ast.Module) -> dict[str, str]:
    """Top-level ``NAME = "text"`` (also annotated) assignments of a module."""

    values: dict[str, str] = {}
    for node in tree.body:
        target: ast.expr | None = None
        value: ast.expr | None = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign):
            target, value = node.target, node.value
        if (
            isinstance(target, ast.Name)
            and isinstance(value, ast.Constant)
            and isinstance(value.value, str)
        ):
            values[target.id] = value.value
    return values


def _resolve(
    expr: ast.expr, constants: dict[str, str], literals: set[str], resolved: set[str]
) -> bool:
    """Collect the codes ``expr`` can take; False when any branch is not resolvable."""

    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        literals.add(expr.value)
        return True
    if isinstance(expr, ast.IfExp):
        # Both branches are evaluated (no short circuit): a half-resolved expression fails.
        body = _resolve(expr.body, constants, literals, resolved)
        orelse = _resolve(expr.orelse, constants, literals, resolved)
        return body and orelse
    name = expr.id if isinstance(expr, ast.Name) else None
    if (
        isinstance(expr, ast.Attribute)
        and isinstance(expr.value, ast.Name)
        and expr.value.id == "image_transfer"
    ):
        name = expr.attr
        constants = {name: getattr(image_transfer, name, None)}  # type: ignore[dict-item]
    if name is not None:
        value = constants.get(name, getattr(image_transfer, name, None))
        if isinstance(value, str):
            resolved.add(value)
            return True
    return False


def scan_raise_sites(source: str) -> RaiseSites:
    """Read every raise-call shape: positional or ``code=``, conditionals, names, defaults."""

    tree = ast.parse(source)
    constants = _module_strings(tree)
    literals: set[str] = set()
    resolved: set[str] = set()
    unresolved: list[str] = []
    raisers = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or _callee(node) not in _RAISERS:
            continue
        raisers += 1
        keywords = {keyword.arg: keyword.value for keyword in node.keywords}
        if any(isinstance(arg, ast.Starred) for arg in node.args) or None in keywords:
            unresolved.append(ast.unparse(node))  # ``*args`` or ``**kwargs`` hides the code
            continue
        if node.args:
            expr: ast.expr | None = node.args[0]
        else:
            expr = keywords.get("code")
        if expr is None:
            if _callee(node) == "JsonStructureError":
                literals.add(JSON_STRUCTURE_DEFAULT)
            else:
                unresolved.append(ast.unparse(node))  # no code at all
            continue
        if not _resolve(expr, constants, literals, resolved):
            unresolved.append(ast.unparse(expr))
    return RaiseSites(raisers, frozenset(literals), frozenset(resolved), tuple(sorted(unresolved)))


def _raise_sites(path: Path) -> RaiseSites:
    return scan_raise_sites(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("code", MISSING_BEFORE)
def test_every_code_the_old_list_missed_is_a_recognised_client_failure(code: str) -> None:
    reason = PromptEnhancer._failure_reason(QwenClientError(code, "redacted"))
    assert reason == "refused_" + code


@pytest.mark.parametrize("code", sorted(image_transfer.IMAGE_TRANSFER_CODES))
def test_every_image_transfer_code_a_client_passes_through_is_recognised(code: str) -> None:
    assert PromptEnhancer._failure_reason(QwenClientError(code, "redacted")) == "refused_" + code


@pytest.mark.parametrize("code", KEPT)
def test_the_codes_the_old_list_named_stay_recognised(code: str) -> None:
    assert PromptEnhancer._failure_reason(QwenClientError(code, "redacted")) == "refused_" + code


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


def test_row_88_is_unchanged_and_no_new_code_escalates() -> None:
    digest = hashlib.sha256("\n".join(sorted(_LOCAL_MODEL_FAILURE_REASONS)).encode()).hexdigest()
    assert digest == ROW_88_VALUES_SHA256 and len(_LOCAL_MODEL_FAILURE_REASONS) == 35
    newly_recognised = {"refused_" + code for code in MISSING_BEFORE}
    newly_recognised |= {"refused_" + code for code in image_transfer.IMAGE_TRANSFER_CODES}
    assert not newly_recognised & _LOCAL_MODEL_FAILURE_REASONS
