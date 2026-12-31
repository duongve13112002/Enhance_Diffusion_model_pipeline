import json
from pathlib import Path
import sys

from evidence import ROOT, REPORT, dump

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'src'))
import image_correction
from tests.support.json_parser_inventory import inventory
assert Path(image_correction.__file__).resolve() == ROOT / 'src/image_correction/__init__.py'
actual = inventory(ROOT / 'src/image_correction')
old = json.loads((ROOT / 'tests/fixtures/r3_depth_inventory.json').read_text(encoding="utf-8"))
fields = ('file', 'function', 'parser', 'ordinal', 'call', 'bounded')
key = lambda row: tuple(row[f] for f in fields)
old_keys, new_keys = {key(r) for r in old}, {key(r) for r in actual}
new = [row for row in actual if key(row) not in old_keys]
removed = [row for row in old if key(row) not in new_keys]
dump(REPORT / 'parser-inventory-delta.json', dict(added=new, removed=removed))
print(json.dumps(dict(added=new, removed=removed), indent=2))
selection = (REPORT / 'reconcile-selection.txt').read_text(encoding="utf-8")
selection += 'tests/unit/test_editor_safetensors.py::test_independent_materialized_budgets_before_loader_or_device\n'
(REPORT / 'reconcile-selection.txt').write_text(selection, encoding='utf-8', newline='\n')
