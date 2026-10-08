"""Resolve only the seven reviewed GEN-QI21 conflicts; preserve both parent bodies."""

from pathlib import Path
import re

root = Path(__file__).resolve().parents[3] if Path(__file__).parent.name == "r3-merge2-gen" else Path(__file__).resolve().parents[2]
pattern = re.compile(r"^<<<<<<< HEAD\n(.*?)^=======\n(.*?)^>>>>>>> r3-gen-qi21-20261008\n", re.M | re.S)
paths = {
    "README.md": 1,
    "configs/README.md": 1,
    "configs/dev.yaml": 1,
    "configs/linux-h200.yaml": 1,
    "implementation-notes.md": 1,
    "src/image_correction/config.py": 1,
    "tests/unit/test_auto_reference_off_golden.py": 2,
}
for relative, count in paths.items():
    path = root / relative
    original = path.read_text(encoding="utf-8")
    matches = list(pattern.finditer(original))
    assert len(matches) == count, (relative, len(matches))

    def union(match: re.Match[str]) -> str:
        ours, theirs = match.group(1, 2)
        if relative == "src/image_correction/config.py":
            return ours + '        return self\n\n    @model_validator(mode="after")\n' + theirs
        if relative == "tests/unit/test_auto_reference_off_golden.py":
            if ours.startswith("EXPECTED_PROFILE_DIGESTS"):
                return ours
            return (
                ours
                + "\nGEN-QI21 explicitly adds disabled generation client/listener policies.\n"
                + "Parent exports, frozen candidate identity and field attribution are recorded\n"
                + "in tasks/R3_INTEGRATION_TASK.md, Merge round 2. All profile pins bind both\n"
                + "accepted changes; gate fixture pins remain at their original baseline.\n"
            )
        return ours.rstrip() + "\n\n" + theirs.lstrip("\n")

    resolved = pattern.sub(union, original)
    assert not re.search(r"^(<<<<<<<|=======|>>>>>>>)", resolved, re.M), relative
    path.write_text(resolved, encoding="utf-8", newline="\n")
    print(relative)
