"""Two new-line mutants, each on its own source/test/config copy."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time

from evidence import ROOT, REPORT, SCRATCH, PYTHON, environment, dump

members = set()
for ref in ('HEAD', 'MERGE_HEAD'):
    members.update(subprocess.check_output(['git', 'ls-tree', '-r', '--name-only', ref, '--', 'src', 'tests', 'configs'], cwd=ROOT).decode().splitlines())
members.add('tests/unit/test_r3_precision_merge.py')
receipts = []
for label, function in [('startup', 'test_generation_worker_owns_precision_before_backend'), ('scope', 'test_generation_compute_scope_restores_exact_selectors')]:
    tree = SCRATCH / ('mutant-' + label)
    assert not tree.exists()
    for relative in sorted(members):
        source = ROOT / relative
        assert source.is_file() and not source.is_symlink()
        target = tree / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    if label == 'startup':
        path = tree / 'src/image_correction/editor_worker.py'
        text = path.read_text(encoding="utf-8")
        start = text.index('def _run_text_generation(')
        before, affected = text[:start], text[start:]
        needle = '    initialize_owned_torch_precision((config.backend.allow_tf32,), "editor_worker")\n'
        assert affected.count(needle) == 1
        text = before + affected.replace(needle, '    # MUTANT: missing startup\n')
    else:
        path = tree / 'src/image_correction/qwen21_editor.py'
        text = path.read_text(encoding="utf-8")
        start = text.index('    def generate_batch(')
        before, affected = text[:start], text[start:]
        needle = '            with torch_tf32_scope(torch, self.config.allow_tf32):\n'
        assert affected.count(needle) == 1
        text = before + affected.replace(needle, '            with nullcontext():\n')
    path.write_text(text, encoding='utf-8', newline='\n')
    source = tree / 'src'
    env = environment(source)
    args = [str(PYTHON), '-s', '-B', '-X', 'faulthandler', '-m', 'pytest', '-q', '-n', '0', '-p', 'no:cacheprovider', '-o', 'pythonpath=' + source.as_posix(), '--basetemp=' + str(SCRATCH / ('pytest-mutant-' + label)), '--junitxml=' + str(REPORT / ('mutant-' + label + '.xml')), 'tests/unit/test_r3_precision_merge.py::' + function]
    # Import provenance is checked in a separate child with the same environment.
    probe = tree / 'origin.py'
    probe.write_text("import image_correction\nfrom pathlib import Path\nassert Path(image_correction.__file__).resolve() == Path(__file__).resolve().parent / 'src/image_correction/__init__.py'\n", encoding='utf-8', newline='\n')
    subprocess.run([str(PYTHON), '-s', '-B', '-X', 'faulthandler', str(probe)], cwd=tree, env=env, check=True)
    started = time.monotonic()
    with (REPORT / ('mutant-' + label + '.txt')).open('w', encoding='utf-8', newline='\n') as log:
        result = subprocess.run(args, cwd=tree, env=env, stdout=log, stderr=subprocess.STDOUT)
    receipt = dict(label=label, args=args, source=str(source), changed_file=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest(), exit_code=result.returncode, seconds=time.monotonic()-started)
    receipts.append(receipt)
    dump(REPORT / 'mutants.json', receipts)
    print(json.dumps(receipt), flush=True)
