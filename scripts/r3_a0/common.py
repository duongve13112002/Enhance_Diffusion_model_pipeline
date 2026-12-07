"""Shared helpers for the R3-PHASE-A0 measurement scripts (decisions 340-352; R-261, R-262).

Standard library only, so the OCR reader venvs and the project ``.venv`` can both load it
by path. Nothing here decides a pass: the helpers parse the user's prompt set, normalise
text for the decision-347 lenient and strict modes, and compute rank metrics.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

# Edit sources named by the user's note (section III and the extra set V); protocol-bound to
# the prompt set layout, not a deployment choice.
EDIT_SOURCES: Mapping[str, str] = {
    "a": "generate_image/co_gai_ao_dai.jpg",
    "b": "generate_image/be_trai.webp",
    "c": "generate_image/4_thieu_nien.jpg",
}

_NUMBERED = re.compile(r"^\s*(\d+)\s*[.,]\s*(.+?)\s*$")
_SUBSECTION = re.compile(r"^\s*([a-d])\)\s*")
_GRADER_NOTE = re.compile(r"\s*\([^()]*\)\s*$")
_VD_PROMPT = re.compile(r"Prompt:\s*(.+)$")


class PromptSetError(ValueError):
    """The prompt files do not have the expected section layout."""


@dataclass(frozen=True, slots=True)
class PromptCase:
    case_id: str
    flow: str  # "generation" or "edit"
    text: str
    source_image: str | None  # relative to the data root; None when no source exists


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def require_inside(root: Path, path: Path) -> Path:
    """Resolve ``path`` and refuse it unless it stays inside ``root`` (section 6)."""

    resolved_root = root.resolve(strict=True)
    resolved = path.resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise ValueError(f"path is outside the project root: {path}")
    return resolved


def resolve_in_root(root: Path, path: Path) -> Path:
    """``path`` read against ``root`` (never the working directory), refused outside it.

    An absolute path is taken as it is; a relative one is joined to the project root. Links and
    junctions are resolved before the containment check (section 6).
    """

    resolved_root = root.resolve(strict=True)
    return require_inside(resolved_root, path if path.is_absolute() else resolved_root / path)


def target_size(width: int, height: int, max_long_side: int) -> tuple[int, int]:
    """Shrink-only size keeping the aspect ratio; never enlarges an image."""

    if width < 1 or height < 1 or max_long_side < 1:
        raise ValueError("sizes must be positive")
    long_side = max(width, height)
    if long_side <= max_long_side:
        return width, height
    scale = max_long_side / long_side
    return max(1, round(width * scale)), max(1, round(height * scale))


def strip_grader_note(line: str) -> str:
    """Drop the trailing parenthesised grader note of the extra set (never sent to a model)."""

    return _GRADER_NOTE.sub("", line).strip()


def _section(line: str) -> str | None:
    stripped = line.strip()
    for name in ("III.", "II.", "IV.", "V.", "I."):
        if stripped.startswith(name):
            return name.rstrip(".")
    return None


def parse_prompt_set(note_text: str, extra_text: str) -> list[PromptCase]:
    """Parse sections II and III of ``note.txt`` and IV and V of ``extra_cases.txt``."""

    cases: list[PromptCase] = []
    for text, sections in ((note_text, {"II", "III"}), (extra_text, {"IV", "V"})):
        section: str | None = None
        sub: str | None = None
        for raw in text.splitlines():
            found = _section(raw)
            if found is not None:
                section, sub = found, None
                continue
            if section not in sections:
                continue
            sub_match = _SUBSECTION.match(raw)
            if sub_match is not None:
                sub = sub_match.group(1)
                continue
            numbered = _NUMBERED.match(raw)
            if numbered is None:
                continue
            index, body = numbered.group(1), numbered.group(2)
            if section in {"II", "IV"}:
                body = strip_grader_note(body) if section == "IV" else body
                cases.append(PromptCase(f"{section}.{index}", "generation", body, None))
                continue
            if sub is None:
                raise PromptSetError(f"edit prompt outside a subsection: {raw!r}")
            if section == "V":
                body = strip_grader_note(body)
            if sub == "d":
                prompt = _VD_PROMPT.search(body)
                if prompt is None:
                    raise PromptSetError(f"V.d line has no 'Prompt:' field: {raw!r}")
                cases.append(PromptCase(f"V.d.{index}", "edit", prompt.group(1).strip(), None))
                continue
            if sub not in EDIT_SOURCES:
                raise PromptSetError(f"unknown edit subsection {sub!r}")
            cases.append(PromptCase(f"{section}.{sub}.{index}", "edit", body, EDIT_SOURCES[sub]))
    ids = [case.case_id for case in cases]
    if len(ids) != len(set(ids)):
        raise PromptSetError("duplicate case ids in the prompt set")
    return cases


def load_prompt_set(data_root: Path) -> list[PromptCase]:
    note = (data_root / "note.txt").read_text(encoding="utf-8")
    extra = (data_root / "extra_cases.txt").read_text(encoding="utf-8")
    return parse_prompt_set(note, extra)


def normalize_lenient(text: str) -> str:
    """Decision 347 lenient form: no diacritics, case, spacing or punctuation."""

    decomposed = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    letters = (ch for ch in decomposed if not unicodedata.combining(ch))
    return "".join(ch for ch in "".join(letters).casefold() if ch.isalnum())


def normalize_strict(text: str) -> str:
    """Strict form: exact characters after NFC and whitespace collapsing."""

    return " ".join(unicodedata.normalize("NFC", text).split())


def line_found(expected: str, reader_text: str, mode: str) -> bool:
    if mode == "lenient":
        needle = normalize_lenient(expected)
        return bool(needle) and needle in normalize_lenient(reader_text)
    if mode == "strict":
        needle = normalize_strict(expected)
        return bool(needle) and needle in normalize_strict(reader_text)
    raise ValueError(f"unknown text mode {mode!r}")


def levenshtein(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def similarity(a: str, b: str) -> float:
    """1 - Levenshtein distance / longer length (1.0 for two empty strings)."""

    return 1.0 if not a and not b else 1 - levenshtein(a, b) / max(len(a), len(b))


_READER_LINE_BREAK = re.compile(r"\n|<br\s*/?>", re.IGNORECASE)
_READER_MARKUP = re.compile(r"</?[a-zA-Z][^<>]*>")  # Surya's inline <b>, <i>, <sup> tags
VLM_READER_FORMAT = "r3-a0-vlm-ocr-lines-v2"
type ReaderText = str | tuple[str, ...]


def decode_vlm_transcription(reply: object, finish_reason: object) -> list[str] | None:
    """Decode a completed reply. An empty array confirms that no text was read."""

    if finish_reason != "stop" or not isinstance(reply, str):
        return None
    try:
        lines = json.loads(reply)
    except (ValueError, RecursionError):
        return None
    if not isinstance(lines, list) or any(
        not isinstance(line, str) or not line.strip() or line.splitlines() != [line]
        for line in lines
    ):
        return None
    return lines


def reader_lines(text: ReaderText) -> list[str]:
    """Read structured lines verbatim and split older text into nonempty lines."""

    if isinstance(text, tuple):
        return list(text)
    parts = (_READER_MARKUP.sub("", part).strip() for part in _READER_LINE_BREAK.split(text))
    return [part for part in parts if part]


def _mode_form(mode: str) -> Callable[[str], str]:
    form = {"lenient": normalize_lenient, "strict": normalize_strict}.get(mode)
    if form is None:
        raise ValueError(f"unknown text mode {mode!r}")
    return form


def match_lines(
    expected: Sequence[str], lines: Sequence[str], mode: str
) -> list[tuple[int, int, int, float]]:
    """One-to-one text matching of ground-truth lines to reader lines.

    A candidate is a minimal contiguous run ``lines[start:end]`` (joined by a space, so a line
    the reader split still counts) that contains ground-truth line ``expected[g]`` in ``mode``.
    Candidates are taken greedily by descending similarity of the normalised forms, then
    shorter run, ground-truth index and start; each ground-truth line takes at most one run and
    each reader line serves at most one ground-truth line, so one reading never satisfies two
    copies. Greedy, not a maximum matching. Returns ``(g, start, end, similarity)`` sorted by g.
    """

    form = _mode_form(mode)
    candidates: list[tuple[float, int, int, int]] = []
    whole = " ".join(lines)
    for g, text in enumerate(expected):
        if not line_found(text, whole, mode):
            continue
        for start in range(len(lines)):
            for end in range(start + 1, len(lines) + 1):
                joined = " ".join(lines[start:end])
                if not line_found(text, joined, mode):
                    continue
                if end - start == 1 or not line_found(text, " ".join(lines[start + 1 : end]), mode):
                    candidates.append((similarity(form(text), form(joined)), g, start, end))
                break
    candidates.sort(key=lambda c: (-c[0], c[3] - c[2], c[1], c[2]))
    used_expected: set[int] = set()
    used_lines: set[int] = set()
    matches: list[tuple[int, int, int, float]] = []
    for score, g, start, end in candidates:
        run = set(range(start, end))
        if g in used_expected or run & used_lines:
            continue
        used_expected.add(g)
        used_lines |= run
        matches.append((g, start, end, score))
    return sorted(matches)


def scoring_units(lines: Sequence[Mapping[str, object]], mode: str) -> list[Mapping[str, object]]:
    """The certain lines of one image, with ``repeated_pattern`` copies counted once per text.

    PM ruling (step 36): a repeated pattern is one unit per distinct text per image ("GATEXCO
    20 detected"), never one per copy; a copy whose ``mode`` form equals another unit's text in
    the image (a v2 line or an earlier copy) adds nothing. Lines without the flag are untouched.
    "Distinct" follows ``mode``: strict keeps case variants ("CO 20", "co 20") as two texts.
    """

    form = _mode_form(mode)
    certain = [line for line in lines if line[mode] == "certain"]
    units = [line for line in certain if not line.get("repeated_pattern")]
    seen = {form(str(line["text"])) for line in units}
    for line in certain:
        if line.get("repeated_pattern") and form(str(line["text"])) not in seen:
            seen.add(form(str(line["text"])))
            units.append(line)
    return units


def repeated_reader_lines(text: ReaderText) -> list[dict[str, object]]:
    """Reader lines output more than once in one image (a decode loop shows here), most first."""

    counts: dict[str, int] = {}
    for line in reader_lines(text):
        counts[line] = counts.get(line, 0) + 1
    repeats = [{"text": line, "count": n} for line, n in counts.items() if n > 1]
    return sorted(repeats, key=lambda row: (-row["count"], row["text"]))  # type: ignore[operator]


def score_reader(
    ground_truth: Mapping[str, object],
    outputs: Mapping[str, ReaderText],
    mode: str,
    *,
    unverifiable: Collection[str] = (),
    no_text: Collection[str] = (),
) -> dict[str, object]:
    """Score certain lines, including those whose reader evidence is unverifiable.

    Matching is one-to-one and text-only (``match_lines``): readers without boxes (Paddle, the
    VLM text run) are scored by the same rule as boxed readers. Repeated-pattern lines count
    once per distinct text per image (``scoring_units``).
    """

    per_image: list[dict[str, object]] = []
    found_total = scored_total = unverifiable_lines = 0
    unverifiable_images: list[str] = []
    images = ground_truth["images"]
    assert isinstance(images, list)
    for image in images:
        image_id = image["image_id"]
        lines = scoring_units(image["lines"], mode)
        ambiguous = image_id in unverifiable
        if not lines and not ambiguous:
            continue
        text = outputs.get(image_id)
        if ambiguous:
            status = "unverifiable"
            unverifiable_images.append(image_id)
            unverifiable_lines += len(lines)
        elif image_id in no_text:
            status = "no_text"
        else:
            status = "text" if text is not None else "missing"
        read = reader_lines(text) if status == "text" and text is not None else []
        matches = match_lines([line["text"] for line in lines], read, mode)
        hit = {g for g, _, _, _ in matches}
        found_total += len(matches)
        scored_total += len(lines)
        per_image.append(
            {
                "image_id": image_id,
                "scored_lines": len(lines),
                "found": len(matches),
                "missed": [line["text"] for g, line in enumerate(lines) if g not in hit],
                "matches": [
                    {
                        "ground_truth": lines[g]["text"],
                        "reader": " ".join(read[start:end]),
                        "similarity": round(score, 3),
                    }
                    for g, start, end, score in matches
                ],
                "output_present": status != "missing",
                "status": status,
            }
        )
    return {
        "mode": mode,
        "scored_lines": scored_total,
        "found": found_total,
        "images_in_ground_truth": len(images),
        "unverifiable_images": sorted(unverifiable_images),
        "unverifiable_lines": unverifiable_lines,
        "line_recall": None if scored_total == 0 else found_total / scored_total,
        "images": per_image,
    }


def parse_gold(spec: str) -> tuple[tuple[str, ...], ...]:
    """``a, b|c`` -> ((a,), (b, c)); ``none`` -> ()."""

    if spec.strip() == "none":
        return ()
    groups = []
    for part in spec.split(","):
        options = tuple(option.strip() for option in part.split("|") if option.strip())
        if not options:
            raise ValueError(f"empty gold group in {spec!r}")
        groups.append(options)
    return tuple(groups)


def rank_metrics(
    ranked: Sequence[tuple[str, float]],
    gold: Sequence[Sequence[str]],
    forbid: Iterable[str],
    ks: Sequence[int],
) -> dict[str, object]:
    """Recall@k over gold groups, reciprocal rank, margin and forbidden hits for one query."""

    order = [name for name, _ in ranked]
    scores = dict(ranked)
    forbidden = set(forbid)
    result: dict[str, object] = {"top": order[:3], "top_score": ranked[0][1] if ranked else None}
    if gold:
        group_ranks = [min(order.index(name) for name in group if name in scores) for group in gold]
        result["recall_at"] = {
            str(k): sum(rank < k for rank in group_ranks) / len(gold) for k in ks
        }
        result["reciprocal_rank"] = 1.0 / (min(group_ranks) + 1)
        gold_names = {name for group in gold for name in group}
        best_gold = max(scores[name] for name in gold_names if name in scores)
        others = [score for name, score in ranked if name not in gold_names]
        result["margin"] = None if not others else best_gold - max(others)
    k_max = max(ks)
    result["forbid_hits"] = sorted(name for name in order[:k_max] if name in forbidden)
    return result


def load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_gpu_sample(line: str) -> dict[str, float] | None:
    """One ``nvidia-smi`` CSV row (memory.used MiB, temperature C, utilization %)."""

    parts = [part.strip() for part in line.split(",")]
    if len(parts) != 3:
        return None
    try:
        used, temperature, utilization = (float(part) for part in parts)
    except ValueError:
        return None
    return {"memory_used_mib": used, "temperature_c": temperature, "utilization_pct": utilization}


class GpuSampler:
    """Background ``nvidia-smi`` poller recording peak VRAM and temperature of GPU 0.

    Observation only: it never sets a device or limit. When ``nvidia-smi`` is absent the
    summary says ``unavailable`` instead of inventing a value.
    """

    _QUERY = (
        "--query-gpu=memory.used,temperature.gpu,utilization.gpu",
        "--format=csv,noheader,nounits",
    )

    def __init__(self, interval_seconds: float, gpu_index: int = 0) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")
        self._interval = interval_seconds
        self._gpu_index = gpu_index
        self._executable = shutil.which("nvidia-smi")
        self._samples: list[dict[str, float]] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def sample_once(self) -> dict[str, float] | None:
        if self._executable is None:
            return None
        completed = subprocess.run(
            [self._executable, f"--id={self._gpu_index}", *self._QUERY],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # decision 756; 0 off Windows
        )
        lines = completed.stdout.strip().splitlines()
        return parse_gpu_sample(lines[0]) if completed.returncode == 0 and lines else None

    def _run(self) -> None:
        while not self._stop.is_set():
            sample = self.sample_once()
            if sample is not None:
                sample["t"] = time.monotonic()
                self._samples.append(sample)
            self._stop.wait(self._interval)

    def __enter__(self) -> GpuSampler:
        self._thread = threading.Thread(target=self._run, name="gpu-sampler", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=15)

    def summary(self) -> dict[str, object]:
        if self._executable is None:
            return {"status": "unavailable", "reason": "nvidia-smi not found"}
        if not self._samples:
            return {"status": "no_samples"}
        return {
            "status": "sampled",
            "interval_seconds": self._interval,
            "samples": len(self._samples),
            "peak_memory_used_mib": max(s["memory_used_mib"] for s in self._samples),
            "peak_temperature_c": max(s["temperature_c"] for s in self._samples),
            "first_memory_used_mib": self._samples[0]["memory_used_mib"],
        }
