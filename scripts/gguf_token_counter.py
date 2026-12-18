"""Offline token counter rebuilt from a GGUF file's own tokenizer metadata (T-LANG-MODEL-FIRST).

The slot-fit test of the ``language_fields.mode: required`` planner prompt needs the model's real
token count, not a byte upper bound. The only local copy of the Qwen3.5 vocabulary is inside the 2B
GGUF (``tokenizer.ggml.tokens`` / ``merges`` / ``pre``). This module rebuilds a byte-level BPE from
that metadata with the ``tokenizers`` package (no download, no llama.cpp binary) and applies the
pre-tokenizer regex that llama.cpp's ``llama-vocab.cpp`` uses for the file's ``tokenizer.ggml.pre``.

Unproven until compared: llama.cpp is the reference. ``proof`` sends the same texts to a running
CPU ``llama-server`` ``/tokenize`` endpoint and reports whether the id lists are identical; a count
from this module is only used where that proof held (decision 578 follow-up, Q3 of part 4).

Windows and Linux: pure Python; no OS-specific path or process logic.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from tokenizers import Regex, Tokenizer, decoders, pre_tokenizers
from tokenizers.models import BPE

# Artifact-bound: the pre-tokenizer regexes llama.cpp (src/llama-vocab.cpp) applies per
# ``tokenizer.ggml.pre``. Only the types this repo has read from a local GGUF are listed; any other
# value is refused instead of guessed.
_PRE_REGEX: Final[Mapping[str, str]] = {
    "qwen35": (
        r"(?:'[sS]|'[tT]|'[rR][eE]|'[vV][eE]|'[mM]|'[lL][lL]|'[dD])"
        r"|[^\r\n\p{L}\p{N}]?[\p{L}\p{M}]+|\p{N}| ?[^\s\p{L}\p{M}\p{N}]+[\r\n]*"
        r"|\s*[\r\n]+|\s+(?!\S)|\s+"
    ),
    "qwen2": (
        r"(?:'[sS]|'[tT]|'[rR][eE]|'[vV][eE]|'[mM]|'[lL][lL]|'[dD])"
        r"|[^\r\n\p{L}\p{N}]?\p{L}+|\p{N}| ?[^\s\p{L}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+"
    ),
}


class TokenCounterError(RuntimeError):
    """The GGUF cannot be turned into a counter, or the proof did not hold."""


@dataclass(frozen=True, slots=True)
class GgufTokenCounter:
    """A rebuilt tokenizer plus the metadata it came from."""

    tokenizer: Tokenizer
    pre: str
    vocab_size: int
    merges: int

    def ids(self, text: str) -> list[int]:
        return list(self.tokenizer.encode(text, add_special_tokens=False).ids)

    def count(self, text: str) -> int:
        return len(self.ids(text))


def _strings(reader: Any, key: str) -> list[str]:
    field = reader.fields.get(key)
    if field is None:
        raise TokenCounterError(f"GGUF has no {key}")
    return [bytes(field.parts[index]).decode("utf-8") for index in field.data]


def _scalar_string(reader: Any, key: str) -> str:
    field = reader.fields.get(key)
    if field is None:
        raise TokenCounterError(f"GGUF has no {key}")
    return bytes(field.parts[field.data[0]]).decode("utf-8")


def load_counter(path: Path) -> GgufTokenCounter:
    """Rebuild the BPE of ``path``; refuse a tokenizer model or pre type not matched here."""

    from gguf import GGUFReader

    reader = GGUFReader(str(path), "r")
    model = _scalar_string(reader, "tokenizer.ggml.model")
    pre = _scalar_string(reader, "tokenizer.ggml.pre")
    if model != "gpt2" or pre not in _PRE_REGEX:
        raise TokenCounterError(f"unsupported tokenizer model/pre: {model}/{pre}")
    tokens = _strings(reader, "tokenizer.ggml.tokens")
    merges = [tuple(item.split(" ", 1)) for item in _strings(reader, "tokenizer.ggml.merges")]
    if any(len(pair) != 2 for pair in merges):
        raise TokenCounterError("a merge entry is not a pair")
    vocab = {token: index for index, token in enumerate(tokens)}
    if len(vocab) != len(tokens):
        raise TokenCounterError("the vocabulary repeats a token")
    # llama.cpp looks a whole pre-token up in the vocabulary before it applies merges.
    tokenizer = Tokenizer(BPE(vocab=vocab, merges=merges, ignore_merges=True))
    tokenizer.pre_tokenizer = pre_tokenizers.Sequence(
        [
            pre_tokenizers.Split(Regex(_PRE_REGEX[pre]), behavior="isolated", invert=False),
            pre_tokenizers.ByteLevel(add_prefix_space=False, use_regex=False),
        ]
    )
    tokenizer.decoder = decoders.ByteLevel()
    return GgufTokenCounter(tokenizer, pre, len(tokens), len(merges))


def counter_artifact(root: Path, configured: Path) -> Path:
    """Contain the explicitly selected GGUF before a tokenizer library opens it."""
    from scripts.r3_e2e.tool_config import ToolError, project_path

    try:
        path = project_path(root, configured)
        if not path.is_file():
            raise ToolError("missing_counter_artifact")
        return path
    except (ToolError, OSError) as error:
        raise TokenCounterError("counter_artifact_refused") from error


def server_ids(base_url: str, text: str, *, timeout: float) -> list[int]:
    """The reference ids: ``POST /tokenize`` of a running llama-server (loopback only)."""

    if not base_url.startswith("http://127.0.0.1:"):
        raise TokenCounterError("the reference server must be a loopback http URL")
    request = urllib.request.Request(
        f"{base_url}/tokenize",
        data=json.dumps({"content": text, "add_special": False, "parse_special": False}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = json.loads(response.read())
    tokens = body["tokens"]
    if not isinstance(tokens, list) or not all(type(item) is int for item in tokens):
        raise TokenCounterError("the reference server returned an unexpected token list")
    return [int(item) for item in tokens]


def compare(
    counter: GgufTokenCounter, base_url: str, texts: Mapping[str, str], *, timeout: float
) -> dict[str, Any]:
    """Id-for-id comparison of the rebuilt tokenizer with the reference server."""

    mismatches: list[dict[str, Any]] = []
    for name, text in texts.items():
        ours, reference = counter.ids(text), server_ids(base_url, text, timeout=timeout)
        if ours != reference:
            first = next(
                (i for i, (a, b) in enumerate(zip(ours, reference, strict=False)) if a != b),
                min(len(ours), len(reference)),
            )
            mismatches.append(
                {
                    "text": name,
                    "ours": len(ours),
                    "reference": len(reference),
                    "first_difference": first,
                }
            )
    return {
        "texts": len(texts),
        "identical": len(texts) - len(mismatches),
        "mismatches": mismatches,
        "pre": counter.pre,
        "vocab": counter.vocab_size,
        "merges": counter.merges,
    }


def rendered_probe(root: Path, prompt: str, *, plan: Any) -> Any:
    """The V23 planner prompt of one probe, rendered with the base profile's planner settings."""

    from image_correction.config import load_profile_yaml
    from image_correction.requirement_ledger import PlannerAttemptKind
    from image_correction.requirement_planner import render_requirement_planner_prompt
    from scripts import wp13_qwen_live as runner
    from scripts.lmf1_experiment import inside

    config = load_profile_yaml(inside(root, plan.base_profile).read_text(encoding="utf-8"))
    planner = config["requirement_planner"]
    work, _segments = runner._invocation(
        {"id": "budget", "format": "natural_language", "prompt": prompt}, plan
    )
    return render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=planner["include_source_image"],
        language_fields=True,
    )


