"""Record exact deferred nodes from scoped collection and prior PM-owned evidence."""

from __future__ import annotations

import json

from check import REPORTS, ROOT


def main() -> None:
    prior = json.loads((ROOT / "tasks/reports/r3-merge2-prec/test-summary.json").read_text(encoding="utf-8"))
    deferred = []
    for row in prior["remaining"]:
        native = (
            row["classname"] == "tests.unit.test_editor_process"
            or (
                row["classname"] == "tests.unit.test_flux2_private_http"
                and row["node"] == "test_windows_venv_launcher_and_real_child_share_the_owned_job"
            )
            or row["node"].startswith("test_real_entrypoint_owned_startup_without_test_baseline[")
        )
        if native:
            deferred.append(
                {
                    "node": row["classname"].replace(".", "/") + ".py::" + row["node"],
                    "status": "not_run",
                    "reason": "User forbids worktree run; PM canonical-root code freeze",
                }
            )
    assert len(deferred) == 24
    completed = json.loads((REPORTS / "affected-focused-command.json").read_text(encoding="utf-8"))["argv"]
    selections = [argument for argument in completed if argument.startswith("tests/")]
    partial = (REPORTS / "affected-store.txt").read_text(encoding="utf-8").splitlines()
    completed_partial = {
        line.split(" ", 1)[0]
        for line in partial
        if line.startswith("tests/") and " PASSED " in line
    }
    pending = []
    for line in (REPORTS / "residual-collection.txt").read_text(encoding="utf-8").splitlines():
        if not line.startswith("tests/") or "::" not in line:
            continue
        if line in completed_partial or any(
            line == selected or line.startswith(selected + "[") or line.startswith(selected + "::")
            for selected in selections
        ):
            continue
        pending.append(
            {
                "node": line,
                "status": "not_run",
                "reason": (
                    "Broad interrupted selection not completed; focused changed-branch checks used"
                ),
            }
        )
    artifact = {
        "native_deferred": deferred,
        "remaining_broad_selection": pending,
        "partial_observed_passes": len(completed_partial),
        "partial_group_acceptance": False,
        "not_run_other": {
            "full_suite_and_CI": "Forbidden worktree scope; PM freeze/publish",
            "GPU_provider_network_model_quality_performance": "Not authorized",
            "Linux_native": "Windows host; no qualification",
            "old_mutants_and_probes": "Unchanged targets; no redundant replay",
            "fresh_independent_reviews": "PM owns review routing; this is implementer self-review",
            "full_legacy_conftest_strict_mypy": (
                "Expansive import check stopped; exact hook/test checked strictly"
            ),
        },
    }
    (REPORTS / "not-run.json").write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")
    print(f"24 native nodes and {len(pending)} broad-selection nodes recorded as not_run")


if __name__ == "__main__":
    main()
