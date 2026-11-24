"""Freeze final evidence, count latest node results, and remove only journaled owned scratch."""
import ast
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET

from evidence import ROOT, REPORT, SCRATCH, dump

if sys.argv[1] == 'review':
    hashes = json.loads((REPORT / 'candidate-files.json').read_text(encoding="utf-8"))
    changed = []
    for relative, old in hashes.items():
        source = ROOT / relative
        new = hashlib.sha256(source.read_bytes()).hexdigest()
        if old != new:
            changed.append(relative)
            assert relative == 'src/image_correction/editor_safetensors.py', relative
            shutil.copyfile(source, SCRATCH / 'candidate' / relative)
            hashes[relative] = new
    dump(REPORT / 'candidate-files.json', hashes)
    if not (REPORT / 'final-source-delta.json').exists():
        dump(REPORT / 'final-source-delta.json', dict(changed_after_profile_computation=changed, reason='budget refusal precedes Torch import; no settings/identity projection change'))
    attribution = json.loads((REPORT / 'pin-attribution.json').read_text(encoding="utf-8"))
    for row in attribution:
        if 'incoming_pin' in row:
            row['incoming_computed_digest'] = row.pop('incoming_pin')
    dump(REPORT / 'pin-attribution.json', attribution)
    parent = subprocess.check_output(['git', 'show', 'HEAD:tests/unit/test_auto_reference_off_golden.py'], cwd=ROOT).decode()
    current = (ROOT / 'tests/unit/test_auto_reference_off_golden.py').read_text(encoding="utf-8")
    constants = {}
    for label, text in [('parent', parent), ('candidate', current)]:
        constants[label] = {n.targets[0].id: ast.literal_eval(n.value) for n in ast.parse(text).body if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id in {'BASE_EDIT_BUNDLE', 'BASE_EDIT_OUTCOME', 'BASE_NO_OP_OUTCOME'}}
    assert constants['parent'] == constants['candidate'] and len(constants['parent']) == 3
    labels = ['generation', 'precision', 'conflicts', 'precision-recovery', 'reconcile', 'sweep', 'sweep-recovery-first', 'sweep-recovery-second', 'sweep-recovery', 'last']
    latest = {}
    stats = {}
    for label in labels:
        cases = list(ET.parse(REPORT / (label + '.xml')).getroot().iter('testcase'))
        counts = Counter()
        for case in cases:
            status = next((t for t in ('error', 'failure', 'skipped') if case.find(t) is not None), 'passed')
            counts[status] += 1
            latest[(case.get('classname'), case.get('name'))] = (status, label)
        stats[label] = dict(counts)
    final_counts = dict(Counter(v[0] for v in latest.values()))
    remaining = [dict(classname=k[0], node=k[1], status=v[0], final_run=v[1]) for k, v in latest.items() if v[0] != 'passed']
    dump(REPORT / 'test-summary.json', dict(runs=stats, latest_unique=final_counts, remaining=remaining))
    changed_py = subprocess.check_output(['git', 'diff', '--name-only', 'HEAD', '--', 'src', 'tests', 'scripts'], cwd=ROOT).decode().splitlines()
    changed_py = [p for p in changed_py if p.endswith('.py')] + ['tests/unit/test_r3_precision_merge.py']
    crlf = [p for p in changed_py if b'\r\n' in (ROOT / p).read_bytes()]
    dump(REPORT / 'self-review.json', dict(frozen_source_config_files=len(hashes), protected_gates=constants['candidate'], changed_python_files=len(changed_py), crlf=crlf, latest_unique=final_counts))
    assert not crlf, crlf
    for name in ['evidence.py', 'check.py', 'mutants.py', 'sweep.py', 'inventory_delta.py', 'finalize.py']:
        shutil.copyfile(SCRATCH / name, REPORT / name)
    print(json.dumps(dict(final_counts=final_counts, remaining=remaining, frozen_files=len(hashes), changed_python_files=len(changed_py)), indent=2))
elif sys.argv[1] == 'cleanup':
    targets = [SCRATCH, ROOT / '.tmp/tests/54d7b358492a-71ddfe94']
    blocked = []
    total = files_removed = dirs_removed = 0
    for target in targets:
        target = target.resolve()
        assert target.is_relative_to(ROOT / '.tmp')
        assert target in [ROOT / '.tmp/r3-merge2-prec-20261009', ROOT / '.tmp/tests/54d7b358492a-71ddfe94']
        if not target.exists():
            continue
        files, dirs = [], []
        def collect(path):
            info = path.lstat()
            assert not stat.S_ISLNK(info.st_mode)
            assert not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            assert path.resolve().is_relative_to(target)
            if stat.S_ISDIR(info.st_mode):
                try:
                    children = [Path(e.path) for e in os.scandir(path)]
                except PermissionError as error:
                    blocked.append(dict(path=str(path), error=str(error)))
                    return False
                complete = True
                for child in children:
                    complete = collect(child) and complete
                if complete:
                    dirs.append(path)
                return complete
            files.append(path)
            return True
        collect(target)
        for path in files:
            total += path.stat().st_size
            path.unlink()
            files_removed += 1
        for path in dirs:
            path.rmdir()
            dirs_removed += 1
    dump(REPORT / 'cleanup.json', dict(bytes_reclaimed=total, files_removed=files_removed, directories_removed=dirs_removed, blocked=blocked, task_root_exists=SCRATCH.exists()))
    print(json.dumps(dict(bytes_reclaimed=total, files_removed=files_removed, directories_removed=dirs_removed, blocked=blocked)))
else:
    raise AssertionError(sys.argv[1])
