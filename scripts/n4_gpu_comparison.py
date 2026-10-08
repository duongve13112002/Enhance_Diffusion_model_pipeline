"""Decision 174 exploratory GPU comparison; exactly one variant per invocation."""

import runpy
import sys
from importlib.util import find_spec
from pathlib import Path

root = Path(__file__).absolute().parents[1]
# Load only the stdlib preflight before importing any image_correction module.
bootstrap = runpy.run_path(str(root / "src/image_correction/n4_binding.py"))
try:
    bootstrap["preimport"](sys.argv[1:], root)
except (ValueError, OSError) as error:
    raise SystemExit(f"N4 pre-import binding refused: {error}") from error

spec = find_spec("image_correction")
assert spec is not None and spec.origin is not None
assert Path(spec.origin).parent == root / "src/image_correction"

from image_correction.n4_gpu import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
