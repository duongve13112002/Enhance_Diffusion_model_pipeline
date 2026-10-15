"""Labelled test double of an OCR front: the real supervisor over a fake worker stuck in a batch.

The lifecycle test kills this process hard and checks that the worker does not outlive it. An
idle worker would leave by itself when its input closes; one inside a batch does not read its
input, which is the case the operating-system ownership guard exists for.
Usage: ``python ocr_front_probe.py <project_root>``; prints ``WORKER <pid>`` once the worker
is inside its batch.
"""

from __future__ import annotations

import asyncio
import io
import sys
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import yaml  # noqa: E402
from PIL import Image  # noqa: E402

from image_correction import ocr_supervisor as sup  # noqa: E402
from image_correction.ocr_artifacts import VerifiedWeights  # noqa: E402
from image_correction.ocr_image import PreparedImage  # noqa: E402
from image_correction.ocr_settings import OcrSettings  # noqa: E402
from image_correction.paths import ProjectPaths  # noqa: E402

FAKE = ROOT / "tests" / "support" / "fake_ocr_worker.py"


def verified(_: Path, __: Any) -> VerifiedWeights:
    return VerifiedWeights(root=Path("."), components=())


def _patch() -> None:
    original = sup.worker_init_config
    real_environment = sup.child_environment

    def config(settings: OcrSettings, components: Any, gpu_id: int | None) -> dict[str, Any]:
        built = original(settings, components, gpu_id)
        built["settings"] = {**built["settings"], "mode": "hang"}
        return built

    def environment(**kwargs: Any) -> dict[str, str]:
        built = real_environment(**{**kwargs, "cuda": False})
        built["PYTHONPATH"] = str(ROOT / "src")
        return built

    sup.worker_init_config = config
    sup.child_environment = environment


async def main(root: Path) -> None:
    _patch()
    raw = yaml.safe_load((ROOT / "configs/services/ocr.example.yaml").read_text("utf-8"))["ocr"]
    supervisor = sup.OcrSupervisor(
        OcrSettings.model_validate(raw),
        ProjectPaths(root),
        lease_manager=None,
        base_environment={},
        weights_verifier=verified,
        interpreter=Path(sys.executable),
        script=FAKE,
    )
    await supervisor.start()
    pid = supervisor._children[0].worker_pid
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buffer, format="PNG")
    image = PreparedImage(
        original=(8, 8),
        reader_input=(8, 8),
        frame=cast(Any, None),
        png=buffer.getvalue(),
        sha256="0" * 64,
    )
    batch = asyncio.ensure_future(supervisor.run([image], timeout=600.0, wait_seconds=30.0))
    while not supervisor.snapshot()["slots_busy"]:
        await asyncio.sleep(0.05)
    print(f"WORKER {pid}", flush=True)
    await batch


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
