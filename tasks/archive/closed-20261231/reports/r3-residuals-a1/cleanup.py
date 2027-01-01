"""Remove only this task's scratch, without traversing links or inspecting credentials."""

from __future__ import annotations

import json
import os
import shutil
import stat

from check import REPORTS, ROOT, SCRATCH


def main() -> None:
    target = SCRATCH.absolute()
    assert target == ROOT / ".tmp/r3-residuals-a1"
    assert target.resolve() == target and target.is_relative_to(ROOT.resolve())
    assert not target.is_symlink() and not target.is_junction()
    files = 0
    bytes_count = 0
    links = 0
    pending = [target]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.name == ".secrets":
                    continue  # Never inspect generated credentials, including names inside.
                observed = entry.stat(follow_symlinks=False)
                if getattr(observed, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    links += 1
                elif stat.S_ISDIR(observed.st_mode):
                    pending.append(directory / entry.name)
                else:
                    files += 1
                    bytes_count += observed.st_size
    # CPython 3.12.10 shutil uses the symlinks-as-files walk mode: Windows
    # junctions/symlinks are unlinked, and their targets are never traversed.
    shutil.rmtree(target)
    result = {
        "target": target.as_posix(),
        "removed": not target.exists(),
        "known_files": files,
        "reclaimed_bytes_lower_bound": bytes_count,
        "reparse_entries_not_traversed": links,
        "credential_directories_not_inspected": True,
    }
    (REPORTS / "cleanup.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
