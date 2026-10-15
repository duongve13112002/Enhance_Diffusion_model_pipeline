"""R3-PHASE-A0 item b: run one OCR reader on the ground-truth images (CPU, decision 347).

Runs inside a reader's own venv (``.venv-ocr-surya`` or ``.venv-ocr-paddle``), never the
project ``.venv``, and imports nothing from ``image_correction``. Every cache and temp
variable must already point inside the project root; the script refuses to start otherwise,
so no library can populate the user home. Output: one JSON line per image with the raw text,
per-line boxes where the reader returns them (Surya; PaddleOCR-VL's OCR task has none), wall
time and reader identity; scoring is a separate step (``score_ocr.py``).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from common import load_json, require_inside, sha256_file, target_size

# Variables a reader library may use for caches or temp files; each must be set inside the
# project root before any reader import (section 6). Surya adds MODEL_CACHE_DIR.
_CACHE_VARIABLES = ("HF_HOME", "HF_HUB_CACHE", "XDG_CACHE_HOME", "TORCH_HOME", "TEMP", "TMP")


def check_environment(root: Path, reader: str) -> dict[str, str]:
    names = _CACHE_VARIABLES + (("MODEL_CACHE_DIR",) if reader == "surya" else ())
    checked = {}
    for name in names:
        value = os.environ.get(name)
        if not value:
            raise SystemExit(f"{name} must be set inside the project root before a reader run")
        checked[name] = str(require_inside(root, Path(value)))
    if os.environ.get("HF_HUB_OFFLINE") != "1":
        raise SystemExit("HF_HUB_OFFLINE=1 is required: weights are read from models/ only")
    return checked


def surya_reader(args: argparse.Namespace):
    if os.environ.get("TORCH_DEVICE") != args.device:
        raise SystemExit("TORCH_DEVICE must equal --device for Surya")
    from surya.detection import DetectionPredictor
    from surya.foundation import FoundationPredictor
    from surya.recognition import RecognitionPredictor

    foundation = FoundationPredictor()
    recognition = RecognitionPredictor(foundation)
    detection = DetectionPredictor()

    def read(image) -> tuple[str, list[dict[str, object]], dict[str, object]]:
        (result,) = recognition([image], det_predictor=detection, sort_lines=True)
        text = "\n".join(line.text for line in result.text_lines)
        return text, line_records(result.text_lines), {}

    return read


def line_records(text_lines) -> list[dict[str, object]]:
    """Surya 0.17.1 ``TextLine`` fields (``surya/recognition/schema.py:10-35``,
    ``surya/common/polygon.py:10-57``): text, a 4-point polygon and its bbox, page-relative
    in the pixels of the image passed in (``recognition/__init__.py:466-522``), confidence."""

    return [
        {
            "text": line.text,
            "polygon": [[round(x, 2), round(y, 2)] for x, y in line.polygon],
            "bbox": [round(value, 2) for value in line.bbox],
            "confidence": None if line.confidence is None else round(line.confidence, 4),
        }
        for line in text_lines
    ]


def paddle_reader(args: argparse.Namespace):
    import torch
    from PIL import Image
    from transformers import AutoModelForImageTextToText, AutoProcessor

    model_dir = str(args.model_dir)
    processor = AutoProcessor.from_pretrained(model_dir, local_files_only=True)
    model = AutoModelForImageTextToText.from_pretrained(
        model_dir, local_files_only=True, dtype=torch.float32
    ).to(args.device)
    model.eval()

    # Model card (README:178-228): Spotting doubles an image whose sides are both under 1500 px
    # and raises the processor pixel cap; LOC tokens are not special, LOC_BEGIN/SEP/END are, so
    # Spotting output is decoded raw. ``generation_config.json`` sets ``use_cache: false``;
    # the model supports a KV cache (``modeling_paddleocr_vl.py:524, 1422-1443``). The card's
    # ``image_processor.min_pixels`` is ``size["shortest_edge"]`` in transformers 5.19
    # (``image_processing_paddleocr_vl.py:289-290``).
    minimum = processor.image_processor.size["shortest_edge"]
    size = {"shortest_edge": minimum, "longest_edge": args.max_pixels}

    def read(image) -> tuple[str, None, dict[str, object]]:
        if args.upscale_below and max(image.size) < args.upscale_below:
            image = image.resize((image.width * 2, image.height * 2), Image.Resampling.LANCZOS)
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": image},
                    {"type": "text", "text": args.task_prompt},
                ],
            }
        ]
        inputs = processor.apply_chat_template(
            messages,
            add_generation_prompt=True,
            tokenize=True,
            return_dict=True,
            return_tensors="pt",
            processor_kwargs={"images_kwargs": {"size": size}},
        ).to(args.device)
        begin = time.perf_counter()
        with torch.inference_mode():
            output = model.generate(
                **inputs,
                max_new_tokens=args.max_new_tokens,
                max_time=args.max_seconds,
                use_cache=args.use_cache == "true",
                do_sample=False,
            )
        seconds = time.perf_counter() - begin
        generated = output[0][inputs["input_ids"].shape[-1] :]
        ended = bool(len(generated)) and int(generated[-1]) == processor.tokenizer.eos_token_id
        stop = (
            "eos" if ended else "token_cap" if len(generated) >= args.max_new_tokens else "time_cap"
        )
        # OCR mode returns text only; Spotting positions are parsed later (``ocr_positions.py``).
        text = processor.decode(generated, skip_special_tokens=args.decode == "text").strip()
        facts = {
            "model_input_size": list(image.size),
            "image_grid_thw": inputs["image_grid_thw"][0].tolist(),  # 14 px patches seen
            "generated_tokens": len(generated),
            "generate_seconds": round(seconds, 3),
            "stop": stop,
        }
        return text, None, facts

    return read


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reader", choices=("surya", "paddleocr_vl"), required=True)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--image-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--device", required=True)
    parser.add_argument(
        "--max-long-side", type=int, required=True, help="shrink-only input cap (px)"
    )
    parser.add_argument("--model-dir", type=Path, help="paddleocr_vl: pinned local snapshot")
    parser.add_argument("--task-prompt", help="paddleocr_vl: model-card task prompt, e.g. 'OCR:'")
    parser.add_argument("--max-new-tokens", type=int, help="paddleocr_vl: generation cap")
    parser.add_argument("--max-seconds", type=float, help="paddleocr_vl: generate wall cap (s)")
    parser.add_argument("--max-pixels", type=int, help="paddleocr_vl: processor pixel cap")
    parser.add_argument(
        "--upscale-below", type=int, help="paddleocr_vl: double images under this side (0: off)"
    )
    parser.add_argument("--use-cache", choices=("true", "false"), help="paddleocr_vl: KV cache")
    parser.add_argument(
        "--decode", choices=("text", "raw"), help="paddleocr_vl: drop or keep special tokens"
    )
    parser.add_argument(
        "--image-id", action="append", help="only these ground-truth images (default: all)"
    )
    args = parser.parse_args(argv)

    if args.max_long_side < 1:
        parser.error("--max-long-side must be positive")
    root = args.project_root.resolve(strict=True)
    env = check_environment(root, "surya" if args.reader == "surya" else "paddle")
    ground_truth = require_inside(root, args.ground_truth)
    image_root = require_inside(root, args.image_root)
    output = require_inside(root, args.output)
    if args.reader == "paddleocr_vl":
        needed = (args.model_dir, args.task_prompt, args.max_new_tokens, args.max_seconds)
        needed += (args.max_pixels, args.upscale_below, args.use_cache, args.decode)
        if any(value is None for value in needed) or not args.task_prompt:
            parser.error(
                "paddleocr_vl needs --model-dir, --task-prompt, --max-new-tokens, --max-seconds, "
                "--max-pixels, --upscale-below, --use-cache and --decode"
            )
        if min(args.max_new_tokens, args.max_seconds, args.max_pixels) <= 0:
            parser.error("--max-new-tokens, --max-seconds and --max-pixels must be positive")
        if args.upscale_below < 0:
            parser.error("--upscale-below must be 0 (off) or positive")
        args.model_dir = require_inside(root, args.model_dir)

    from PIL import Image

    started = time.perf_counter()
    read = surya_reader(args) if args.reader == "surya" else paddle_reader(args)
    load_seconds = time.perf_counter() - started
    gt = load_json(ground_truth)
    images = gt["images"]
    if args.image_id:
        unknown = sorted(set(args.image_id) - {image["image_id"] for image in images})
        if unknown:
            raise SystemExit(f"--image-id not in the ground truth: {unknown}")
        images = [image for image in images if image["image_id"] in args.image_id]
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="\n") as handle:
        header = {
            "kind": "header",
            "reader": args.reader,
            "device": args.device,
            "task_prompt": args.task_prompt,
            "max_new_tokens": args.max_new_tokens,
            "max_seconds": args.max_seconds,
            "max_pixels": args.max_pixels,
            "upscale_below": args.upscale_below,
            "use_cache": args.use_cache,
            "decode": args.decode,
            "image_ids": args.image_id,
            "max_long_side": args.max_long_side,
            "model_dir": None if args.model_dir is None else str(args.model_dir),
            "ground_truth_sha256": sha256_file(ground_truth),
            "load_seconds": round(load_seconds, 3),
            "environment": env,
            "python": sys.version.split()[0],
        }
        handle.write(json.dumps(header, ensure_ascii=False) + "\n")
        for image in images:
            path = require_inside(root, image_root / image["path"])
            if sha256_file(path) != image["sha256"]:
                raise SystemExit(f"image hash mismatch: {image['image_id']}")
            with Image.open(path) as opened:
                rgb = opened.convert("RGB")
            size = target_size(rgb.width, rgb.height, args.max_long_side)
            if size != rgb.size:
                rgb = rgb.resize(size, Image.Resampling.LANCZOS)
            begin = time.perf_counter()
            try:
                (text, lines, facts), error = read(rgb), None
            except Exception as failure:  # recorded per image; the run continues
                text, lines, facts = None, None, {}
                error = f"{type(failure).__name__}: {failure}"
            row = {
                "kind": "image",
                "image_id": image["image_id"],
                "input_size": list(rgb.size),
                "text": text,
                "lines": lines,  # per-line boxes in input_size pixels, or None (no positions)
                "error": error,
                "seconds": round(time.perf_counter() - begin, 3),
                **facts,
            }
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
            print(image["image_id"], row["seconds"], "error" if error else "ok", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
