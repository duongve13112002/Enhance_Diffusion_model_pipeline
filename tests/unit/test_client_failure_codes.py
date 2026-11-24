"""The enhancer's client-failure vocabulary is the one export of ``qwen_client`` (T93 4E, E1).

``prompt_enhancement._failure_reason`` used to keep a hand copy of 14 codes; 14 of the 24 codes
``qwen_client`` raises were missing, so those failures were recorded as ``refused_unknown``. The
vocabulary now comes from ``qwen_client.QWEN_CLIENT_FAILURE_CODES``, which an AST test binds to
the module's own raise sites.
"""

from __future__ import annotations

import ast
import hashlib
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


def _raise_site_codes(path: Path) -> tuple[set[str], set[str]]:
    """The literal codes and the constant names a file raises ``QwenClientError`` with."""

    literals: set[str] = set()
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call) or _callee(node) not in _RAISERS:
            continue
        first = node.args[0] if node.args else None
        if first is None:
            literals.add("invalid_json_structure")  # ``JsonStructureError()`` default code
        elif isinstance(first, ast.Constant) and isinstance(first.value, str):
            literals.add(first.value)
        elif isinstance(first, ast.Name):
            names.add(first.id)
    return literals, names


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


def test_the_export_is_exactly_the_raise_sites_of_qwen_client_plus_the_transfer_codes() -> None:
    literals, names = _raise_site_codes(SRC / "qwen_client.py")
    constants = {getattr(image_transfer, name) for name in names if name in dir(image_transfer)}
    assert names <= set(dir(image_transfer)), names
    derived = frozenset(literals | constants | image_transfer.IMAGE_TRANSFER_CODES)
    assert derived == QWEN_CLIENT_FAILURE_CODES
    # 24 literal codes plus the 6 transfer codes a refused fit passes through (``error.code``).
    assert len(literals) == 24 and len(QWEN_CLIENT_FAILURE_CODES) == 30


def test_the_14_missing_codes_and_the_10_kept_ones_are_all_exported() -> None:
    assert set(MISSING_BEFORE) | set(KEPT) <= QWEN_CLIENT_FAILURE_CODES
    assert len(MISSING_BEFORE) == 14 and len(KEPT) == 10


def test_every_other_raiser_in_src_is_classified_as_reaching_or_not() -> None:
    seen: dict[str, set[str]] = {}
    for path in sorted(SRC.glob("*.py")):
        if path.name == "qwen_client.py":
            continue
        literals, _names = _raise_site_codes(path)
        text = path.read_text(encoding="utf-8")
        raises = any(
            isinstance(n, ast.Call) and _callee(n) in _RAISERS for n in ast.walk(ast.parse(text))
        )
        if raises:
            seen[path.name] = literals
    # A new raiser fails here until it is classified (fail closed).
    assert set(seen) == REACHING_RAISERS | NOT_REACHING_RAISERS, sorted(seen)
    for name in REACHING_RAISERS:
        assert seen[name] <= QWEN_CLIENT_FAILURE_CODES, (name, seen[name])


def test_no_raiser_of_qwen_client_error_emits_the_four_codes_the_old_list_named_alone() -> None:
    emitted: set[str] = set()
    for path in sorted(SRC.glob("*.py")):
        literals, _names = _raise_site_codes(path)
        emitted |= literals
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
