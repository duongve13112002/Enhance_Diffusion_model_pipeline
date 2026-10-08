"""PM-only explicit acquisition of the approved N4 artifact closure."""

from __future__ import annotations

import argparse
import json
from importlib.util import find_spec
from pathlib import Path

spec = find_spec("image_correction")
assert spec is not None and spec.origin is not None
assert Path(spec.origin).parent == Path(__file__).absolute().parents[1] / "src/image_correction"

from image_correction.bounded_drift_calibration import CalibrationError  # noqa: E402
from image_correction.bounded_drift_scoring import _guard  # noqa: E402
from image_correction.model_artifacts import (  # noqa: E402
    ArtifactBootstrapError,
    ArtifactBootstrapper,
    ArtifactVerificationError,
    DownloadPolicy,
    HuggingFaceHubDownloader,
)
from image_correction.n4_preservation import approved_manifest  # noqa: E402
from image_correction.paths import ProjectPaths  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--code-root", type=Path, required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--manifest-sha256")
    parser.add_argument("--variant", choices=("small", "base", "large", "giant"), required=True)
    parser.add_argument("--lock-timeout-seconds", type=float, required=True)
    parser.add_argument("--stale-lock-seconds", type=float, required=True)
    parser.add_argument("--allow-download", action="store_true")
    args = parser.parse_args()
    try:
        root, code = Path(args.project_root.absolute()), Path(args.code_root.absolute())
        _guard(root, root)
        _guard(code, code)
        manifest = approved_manifest(code, args.manifest, args.manifest_sha256, args.variant)
        verified = ArtifactBootstrapper(
            ProjectPaths(root),
            HuggingFaceHubDownloader(),
            policy=DownloadPolicy(enabled=args.allow_download),
            lock_timeout_seconds=args.lock_timeout_seconds,
            stale_lock_seconds=args.stale_lock_seconds,
        ).ensure(manifest)
    except (
        CalibrationError,
        OSError,
        ValueError,
        ArtifactBootstrapError,
        ArtifactVerificationError,
    ) as error:
        parser.exit(2, f"N4 bootstrap refused: {error}\n")
    print(
        json.dumps(
            {
                "manifest_sha256": verified.manifest_sha256,
                "downloaded": verified.downloaded,
                "destination": manifest.destination,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
