from pathlib import Path
import subprocess
import sys
import json

scratch = Path(__file__).resolve().parent
root = scratch.parents[1]
reports = root / 'tasks/reports/r3-residuals-review-sol'
tree = scratch / 'copy'
cases = [
    ('M1-budget', 'src/image_correction/claude_call_ledger.py',
     '                "sqlite_driver",\n', '',
     ['tests/unit/test_claude_call_ledger.py::test_driver_switch_preserves_pre_selection_budget_hash_and_history']),
    ('M2-owner', 'src/image_correction/correction_jobs.py',
     'stack.enter_context(self._auto_reference_lease(job_id))',
     'stack.enter_context(self._auto_reference_lease(consumer_job_id or job_id))',
     ['tests/unit/test_a3_synthesized_placement.py::test_child_use_holds_parent_lease_against_job_ended_drain']),
    ('M3-alias', 'src/image_correction/config.py',
     '                if depth > MAX_CONFIG_DEPTH:', '                if False:',
     ['tests/unit/test_review_probes.py::test_alias_graph_depth_refuses_with_shallow_physical_nesting']),
]
rows = []
for name, relative, original, replacement, nodes in cases:
    path = tree / relative
    baseline = path.read_bytes()
    raw = baseline.decode()
    assert raw.count(original) == 1
    path.write_bytes(raw.replace(original, replacement).encode())
    try:
        result = subprocess.run([sys.executable, '-s', '-B', str(scratch / 'run_review.py'), name, *nodes], timeout=600)
        assert result.returncode == 0
    finally:
        path.write_bytes(baseline)
    receipt = json.loads((reports / (name + '.json')).read_text(encoding="utf-8"))
    assert receipt['exit_code'] == 1, receipt
    rows.append(dict(name=name, file=relative, original=original, replacement=replacement, nodes=nodes, exit_code=receipt['exit_code']))
(reports / 'mutants.json').write_text(json.dumps(rows, indent=2), encoding='utf-8')
