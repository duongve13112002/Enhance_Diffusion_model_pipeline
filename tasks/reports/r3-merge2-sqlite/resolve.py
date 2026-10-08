"""Resolve exactly the six reviewed SQLite-P2 conflict files, with asserted counts."""

import re
from pathlib import Path

root = Path(__file__).resolve().parents[3]
pattern = re.compile(r"^<<<<<<< HEAD\n(.*?)^=======\n(.*?)^>>>>>>> r3-sqlite-p2-20261008\n", re.M | re.S)
counts = {"configs/README.md": 1, "docs/dependencies-and-environments.md": 1,
          "tests/unit/test_auto_reference_off_golden.py": 2, "tests/unit/test_candidate_coordinator.py": 1,
          "tests/unit/test_correction_runtime.py": 3, "tests/unit/test_gemini_call_ledger.py": 2}
for relative, count in counts.items():
    path = root / relative
    source = path.read_text(encoding="utf-8")
    assert len(list(pattern.finditer(source))) == count

    def resolve(match: re.Match[str]) -> str:
        ours, theirs = match.group(1, 2)
        if relative.endswith("test_auto_reference_off_golden.py"):
            return ours
        if relative.endswith("test_candidate_coordinator.py"):
            return ours.rstrip() + '\n\n\n@pytest.mark.asyncio\n' + theirs
        if relative.endswith("test_gemini_call_ledger.py"):
            return theirs
        if relative.endswith("test_correction_runtime.py"):
            return ours if "ordered_service_ids" in ours else theirs
        return ours.rstrip() + "\n\n" + theirs.lstrip("\n")

    result = pattern.sub(resolve, source)
    assert not re.search(r"^(<<<<<<<|=======|>>>>>>>)", result, re.M)
    path.write_text(result, encoding="utf-8", newline="\n")
    print(relative)
