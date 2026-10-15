"""R3-PHASE-A0 item b: the managed local VLM asked for text lines with boxes (grounding).

One managed llama-server session of the selected profile (start, use, stop), the same input
conversion as the text reader (``vlm_judge_reader.reader_data_uri``) and one call per
ground-truth image with ``--prompt``. The reply is parsed by ``ocr_positions.parse_grounding``
(normalized ``bbox_2d`` mapped onto ``input_size``); rows follow the ``ocr_readers.py`` shape
(``text`` = the parsed line texts joined, ``lines`` with boxes), so ``score_ocr.py`` and
``ocr_positions.py compare`` read them unchanged. The raw reply and rejected items are kept.
llama.cpp b10883 feeds Qwen-VL projectors through ``mtmd_image_preprocessor_dyn_size``
(aspect-preserving resize to patch-aligned sides, centred padding of at most the rounding
remainder), so normalized coordinates refer to the image sent.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import GpuSampler, load_json, require_inside, sha256_file
from ocr_positions import parse_grounding
from vlm_judge_reader import chat, reader_data_uri


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--image-root", type=Path, required=True, help="root of the GT image paths")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--prompt", required=True, help="grounding instruction sent per image")
    parser.add_argument("--max-tokens", type=int, required=True)
    parser.add_argument("--request-timeout", type=float, required=True)
    parser.add_argument("--gpu-sample-seconds", type=float, required=True)
    parser.add_argument("--max-long-side", type=int, required=True, help="shrink-only cap (px)")
    parser.add_argument(
        "--coordinate-scale", type=float, required=True, help="normalized bbox_2d range"
    )
    args = parser.parse_args(argv)
    if not args.prompt.strip():
        parser.error("--prompt must not be empty")
    if args.max_tokens <= 0 or args.request_timeout <= 0 or args.gpu_sample_seconds <= 0:
        parser.error("--max-tokens, --request-timeout and --gpu-sample-seconds must be positive")
    if args.max_long_side < 1 or args.coordinate_scale <= 0:
        parser.error("--max-long-side and --coordinate-scale must be positive")

    root = args.project_root.resolve(strict=True)
    gt_path = require_inside(root, args.ground_truth)
    image_root = require_inside(root, args.image_root)
    out = require_inside(root, args.output_dir)
    out.mkdir(parents=True, exist_ok=False)
    gt = load_json(gt_path)

    import image_correction
    from image_correction.config import load_runtime_settings
    from image_correction.qwen_service import QwenServerSupervisor, managed_qwen_server_config

    resolved = load_runtime_settings(require_inside(root, args.profile), root)
    vision = resolved.settings.vision
    if vision is None or vision.thinking or vision.sampling_temperature != 0.0:
        raise SystemExit("the profile must set the managed VLM to thinking off and temperature 0")
    config = managed_qwen_server_config(resolved)
    header = {
        "kind": "header",
        "reader": "qwen35_2b_vlm_grounding",
        "image_correction": str(Path(image_correction.__file__).resolve()),
        "profile": str(args.profile),
        "model_alias": vision.model_alias,
        "gguf_sha256": vision.gguf_sha256,
        "ground_truth_sha256": sha256_file(gt_path),
        "temperature": vision.sampling_temperature,
        "prompt": args.prompt,
        "max_tokens": args.max_tokens,
        "max_long_side": args.max_long_side,
        "coordinate_scale": args.coordinate_scale,
    }
    sampler = GpuSampler(args.gpu_sample_seconds)
    summary: dict[str, object] = {"gpu_before": sampler.sample_once()}
    started = time.perf_counter()
    with (
        sampler,
        QwenServerSupervisor(resolved.project_paths, config) as supervisor,
        (out / "grounding.jsonl").open("w", encoding="utf-8", newline="\n") as handle,
    ):
        summary["server_ready_seconds"] = round(time.perf_counter() - started, 3)
        summary["server_pid"] = supervisor.owned_pid
        handle.write(json.dumps(header, ensure_ascii=False) + "\n")
        begin = time.perf_counter()
        for image in gt["images"]:
            path = require_inside(root, image_root / image["path"])
            if sha256_file(path) != image["sha256"]:
                raise SystemExit(f"image hash mismatch: {image['image_id']}")
            uri, input_size = reader_data_uri(path, args.max_long_side)
            try:
                result = chat(
                    supervisor.base_url,
                    vision.model_alias,
                    args.prompt,
                    uri,
                    args.max_tokens,
                    args.request_timeout,
                    vision.sampling_temperature,
                )
                error = None
            except Exception as failure:  # recorded per image; the run continues
                result, error = {"reply": None}, f"{type(failure).__name__}: {failure}"
            reply = result.get("reply") or ""
            lines, rejected = parse_grounding(reply, input_size, args.coordinate_scale)
            row = {
                "kind": "image",
                "image_id": image["image_id"],
                "input_size": input_size,
                "text": "\n".join(str(line["text"]) for line in lines),
                "lines": lines,
                "rejected": rejected,
                "raw_reply": reply,
                "finish_reason": result.get("finish_reason"),
                "usage": result.get("usage"),
                "seconds": result.get("seconds"),
                "error": error,
            }
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
            print(image["image_id"], row["seconds"], len(lines), "lines", flush=True)
        summary["reader_seconds"] = round(time.perf_counter() - begin, 3)
    summary["total_seconds"] = round(time.perf_counter() - started, 3)
    summary["gpu"] = sampler.summary()
    summary["gpu_after_stop"] = sampler.sample_once()
    summary["grounding_sha256"] = sha256_file(out / "grounding.jsonl")
    (out / "summary.json").write_text(
        json.dumps({**header, **summary}, indent=2, ensure_ascii=False), "utf-8", newline="\n"
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
