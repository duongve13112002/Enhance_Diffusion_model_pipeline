"""The legacy arm grants (windows 412, 429, 439, 451) are a sha-pinned data file, not source.

Decisions 529 and 530: the table left ``claude_settings.py``. The file is read and verified when the
module is imported; a missing, unreadable, altered or malformed file refuses and never leaves an
empty table, and no source file maps a legacy window to a role.
"""

from __future__ import annotations

import ast
import hashlib
import json
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any, Final, get_args

import pytest

import image_correction
from image_correction import claude_settings
from image_correction.claude_settings import (
    LEGACY_ARM_GRANTS,
    LEGACY_ARM_GRANTS_FILE,
    LEGACY_ARM_GRANTS_MAX_BYTES,
    LEGACY_ARM_GRANTS_SCHEMA,
    LEGACY_ARM_GRANTS_SHA256,
    STANDALONE_ARM_BINDINGS,
    ClaudeArmRole,
    ClaudePrimaryVlmArm,
    LegacyArmGrantsError,
    parse_legacy_arm_grants,
    read_legacy_arm_grants,
)

SOURCE: Final = Path(image_correction.__file__).parent
ROOT: Final = SOURCE.parents[1]
DATA_FILE: Final = SOURCE / LEGACY_ARM_GRANTS_FILE
LEGACY_DECISIONS: Final = ("412", "429", "439", "451")

# Test-only golden copies of the original grants, the standalone binding and the artifact digest.
GOLDEN_GRANTS: Final = {
    "412": ("merged_vlm_primary", "verification_primary"),
    "429": ("merged_vlm_primary", "verification_primary"),
    "439": (
        "merged_vlm_primary",
        "verification_primary",
        "concept_select_primary",
        "reference_verify_primary",
    ),
    "451": ("merged_vlm_primary", "verification_primary", "concept_select_primary"),
}
GOLDEN_STANDALONE_BINDINGS: Final = {
    "439": {
        "arm_id": "haiku-verify-8gb-20261021",
        "limits_sha256": "0e6c03057fd3ff1d00e566208f85430cc031acdb5476ccaa592281175362bca9",
        "manifest_sha256": "10f1d5c1d443450541aa7bdb3ebb217abd41823102a1c9e5bf92bb3e1e312981",
        "model_id": "claude-haiku-5-5",
    },
}
GOLDEN_SHA256: Final = "35e10695b591950639bf8093e5b82264945bb6a6e0afabf6a45d31db8571bc61"


def document(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "schema": LEGACY_ARM_GRANTS_SCHEMA,
        "grants": {decision: list(roles) for decision, roles in GOLDEN_GRANTS.items()},
        "standalone": {
            decision: dict(binding) for decision, binding in GOLDEN_STANDALONE_BINDINGS.items()
        },
    }
    return {**base, **changes}


def encode(value: dict[str, Any]) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")


def parse(data: bytes) -> dict[str, tuple[ClaudeArmRole, ...]]:
    """Parse ``data`` against its own digest, so the schema checks are reached."""

    return parse_legacy_arm_grants(data, pinned_sha256=hashlib.sha256(data).hexdigest())


# --- equivalence with the table the source used to hold


def test_the_loaded_table_equals_the_grants_the_source_used_to_hold() -> None:
    assert dict(LEGACY_ARM_GRANTS) == GOLDEN_GRANTS
    assert tuple(LEGACY_ARM_GRANTS) == LEGACY_DECISIONS


def test_the_loaded_standalone_bindings_equal_the_golden_bindings() -> None:
    assert {
        decision: binding._asdict() for decision, binding in STANDALONE_ARM_BINDINGS.items()
    } == GOLDEN_STANDALONE_BINDINGS


def test_the_loaded_table_is_read_only() -> None:
    with pytest.raises(TypeError):
        LEGACY_ARM_GRANTS["999"] = ("merged_vlm_primary",)  # type: ignore[index]


def test_no_legacy_window_grants_the_roles_that_came_later() -> None:
    for roles in LEGACY_ARM_GRANTS.values():
        assert "model_memory_confirm" not in roles


# --- the pin


def test_the_data_file_is_byte_identical_to_the_pinned_artifact() -> None:
    data = DATA_FILE.read_bytes()
    assert b"\r" not in data
    assert hashlib.sha256(data).hexdigest() == GOLDEN_SHA256 == LEGACY_ARM_GRANTS_SHA256


def test_the_committed_file_is_the_canonical_encoding_of_its_table() -> None:
    assert DATA_FILE.read_bytes() == encode(document())


def test_the_file_is_listed_as_package_data() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert (
        LEGACY_ARM_GRANTS_FILE
        in pyproject["tool"]["setuptools"]["package-data"]["image_correction"]
    )


# --- refusals: never an empty table


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(LegacyArmGrantsError, match="cannot be read"):
        read_legacy_arm_grants(tmp_path / "absent.json")


