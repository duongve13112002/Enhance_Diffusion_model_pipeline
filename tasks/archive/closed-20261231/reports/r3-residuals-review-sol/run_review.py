from pathlib import Path
import os
import sys
import subprocess
import json
import shutil
import time

ROOT = Path(__file__).resolve().parents[2]
SCRATCH = Path(__file__).resolve().parent
REPORTS = ROOT / 'tasks/reports/r3-residuals-review-sol'
REPORTS.mkdir(parents=True, exist_ok=True)
PYTHON = Path('D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe')

def environment(tree):
    env = os.environ.copy()
    env.update(PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1',
               PYTHONPATH=(tree / 'src').as_posix(),
               TEMP=str(SCRATCH / 'temp'), TMP=str(SCRATCH / 'temp'),
               HYPOTHESIS_STORAGE_DIRECTORY=str(SCRATCH / 'hypothesis'))
    return env

def run(name, tree, nodes):
    env = environment(tree)
    (SCRATCH / 'temp').mkdir(exist_ok=True)
    origin = subprocess.run([str(PYTHON), '-s', '-B', '-c',
        "import image_correction,os; from pathlib import Path; assert Path(image_correction.__file__).resolve().parent.parent == Path(os.environ['PYTHONPATH']).resolve(); import sys, yaml, pytest, pip; print(sys.executable, sys.version.split()[0], yaml.__version__, pytest.__version__, pip.__version__)"],
        cwd=tree, env=env, capture_output=True, text=True, timeout=30)
    assert origin.returncode == 0, origin.stderr
    argv = [str(PYTHON), '-s', '-B', '-X', 'faulthandler', '-m', 'pytest',
        '-q', '-n', '0', '-o', 'pythonpath=' + (tree / 'src').as_posix(),
        '-o', 'cache_dir=' + (SCRATCH / ('cache-' + name)).as_posix(),
        '--basetemp=' + str(SCRATCH / ('base-' + name)), *nodes]
    start = time.monotonic()
    result = subprocess.run(argv, cwd=tree, env=env, capture_output=True, text=True, timeout=600)
    (REPORTS / (name + '.txt')).write_text(result.stdout + result.stderr, encoding='utf-8')
    (REPORTS / (name + '.json')).write_text(json.dumps(dict(argv=argv, cwd=str(tree),
        source_root=env['PYTHONPATH'], origin=origin.stdout.strip(),
        exit_code=result.returncode, elapsed_seconds=time.monotonic()-start), indent=2), encoding='utf-8')
    print(name, result.returncode, (result.stdout + result.stderr)[-3000:], flush=True)

if sys.argv[1] == 'copy':
    tree = SCRATCH / 'copy'
    assert not tree.exists()
    files = subprocess.check_output(['git', 'ls-files', '--', 'src', 'tests', 'configs', 'scripts', 'contracts', 'prompts', 'docs', 'pyproject.toml', 'README.md'], cwd=ROOT, text=True).splitlines()
    for rel in files:
        source = ROOT / rel
        assert not source.is_symlink() and not source.is_junction()
        target = tree / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    print('copied', len(files), 'tracked explicit-scope files', flush=True)
else:
    name = sys.argv[1]
    tree = ROOT if name == 'focused' else SCRATCH / 'copy'
    run(name, tree, sys.argv[2:])