def main(argv: Sequence[str] | None = None) -> int:
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gguf", type=Path, required=True)
    parser.add_argument("--server", required=True, help="loopback base URL of a CPU llama-server")
    parser.add_argument("--rows", type=int, required=True, help="LMF-1 rows to compare")
    parser.add_argument("--timeout-seconds", type=float, required=True)
    parser.add_argument("--run-plan", required=True)
    parser.add_argument("--experiment-profile", type=Path, required=True)
    parser.add_argument("--probe", action="append", required=True)
    arguments = parser.parse_args(argv)
    if (
        not math.isfinite(arguments.timeout_seconds)
        or arguments.timeout_seconds <= 0
        or arguments.rows < 1
        or any(not prompt.strip() for prompt in arguments.probe)
    ):
        parser.error("rows and timeout must be positive and finite")
    from scripts import lmf1_experiment as harness
    from scripts.wp13_qwen_live import load_run_plan

    gguf = counter_artifact(root, arguments.gguf)
    plan, _plan_digest = load_run_plan(arguments.run_plan)
    # Segmenting a probe needs the profile's declared kind keys (decision 589); only the normal
    # loader binds them, the partial YAML read in ``rendered_probe`` does not.
    from image_correction.config import load_runtime_settings

    base_profile = harness.inside(root, plan.base_profile).relative_to(root.resolve())
    load_runtime_settings(base_profile.as_posix(), root)
    probes = arguments.probe
    profile = harness.load_profile(harness.inside(root, arguments.experiment_profile))
    inputs = harness.load_inputs(root, profile)
    languages: dict[tuple[str, ...], dict[str, str]] = {}
    for row in sorted(inputs.rows, key=lambda item: item["id"]):
        languages.setdefault(tuple(row["langs"]), {})[row["id"]] = row["prompt"]
    chosen: dict[str, str] = {}
    cursor = 0
    while len(chosen) < arguments.rows and any(languages.values()):
        for key in sorted(languages):
            if languages[key] and len(chosen) < arguments.rows:
                name, text = next(iter(languages[key].items()))
                del languages[key][name]
                chosen[f"row:{name}"] = text
        cursor += 1
    texts = dict(chosen)
    for prompt in probes:
        rendered = rendered_probe(root, prompt, plan=plan)
        texts[f"probe-system:{prompt}"] = rendered.system_text
        texts[f"probe-user:{prompt}"] = rendered.user_text
        texts[f"probe:{prompt}"] = prompt
    report = compare(load_counter(gguf), arguments.server, texts, timeout=arguments.timeout_seconds)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if not report["mismatches"] else 1


if __name__ == "__main__":
    sys.exit(main())
