"""Eight focused negative controls, only on a source copy owned by this task."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from check import ROOT, SCRATCH, run

COPY = SCRATCH / "mutant-tree"
CLAUDE = "tests/unit/test_claude_call_ledger.py"
A3 = "tests/unit/test_a3_synthesized_placement.py"
YAML = "tests/unit/test_residual_yaml.py"
LEGACY = "tests/unit/test_reviewed_authorizations.py"
MUTANTS = [
    (
        "M1",
        "src/image_correction/claude_settings.py",
        "self.sqlite_driver, self.sqlite_minimum_version, self.sqlite_accepted_risk",
        '"stdlib", self.sqlite_minimum_version, self.sqlite_accepted_risk',
        [f"{CLAUDE}::test_selected_driver_owns_connections_and_errors"],
        1,
    ),
    (
        "M2",
        "src/image_correction/claude_call_ledger.py",
        '                "sqlite_driver",\n                "sqlite_minimum_version",\n'
        '                "sqlite_accepted_risk",\n',
        "",
        [f"{CLAUDE}::test_driver_switch_preserves_pre_selection_budget_hash_and_history"],
        1,
    ),
    (
        "M3",
        "src/image_correction/correction_jobs.py",
        "if interrupt is not None or consumer_job_id in (None, job_id):",
        "if True:",
        [f"{A3}::test_user_cancel_during_child_editor_call_is_acknowledged"],
        1,
    ),
    (
        "MX2",
        "src/image_correction/correction_jobs.py",
        "stack.enter_context(self._auto_reference_lease(job_id))",
        "stack.enter_context(self._auto_reference_lease(consumer_job_id or job_id))",
        [f"{A3}::test_child_use_holds_parent_lease_against_job_ended_drain"],
        1,
    ),
    (
        "M5",
        "src/image_correction/verification_contracts.py",
        "_PROVIDER_LINEAGES = {",
        '_PROVIDER_LINEAGES = {"qwen-local": "qwen",',
        [f"{LEGACY}::test_recorded_qwen_local_authorization_is_refused_without_remapping"],
        1,
    ),
    (
        "M6",
        "src/image_correction/config.py",
        "if len(encoded) > MAX_CONFIG_BYTES:",
        "if False:",
        [f"{YAML}::test_config_byte_cap_precedes_decoder_and_loader"],
        1,
    ),
    (
        "M7",
        "src/image_correction/config.py",
        "if depth > MAX_CONFIG_DEPTH:",
        "if False:",
        [
            f"{YAML}::test_yaml_container_depth_boundary_property",
            f"{YAML}::test_alias_graph_depth_counts_aliased_containers",
        ],
        2,
    ),
    (
        "M8",
        "src/image_correction/config.py",
        "class UniqueKeySafeLoader(yaml.SafeLoader)",
        "class UniqueKeySafeLoader(yaml.UnsafeLoader)",
        [
            f"{YAML}::test_config_constructor_allowlist_is_exactly_safe_loader",
            f"{YAML}::test_config_loader_refuses_arbitrary_object_tags",
        ],
        1,
    ),
]


def main() -> None:
    assert not COPY.exists()
    COPY.mkdir(parents=True)
    for directory in ("src", "tests", "configs", "scripts"):
        shutil.copytree(
            ROOT / directory,
            COPY / directory,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
        )
    shutil.copyfile(ROOT / "pyproject.toml", COPY / "pyproject.toml")
    for filename in ("requirements.txt", "requirements-dev.txt"):
        shutil.copyfile(ROOT / filename, COPY / filename)
    selection = list(dict.fromkeys(test for mutant in MUTANTS for test in mutant[4]))
    assert run("mutant-control", ["-m", "pytest", "-q", *selection], root=COPY) == 0
    results = []
    for name, filename, original, changed, tests, count in MUTANTS:
        path = COPY / filename
        baseline = path.read_text(encoding="utf-8")
        assert baseline.count(original) == count, (name, filename)
        path.write_text(baseline.replace(original, changed), encoding="utf-8", newline="\n")
        try:
            code = run(f"mutant-{name}", ["-m", "pytest", "-q", *tests], root=COPY)
        finally:
            path.write_text(baseline, encoding="utf-8", newline="\n")
        assert code in (0, 1), (name, "infrastructure/collection failure", code)
        results.append(
            {
                "name": name,
                "file": filename,
                "tests": tests,
                "exit_code": code,
                "result": "killed" if code == 1 else "survived",
            }
        )
    Path(__file__).with_name("mutants.json").write_text(
        json.dumps(results, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    assert all(result["result"] == "killed" for result in results), results


if __name__ == "__main__":
    main()
