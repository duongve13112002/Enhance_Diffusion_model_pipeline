"""R3-PHASE-A0 items a and b: the managed local VLM as rubric judge and as text reader.

One managed llama-server session of the selected profile (start, use, stop): first the
frozen rubric (``evaluation-data/r3-a0/rubric-v1.json``, sha256 checked against
``--rubric-sha256``) on its 16 images, one call per question; then the text reader on the
ground-truth images. Judge answers are never user judgement; agreement stays ``not_run``
until the user labels the page. Output: ``judge.jsonl``, ``reader.jsonl``, ``summary.json``.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (
    VLM_READER_FORMAT,
    GpuSampler,
    decode_vlm_transcription,
    load_json,
    require_inside,
    sha256_file,
    target_size,
)

ANSWERS = ("pass", "fail", "unsure")

# Evaluation prompt of the reader (part of this measurement's identity, recorded in output).
READER_PROMPT = (
    "Return only a JSON array of strings. Transcribe every readable line exactly as written, "
    "keeping diacritics, with one string per line. Return an empty array if no text is readable."
)


def parse_answer(reply: str | None) -> str:
    """Rubric parse rule: first token, lower-cased, punctuation stripped; else ``unparsed``."""

    if not reply:
        return "unparsed"
    words = reply.split()
    token = words[0].strip(".,:;!?\"'()[]*").casefold() if words else ""
    return token if token in ANSWERS else "unparsed"


def judge_questions(rubric: dict) -> list[dict]:
    """Expand the rubric into one call per (image, requirement) plus one quality call."""

    protocol = rubric["judge_protocol"]
    items = []
    for image in rubric["images"]:
        case = rubric["cases"][image["case"]]
        for index, requirement in enumerate(case["requirements"]):
            items.append(
                {
                    "image_id": image["image_id"],
                    "question_id": f"r{index + 1}",
                    "requirement": requirement,
                    "prompt": protocol["question_template"].format(requirement=requirement),
                }
            )
        items.append(
            {
                "image_id": image["image_id"],
                "question_id": "quality",
                "requirement": "no major visual defect",
                "prompt": protocol["quality_template"],
            }
        )
    return items


# Decoded format -> data-URI media type (protocol-bound: the managed llama-server answered
# HTTP 400 to WebP data URIs in this task's first run, so only PNG and JPEG pass unchanged).
_MEDIA_TYPES = {"PNG": "image/png", "JPEG": "image/jpeg"}


def image_data_uri(path: Path) -> str:
    """Media type from the decoded content, not the file name (the platform MIME table
    of Python 3.12 on Windows has no ``.webp``)."""

    from PIL import Image

    with Image.open(path) as opened:
        media = _MEDIA_TYPES.get(str(opened.format))
    if media is None:
        raise ValueError(f"unsupported image type for {path.name}")
    return f"data:{media};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def reader_data_uri(path: Path, max_long_side: int) -> tuple[str, list[int]]:
    """Reader input: the original PNG/JPEG bytes; otherwise a PNG copy, shrunk only above
    ``max_long_side`` (other formats keep their pixels, lossless)."""

    from PIL import Image

    with Image.open(path) as opened:
        size = target_size(opened.width, opened.height, max_long_side)
        if size == opened.size and str(opened.format) in _MEDIA_TYPES:
            return image_data_uri(path), list(size)
        converted = opened.convert("RGB")
        if size != opened.size:
            converted = converted.resize(size, Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    converted.save(buffer, format="PNG")
    return f"data:image/png;base64,{base64.b64encode(buffer.getvalue()).decode('ascii')}", list(
        size
    )


def chat(
    base_url: str,
    model: str,
    prompt: str,
    image_uri: str,
    max_tokens: int,
    timeout: float,
    temperature: float,
) -> dict:
    body = {
        "model": model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": image_uri}},
                    {"type": "text", "text": prompt},
                ],
            }
        ],
    }
    request = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    begin = time.perf_counter()
    with urllib.request.urlopen(request, timeout=timeout) as response:  # loopback only
        payload = json.loads(response.read().decode("utf-8"))
    seconds = time.perf_counter() - begin
    choice = payload["choices"][0]
    return {
        "reply": choice["message"].get("content"),
        "finish_reason": choice.get("finish_reason"),
        "usage": payload.get("usage"),
        "seconds": round(seconds, 3),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--rubric", type=Path, required=True)
    parser.add_argument("--rubric-sha256", required=True)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--image-root", type=Path, required=True, help="root of the GT image paths")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--judge-max-tokens", type=int, required=True)
    parser.add_argument("--reader-max-tokens", type=int, required=True)
    parser.add_argument("--request-timeout", type=float, required=True)
    parser.add_argument("--gpu-sample-seconds", type=float, required=True)
    parser.add_argument(
        "--reader-max-long-side", type=int, required=True, help="shrink-only cap (px)"
    )
    args = parser.parse_args(argv)
    if min(args.judge_max_tokens, args.reader_max_tokens) <= 0 or args.request_timeout <= 0:
        parser.error("token caps and timeout must be positive")
    if args.gpu_sample_seconds <= 0 or args.reader_max_long_side < 1:
        parser.error("--gpu-sample-seconds and --reader-max-long-side must be positive")

    root = args.project_root.resolve(strict=True)
    rubric_path = require_inside(root, args.rubric)
    if sha256_file(rubric_path) != args.rubric_sha256:
        raise SystemExit("rubric sha256 does not match the frozen value; item a is invalid")
    gt_path = require_inside(root, args.ground_truth)
    image_root = require_inside(root, args.image_root)
    out = require_inside(root, args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    rubric = load_json(rubric_path)
    gt = load_json(gt_path)

    import image_correction
    from image_correction.config import load_runtime_settings
    from image_correction.qwen_service import QwenServerSupervisor, managed_qwen_server_config

    resolved = load_runtime_settings(require_inside(root, args.profile), root)
    vision = resolved.settings.vision
    # The frozen rubric fixes the judge reader: thinking off, temperature 0.
    if vision is None or vision.thinking or vision.sampling_temperature != 0.0:
        raise SystemExit("the profile must set the managed VLM to thinking off and temperature 0")
    temperature = vision.sampling_temperature
    config = managed_qwen_server_config(resolved)
    rubric_images = {
        image["image_id"]: require_inside(root, root / image["path"]) for image in rubric["images"]
    }
    for image in rubric["images"]:
        path = rubric_images[image["image_id"]]
        if not path.is_file():
            raise SystemExit(f"rubric image missing: {image['image_id']}")
    summary: dict = {
        "image_correction": str(Path(image_correction.__file__).resolve()),
        "profile": str(args.profile),
        "model_alias": vision.model_alias,
        "gguf_sha256": vision.gguf_sha256,
        "rubric_sha256": args.rubric_sha256,
        "ground_truth_sha256": sha256_file(gt_path),
        "temperature": temperature,
        "reader_prompt": READER_PROMPT,
        "reader_format": VLM_READER_FORMAT,
        "judge_max_tokens": args.judge_max_tokens,
        "reader_max_tokens": args.reader_max_tokens,
        "reader_max_long_side": args.reader_max_long_side,
    }
    sampler = GpuSampler(args.gpu_sample_seconds)
    summary["gpu_before"] = sampler.sample_once()
    started = time.perf_counter()
    with sampler, QwenServerSupervisor(resolved.project_paths, config) as supervisor:
        summary["server_ready_seconds"] = round(time.perf_counter() - started, 3)
        base_url = supervisor.base_url
        summary["server_pid"] = supervisor.owned_pid
        uris = {image_id: image_data_uri(path) for image_id, path in rubric_images.items()}
        hashes = {image_id: sha256_file(path) for image_id, path in rubric_images.items()}
        judge_begin = time.perf_counter()
        with (out / "judge.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
            for item in judge_questions(rubric):
                try:
                    result = chat(
                        base_url,
                        vision.model_alias,
                        item["prompt"],
                        uris[item["image_id"]],
                        args.judge_max_tokens,
                        args.request_timeout,
                        temperature,
                    )
                    error = None
                except Exception as failure:  # recorded; counted as unsure by the rubric
                    result, error = {"reply": None}, f"{type(failure).__name__}: {failure}"
                row = {
                    **item,
                    **result,
                    "image_sha256": hashes[item["image_id"]],
                    "answer": parse_answer(result.get("reply")),
                    "error": error,
                }
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        summary["judge_seconds"] = round(time.perf_counter() - judge_begin, 3)
        reader_begin = time.perf_counter()
        with (out / "reader.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
            for image in gt["images"]:
                path = require_inside(root, image_root / image["path"])
                if sha256_file(path) != image["sha256"]:
                    raise SystemExit(f"image hash mismatch: {image['image_id']}")
                uri, input_size = reader_data_uri(path, args.reader_max_long_side)
                try:
                    result = chat(
                        base_url,
                        vision.model_alias,
                        READER_PROMPT,
                        uri,
                        args.reader_max_tokens,
                        args.request_timeout,
                        temperature,
                    )
                    error = None
                except Exception as failure:
                    result, error = {"reply": None}, f"{type(failure).__name__}: {failure}"
                row = {
                    "kind": "image",
                    "image_id": image["image_id"],
                    "input_size": input_size,
                    "reader_format": VLM_READER_FORMAT,
                    "transcription": decode_vlm_transcription(
                        result.get("reply"), result.get("finish_reason")
                    ),
                    **result,
                    "error": error,
                }
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        summary["reader_seconds"] = round(time.perf_counter() - reader_begin, 3)
    summary["total_seconds"] = round(time.perf_counter() - started, 3)
    summary["gpu"] = sampler.summary()
    summary["gpu_after_stop"] = sampler.sample_once()
    (out / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n"
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