def test_an_unreadable_path_is_refused(tmp_path: Path) -> None:
    with pytest.raises(LegacyArmGrantsError, match="cannot be read"):
        read_legacy_arm_grants(tmp_path)


def test_a_file_with_the_pinned_bytes_loads_from_another_path(tmp_path: Path) -> None:
    copy = tmp_path / "copy.json"
    copy.write_bytes(DATA_FILE.read_bytes())
    assert read_legacy_arm_grants(copy) == GOLDEN_GRANTS


@pytest.mark.parametrize("index", [0, 20, 100, -2])
def test_one_changed_byte_is_refused_by_the_digest(index: int, tmp_path: Path) -> None:
    data = bytearray(DATA_FILE.read_bytes())
    data[index] ^= 0x01
    altered = tmp_path / "altered.json"
    altered.write_bytes(bytes(data))
    with pytest.raises(LegacyArmGrantsError, match="pinned digest"):
        read_legacy_arm_grants(altered)


def test_an_equal_table_in_other_bytes_is_refused_by_the_digest(tmp_path: Path) -> None:
    reencoded = tmp_path / "reencoded.json"
    reencoded.write_bytes(json.dumps(document()).encode("utf-8"))
    with pytest.raises(LegacyArmGrantsError, match="pinned digest"):
        read_legacy_arm_grants(reencoded)


def test_an_extra_window_in_another_file_is_refused_by_the_digest(tmp_path: Path) -> None:
    grants = document()["grants"]
    grants["500"] = ["merged_vlm_primary"]
    widened = tmp_path / "widened.json"
    widened.write_bytes(encode(document(grants=grants)))
    with pytest.raises(LegacyArmGrantsError, match="pinned digest"):
        read_legacy_arm_grants(widened)


def test_the_digest_is_checked_before_the_bytes_are_parsed() -> None:
    with pytest.raises(LegacyArmGrantsError, match="pinned digest"):
        parse_legacy_arm_grants(b"\xff not json", pinned_sha256=GOLDEN_SHA256)


def test_an_oversized_file_is_refused() -> None:
    data = b" " * (LEGACY_ARM_GRANTS_MAX_BYTES + 1)
    with pytest.raises(LegacyArmGrantsError, match="too large"):
        parse(data)


def with_grants(**entries: Any) -> bytes:
    return encode({"schema": LEGACY_ARM_GRANTS_SCHEMA, "grants": entries})


BAD_DOCUMENTS: Final = {
    "not json": b"{",
    "not utf-8": b"\xff\xfe",
    "a list": b"[]",
    "nan": b'{"grants": {"412": ["merged_vlm_primary"]}, "schema": NaN}',
    "duplicate key": (
        b'{"grants": {"412": ["merged_vlm_primary"], "412": ["verification_primary"]},'
        b' "schema": "r3-legacy-arm-grants-v1"}'
    ),
    "depth bomb": b"[" * 200 + b"]" * 200,
    "wrong schema": encode(document(schema="r3-legacy-arm-grants-v2")),
    "missing schema": encode({"grants": document()["grants"]}),
    "extra key": encode(document(extra=1)),
    "no grants key": encode({"schema": LEGACY_ARM_GRANTS_SCHEMA}),
    "grants a list": encode(document(grants=[])),
    "no windows": encode(document(grants={})),
    "empty roles": with_grants(**{"412": []}),
    "roles a string": with_grants(**{"412": "merged_vlm_primary"}),
    "unknown role": with_grants(**{"412": ["planner"]}),
    "reader in legacy roles": with_grants(**{"412": ["reader"]}),
    "edit verifier spelling": with_grants(**{"412": ["edit_verification_primary"]}),
    "role not a string": with_grants(**{"412": [1]}),
    "duplicate role": with_grants(**{"412": ["merged_vlm_primary", "merged_vlm_primary"]}),
    "decision with a letter": with_grants(**{"41x": ["merged_vlm_primary"]}),
    "empty decision": with_grants(**{"": ["merged_vlm_primary"]}),
    "decision too long": with_grants(**{"1234567": ["merged_vlm_primary"]}),
}


@pytest.mark.parametrize("name", sorted(BAD_DOCUMENTS))
def test_a_malformed_document_is_refused_even_with_its_own_digest(name: str) -> None:
    with pytest.raises(LegacyArmGrantsError):
        parse(BAD_DOCUMENTS[name])


def test_every_legacy_arm_role_is_accepted_by_the_loader() -> None:
    for role in set(get_args(ClaudeArmRole)) - {"planner", "reader"}:
        assert parse(with_grants(**{"412": [role]})) == {"412": (role,)}


# --- behaviour of the windows stays what it was


def arm_with(decision: str, roles: list[str] | None) -> ClaudePrimaryVlmArm:
    return ClaudePrimaryVlmArm.model_validate(
        {
            "authorizing_decision": decision,
            "arm_id": "legacy-grants-test",
            "max_window_calls": 10,
            "repair_attempts": 1,
            "job_manifest_path": "configs/evaluation/x.json",
            "job_manifest_sha256": "0" * 64,
            "granted_roles": roles,
        }
    )


