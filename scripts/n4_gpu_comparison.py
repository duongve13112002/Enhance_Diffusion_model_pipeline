"""Decision 174 exploratory GPU comparison; exactly one variant per invocation."""

from importlib.util import find_spec
from pathlib import Path

spec = find_spec("image_correction")
assert spec is not None and spec.origin is not None
assert Path(spec.origin).parent == Path(__file__).absolute().parents[1] / "src/image_correction"

from image_correction.n4_gpu import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