@pytest.mark.parametrize("decision", LEGACY_DECISIONS)
def test_a_legacy_window_is_filled_from_the_file_and_is_never_an_explicit_grant(
    decision: str,
) -> None:
    arm = arm_with(decision, None)
    assert arm.legacy_window is True
    assert arm.granted_roles == GOLDEN_GRANTS[decision]
    for role in GOLDEN_GRANTS[decision]:
        assert arm.grants(role) is True
        assert arm.grants_explicitly(role) is False


@pytest.mark.parametrize("decision", ["411", "452", "529", "530"])
def test_a_window_outside_the_file_gets_no_grant_from_the_loader(decision: str) -> None:
    # A declared window that is not in the file must write its own list: null is refused.
    with pytest.raises(ValueError, match="declares every field or none"):
        arm_with(decision, None)


@pytest.mark.parametrize("decision", ["411", "452", "529", "530"])
def test_a_window_outside_the_file_keeps_the_roles_its_profile_wrote(decision: str) -> None:
    roles = ["merged_vlm_primary", "verification_primary"]
    arm = arm_with(decision, roles)
    assert arm.legacy_window is False
    assert arm.granted_roles == tuple(roles)
    assert arm.grants_explicitly("verification_primary") is True
    assert arm.grants("concept_select_primary") is False


# --- no window gets a grant from source


def window_grant_sites(tree: ast.AST) -> list[int]:
    """Lines where a legacy decision string is a dict key or a mapped name whose value holds an
    arm role name."""

    roles = set(get_args(ClaudeArmRole))

    def holds_a_role(node: ast.AST) -> bool:
        return any(
            isinstance(item, ast.Constant) and item.value in roles for item in ast.walk(node)
        )

    sites: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if (
                    isinstance(key, ast.Constant)
                    and key.value in LEGACY_DECISIONS
                    and holds_a_role(value)
                ):
                    sites.append(node.lineno)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "dict"
        ):
            for keyword in node.keywords:
                if keyword.arg in LEGACY_DECISIONS and holds_a_role(keyword.value):
                    sites.append(node.lineno)
    return sites


def test_the_scan_finds_a_planted_window_grant() -> None:
    planted = ast.parse('GRANTS = {"439": ("merged_vlm_primary", "concept_select_primary")}')
    assert window_grant_sites(planted) == [1]
    assert window_grant_sites(ast.parse('GRANTS = {"439": 1, "7": ("merged_vlm_primary",)}')) == []


def test_no_source_file_maps_a_legacy_window_to_a_role() -> None:
    files = sorted(SOURCE.rglob("*.py"))
    assert len(files) > 100  # coverage guard: a wrong root must not pass with an empty scan
    found = {
        f"{path.name}:{line}"
        for path in files
        for line in window_grant_sites(ast.parse(path.read_text(encoding="utf-8")))
    }
    assert found == set()


def test_the_module_table_is_built_by_a_call_not_a_literal() -> None:
    tree = ast.parse(Path(claude_settings.__file__).read_text(encoding="utf-8"))
    values = [
        node.value
        for node in tree.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == "LEGACY_ARM_GRANTS"
        and node.value is not None
    ]
    assert len(values) == 1
    assert isinstance(values[0], ast.Call)
    assert not any(isinstance(item, ast.Dict) for item in ast.walk(values[0]))


# --- the import itself refuses

IMPORT_PROBE: Final = """
import pathlib
import sys

sys.path.insert(0, sys.argv[1])
real = pathlib.Path.read_bytes
mode = sys.argv[2]


def read_bytes(self):
    data = real(self)
    if self.name != "legacy_arm_grants.json":
        return data
    if mode == "tamper":
        return data.replace(b"439", b"440")
    if mode == "missing":
        raise FileNotFoundError(str(self))
    return data


pathlib.Path.read_bytes = read_bytes
try:
    import image_correction.claude_settings as module
except ValueError as error:
    print("refused:" + type(error).__name__)
    sys.exit(3)
print("imported:" + ",".join(module.LEGACY_ARM_GRANTS))
"""


def run_import_probe(mode: str, scratch: Path) -> subprocess.CompletedProcess[str]:
    script = scratch / "import_probe.py"
    script.write_text(IMPORT_PROBE, encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-X", "faulthandler", "-I", "-B", str(script), str(SOURCE.parent), mode],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.mark.parametrize("mode", ["tamper", "missing"])
def test_importing_the_module_with_a_bad_file_fails_instead_of_leaving_an_empty_table(
    mode: str, tmp_path: Path
) -> None:
    result = run_import_probe(mode, tmp_path)
    assert result.returncode == 3, result.stderr
    assert result.stdout.strip() == "refused:LegacyArmGrantsError"


def test_importing_the_module_with_the_committed_file_gives_the_four_windows(
    tmp_path: Path,
) -> None:
    result = run_import_probe("clean", tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "imported:" + ",".join(LEGACY_DECISIONS)
