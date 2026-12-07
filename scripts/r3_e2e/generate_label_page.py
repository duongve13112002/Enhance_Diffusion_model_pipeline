"""R3-E2E Blind Label Page Generator.

Generates an offline, self-contained single-page HTML evaluation interface and
companion blinding key manifest from an input manifest of test cases.

Primary sources:
  - .tmp/pm-input/E2E_LABEL_PAGE_SPEC.md (sections 1-4, 6, 8)
  - .tmp/pm-input/QUALITY_ACCEPTANCE_PROTOCOL.md (sections 1, 5)
  - .tmp/pm-input/E2E_PROMPTS.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import stat
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageOps

from image_correction.vlm_arm import (
    RUN_ARM_FILE,
    RunArmError,
    arm_of,
    arm_roles_of,
    bound_identity,
    run_arm_identity,
)

if TYPE_CHECKING or __package__:
    from .display_binding import (
        binding_destination,
        blind_display_digest,
        new_binding_id,
        persist_binding,
    )
    from .tool_config import reserved_component
else:
    from display_binding import (
        binding_destination,
        blind_display_digest,
        new_binding_id,
        persist_binding,
    )
    from tool_config import reserved_component

# Protocol bound: exported JSON numbers must retain exact integer identity in JavaScript.
MAX_SAFE_SEED = (1 << 53) - 1


class PathContainmentError(ValueError):
    """Raised when a specified path escapes the configured root directory."""

    pass


def validate_path_containment(path: Path | str, root_dir: Path | str) -> Path:
    """Validate that `path` is contained within `root_dir`.

    Args:
        path: File or directory path to validate.
        root_dir: Configured root boundary directory.

    Returns:
        Absolute resolved Path.

    Raises:
        PathContainmentError: If `path` is not inside `root_dir`.
    """
    if not str(path).strip() or not str(root_dir).strip():
        raise PathContainmentError("Paths must not be blank.")
    for candidate in (Path(root_dir).absolute(), Path(path).absolute()):
        for component in (*reversed(candidate.parents), candidate):
            if reserved_component(component.name):
                raise PathContainmentError("Reserved device path.")
            try:
                info = component.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(
                stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0
            ):
                raise PathContainmentError(f"Links/reparse points are refused: {component}")
    resolved_root = Path(root_dir).resolve()
    if not resolved_root.is_dir():
        raise PathContainmentError("Root must be an existing directory.")
    resolved_path = Path(path).resolve()
    try:
        resolved_path.relative_to(resolved_root)
    except ValueError as err:
        raise PathContainmentError(
            f"Security error: Path '{resolved_path}' escapes root '{resolved_root}'"
        ) from err
    return resolved_path


def sanitize_and_copy_png(src_path: Path, dst_path: Path) -> None:
    """Re-encode an image to PNG while stripping all EXIF and metadata chunks.

    Per PM decision: Images are copied into a sibling assets/ folder under
    anonymous names, re-encoded as PNG with EXIF and text chunks stripped
    using Pillow, never embedded and never with original file names.

    Args:
        src_path: Source image file path.
        dst_path: Target destination PNG path.
    """
    # Decode identically for comparison and display, including EXIF orientation.
    with decode_pixels(src_path) as clean_img:
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        with dst_path.open("xb") as stream:
            clean_img.save(stream, format="PNG")


def decode_pixels(path: Path) -> Image.Image:
    """Return an owned, metadata-free oriented RGBA8 image."""
    with (
        Image.open(path) as image,
        ImageOps.exif_transpose(image) as oriented,
        oriented.convert("RGBA") as converted,
    ):
        return Image.frombytes("RGBA", converted.size, converted.tobytes())


def pixel_hash(image: Image.Image) -> str:
    """Bind geometry and RGBA8 bytes; geometry prevents equal-buffer ambiguity."""
    header = f"RGBA8:{image.width}:{image.height}:".encode("ascii")
    return hashlib.sha256(header + image.tobytes()).hexdigest()


def script_json(value: Any) -> str:
    """Encode JSON for an HTML script element without markup terminators."""
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True)
    for char in ("<", ">", "&", "\u2028", "\u2029"):
        encoded = encoded.replace(char, f"\\u{ord(char):04x}")
    return encoded


def build_html_page(
    page_version: str,
    seed: int,
    cases_data: list[dict[str, Any]],
    add_cases: list[dict[str, Any]] | None = None,
    *,
    display_digest: str | None = None,
) -> str:
    """Build the single-page static HTML markup for blind evaluation.

    Complies with:
      - WCAG AA offline contrast standards.
      - Zero layout-shift toggle between Candidate A and Candidate B (Space / T).
      - Side-by-side view with synchronized zoom (V).
      - Semantic HTML5 form controls (<fieldset>, <legend>, <label>).
      - Collapsible reference drawers for reference cases, open by default.
      - Dual scoring for candidates A and B.
      - Safe localStorage access wrapped in try/catch.
      - JSON and CSV client-side export generation.
      - Zero remote CDNs, scripts, or fonts.

    Args:
        page_version: Semantic version of the rating page.
        seed: Randomization seed used for blinding.
        cases_data: List of sanitized case dictionaries for the UI.

    Returns:
        Complete HTML string.
    """
    cases_json = script_json(cases_data)

    html_template = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>R3-E2E Blind Quality Acceptance Evaluation</title>
  <style>
    /* Reset & High-Contrast WCAG AA Compliant Theme */
    :root {{
      --bg: #0f172a;
      --card-bg: #1e293b;
      --card-border: #334155;
      --text: #f8fafc;
      --text-muted: #94a3b8;
      --primary: #38bdf8;
      --primary-hover: #0369a1;
      --success: #4ade80;
      --warning: #fbbf24;
      --danger: #f87171;
      --focus-ring: 2px solid #38bdf8;
    }}
    * {{
      box-sizing: border-box;
      margin: 0;
      padding: 0;
    }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
        Helvetica, Arial, sans-serif;
      background-color: var(--bg);
      color: var(--text);
      line-height: 1.5;
      padding-bottom: 40px;
    }}
    header {{
      background-color: var(--card-bg);
      border-bottom: 1px solid var(--card-border);
      padding: 12px 24px;
      position: sticky;
      top: 0;
      z-index: 100;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
    }}
    .header-left, .header-right {{
      display: flex;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
    }}
    h1 {{
      font-size: 1.15rem;
      font-weight: 700;
      color: var(--primary);
    }}
    .badge {{
      display: inline-block;
      padding: 3px 8px;
      font-size: 0.75rem;
      font-weight: 600;
      border-radius: 4px;
      background-color: #334155;
      color: var(--text);
    }}
    .badge-scope {{
      background-color: #1e3a8a;
      color: #93c5fd;
      text-transform: uppercase;
    }}
    .badge-progress {{
      background-color: #064e3b;
      color: #6ee7b7;
    }}
    button, .btn {{
      background-color: #334155;
      color: var(--text);
      border: 1px solid var(--card-border);
      padding: 6px 14px;
      border-radius: 6px;
      font-size: 0.85rem;
      font-weight: 600;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 6px;
    }}
    button:hover, .btn:hover {{
      background-color: #475569;
    }}
    button:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible {{
      outline: var(--focus-ring);
      outline-offset: 2px;
    }}
    button.btn-primary {{
      background-color: var(--primary);
      color: #0f172a;
      border-color: var(--primary);
    }}
    button.btn-primary:hover {{
      background-color: var(--primary-hover);
      color: #ffffff;
    }}
    input[type="text"] {{
      background-color: #0f172a;
      border: 1px solid var(--card-border);
      color: var(--text);
      padding: 5px 10px;
      border-radius: 6px;
      font-size: 0.85rem;
    }}
    main {{
      max-width: 1440px;
      margin: 20px auto;
      padding: 0 20px;
      display: flex;
      flex-direction: column;
      gap: 20px;
    }}
    .card {{
      background-color: var(--card-bg);
      border: 1px solid var(--card-border);
      border-radius: 8px;
      padding: 16px 20px;
    }}
    .prompt-box {{
      font-size: 1.05rem;
      color: #e2e8f0;
      background: #0f172a;
      padding: 12px 16px;
      border-left: 4px solid var(--primary);
      border-radius: 4px;
      margin-top: 10px;
    }}
    /* Collapsible Reference Drawer */
    details.ref-drawer {{
      background-color: #0f172a;
      border: 1px solid var(--card-border);
      border-radius: 6px;
      padding: 10px 14px;
      margin-top: 12px;
    }}
    details.ref-drawer summary {{
      font-weight: 600;
      color: var(--primary);
      cursor: pointer;
      user-select: none;
    }}
    .ref-list {{
      display: flex;
      gap: 16px;
      margin-top: 12px;
      overflow-x: auto;
      padding-bottom: 8px;
    }}
    .ref-item {{
      background: var(--card-bg);
      border: 1px solid var(--card-border);
      border-radius: 6px;
      padding: 8px;
      max-width: 240px;
      flex-shrink: 0;
    }}
    .ref-item img {{
      max-width: 100%;
      height: 140px;
      object-fit: cover;
      border-radius: 4px;
      display: block;
    }}
    .ref-meta {{
      font-size: 0.75rem;
      color: var(--text-muted);
      margin-top: 6px;
    }}
    /* Viewport Display Area */
    .viewport-controls {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 12px;
      flex-wrap: wrap;
      gap: 10px;
    }}
    .toggle-indicator {{
      font-size: 1.1rem;
      font-weight: 700;
      color: #38bdf8;
    }}
    .view-container {{
      background-color: #020617;
      border: 1px solid var(--card-border);
      border-radius: 8px;
      min-height: 540px;
      position: relative;
      overflow: hidden;
      display: flex;
      justify-content: center;
      align-items: center;
    }}
    /* Toggle View - zero layout shift overlay */
    .toggle-viewport {{
      width: 100%;
      height: 560px;
      position: relative;
    }}
    .toggle-viewport img {{
      position: absolute;
      top: 0;
      left: 0;
      width: 100%;
      height: 100%;
      object-fit: contain;
      user-select: none;
    }}
    .toggle-viewport img.hidden {{
      display: none;
    }}
    /* Side-by-Side View */
    .sbs-viewport {{
      width: 100%;
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 16px;
      padding: 16px;
    }}
    .sbs-col {{
      background: #0f172a;
      border: 1px solid var(--card-border);
      border-radius: 6px;
      overflow: hidden;
      display: flex;
      flex-direction: column;
      align-items: center;
    }}
    .sbs-col-header {{
      width: 100%;
      padding: 6px 12px;
      background: #1e293b;
      font-weight: 700;
      text-align: center;
      font-size: 0.9rem;
    }}
    .sbs-img-wrapper {{
      width: 100%;
      height: 480px;
      overflow: hidden;
      position: relative;
      display: flex;
      justify-content: center;
      align-items: center;
    }}
    .sbs-img-wrapper img {{
      width: 100%;
      height: 100%;
      object-fit: contain;
      transition: transform 0.1s ease;
      transform-origin: center center;
    }}
    /* Rating Forms */
    fieldset {{
      border: 1px solid var(--card-border);
      border-radius: 6px;
      padding: 14px 18px;
      margin-bottom: 16px;
    }}
    legend {{
      font-weight: 700;
      color: var(--primary);
      padding: 0 6px;
      font-size: 0.95rem;
    }}
    .req-list {{
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}
    .req-row {{
      background: #0f172a;
      border: 1px solid var(--card-border);
      border-radius: 6px;
      padding: 12px;
    }}
    .req-text {{
      font-weight: 500;
      margin-bottom: 8px;
    }}
    .req-options-grid {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 16px;
    }}
    .candidate-scoring {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 20px;
    }}
    @media (max-width: 900px) {{
      .candidate-scoring, .req-options-grid, .sbs-viewport {{
        grid-template-columns: 1fr;
      }}
    }}
    .rating-group {{
      display: flex;
      gap: 16px;
      flex-wrap: wrap;
      margin-top: 6px;
    }}
    .radio-label {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 0.88rem;
      cursor: pointer;
    }}
    .radio-label input[type="radio"] {{
      cursor: pointer;
      width: 16px;
      height: 16px;
    }}
    .notes-box {{
      width: 100%;
      min-height: 60px;
      background: #0f172a;
      border: 1px solid var(--card-border);
      color: var(--text);
      padding: 8px 12px;
      border-radius: 6px;
      font-family: inherit;
      font-size: 0.9rem;
    }}
    /* Keyboard Shortcuts Legend */
    .shortcuts-footer {{
      margin-top: 24px;
      font-size: 0.8rem;
      color: var(--text-muted);
      border-top: 1px solid var(--card-border);
      padding-top: 12px;
      display: flex;
      flex-wrap: wrap;
      gap: 14px;
    }}
    kbd {{
      background: #334155;
      color: #fff;
      padding: 2px 6px;
      border-radius: 4px;
      font-family: monospace;
      font-size: 0.8rem;
    }}
  </style>
</head>
<body>
  <header>
    <div class="header-left">
      <h1>R3-E2E Blind Label Tool</h1>
      <span class="badge" id="case-counter">Case 1 of {len(cases_data)}</span>
      <span class="badge badge-progress" id="completion-counter">
        0 / {len(cases_data)} Completed</span>
    </div>
    <div class="header-right">
      <label for="rater-id-input" style="font-size: 0.85rem; color: var(--text-muted);">
        Rater ID:
      </label>
      <input type="text" id="rater-id-input" value="user" style="width: 100px;">
      <button type="button" id="btn-prev" title="Previous Case ([ or J)">[ Prev</button>
      <button type="button" id="btn-next" title="Next Case (] or K)">Next ]</button>
      <button type="button" id="btn-view-toggle" class="btn-primary"
        title="Switch View Mode (V)">View: Toggle</button>
      <button type="button" id="btn-export-json" title="Export JSON">Export JSON</button>
      <button type="button" id="btn-export-csv" title="Export CSV">Export CSV</button>
    </div>
  </header>

  <main>
    <!-- Case Information -->
    <section class="card" aria-labelledby="prompt-heading">
      <div style="display: flex; justify-content: space-between; align-items: center;">
        <h2 id="prompt-heading" style="font-size: 1rem; color: var(--text-muted);">
          Evaluation Case: <span id="display-case-id"
            style="color: var(--text); font-weight: 700;"></span>
        </h2>
        <span class="badge badge-scope" id="display-edit-scope">LOCAL</span>
      </div>
      <div class="prompt-box" id="display-prompt"></div>

      <!-- Collapsible Reference Drawer -->
      <details class="ref-drawer" id="ref-drawer" open>
        <summary id="ref-drawer-title">
          Reference Concept Images (Wikimedia Commons CC0 / CC-BY)
        </summary>
        <div class="ref-list" id="ref-list-container"></div>
      </details>
    </section>

    <!-- Visual Viewport -->
    <section class="card" aria-label="Visual Inspection Viewport">
      <div class="viewport-controls">
        <div class="toggle-indicator" id="toggle-status">
          Active View: Image A (Toggle: Space / T)
        </div>
        <div style="display: flex; gap: 12px; align-items: center;">
          <label for="zoom-slider" style="font-size: 0.85rem; color: var(--text-muted);">
            Zoom:
          </label>
          <input type="range" id="zoom-slider" min="100" max="300" value="100" step="10">
          <span id="zoom-value" style="font-size: 0.85rem; width: 45px;">100%</span>
        </div>
      </div>

      <div class="view-container">
        <!-- Toggle Viewport (Single image, zero layout shift) -->
        <div class="toggle-viewport" id="viewport-toggle">
          <img id="img-toggle-a" src="" alt="Candidate A view">
          <img id="img-toggle-b" src="" alt="Candidate B view" class="hidden">
        </div>

        <!-- Side-by-Side Viewport -->
        <div class="sbs-viewport" id="viewport-sbs" style="display: none;">
          <div class="sbs-col" data-candidate="A" tabindex="0">
            <div class="sbs-col-header" style="color: #38bdf8;">Candidate A</div>
            <div class="sbs-img-wrapper">
              <img id="img-sbs-a" src="" alt="Candidate A side-by-side">
            </div>
          </div>
          <div class="sbs-col" data-candidate="B" tabindex="0">
            <div class="sbs-col-header" style="color: #4ade80;">Candidate B</div>
            <div class="sbs-img-wrapper">
              <img id="img-sbs-b" src="" alt="Candidate B side-by-side">
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- Rating Forms -->
    <section class="card" aria-label="Evaluation Form Controls">
      <form id="evaluation-form" onsubmit="return false;">
        <!-- Checkable Requirements Fidelity -->
        <fieldset>
          <legend>1. Requirement Fidelity (Dual Candidate Scoring)</legend>
          <div class="req-list" id="req-form-container"></div>
        </fieldset>

        <!-- Candidate A & B Artefacts and Usability -->
        <div class="candidate-scoring">
          <!-- Candidate A Pane -->
          <fieldset data-candidate="A" tabindex="0">
            <legend>Candidate A Judgement</legend>
            <div style="margin-bottom: 12px;">
              <div style="font-weight: 600; margin-bottom: 4px;">
                Artefact Severity (Keys A, S, D):
              </div>
              <div class="rating-group" id="group-a-artefact">
                <label class="radio-label">
                  <input type="radio" name="a_artefact" value="none"> None (Clean)
                </label>
                <label class="radio-label">
                  <input type="radio" name="a_artefact" value="minor"> Minor
                </label>
                <label class="radio-label">
                  <input type="radio" name="a_artefact" value="severe"> Severe
                </label>
              </div>
            </div>
            <div>
              <div style="font-weight: 600; margin-bottom: 4px;">
                Overall Usability (Keys Y, N):
              </div>
              <div class="rating-group" id="group-a-usable">
                <label class="radio-label">
                  <input type="radio" name="a_usable" value="usable"> Usable
                </label>
                <label class="radio-label">
                  <input type="radio" name="a_usable" value="unusable"> Unusable
                </label>
              </div>
            </div>
          </fieldset>

          <!-- Candidate B Pane -->
          <fieldset data-candidate="B" tabindex="0">
            <legend>Candidate B Judgement</legend>
            <div style="margin-bottom: 12px;">
              <div style="font-weight: 600; margin-bottom: 4px;">Artefact Severity:</div>
              <div class="rating-group" id="group-b-artefact">
                <label class="radio-label">
                  <input type="radio" name="b_artefact" value="none"> None (Clean)
                </label>
                <label class="radio-label">
                  <input type="radio" name="b_artefact" value="minor"> Minor
                </label>
                <label class="radio-label">
                  <input type="radio" name="b_artefact" value="severe"> Severe
                </label>
              </div>
            </div>
            <div>
              <div style="font-weight: 600; margin-bottom: 4px;">Overall Usability:</div>
              <div class="rating-group" id="group-b-usable">
                <label class="radio-label">
                  <input type="radio" name="b_usable" value="usable"> Usable
                </label>
                <label class="radio-label">
                  <input type="radio" name="b_usable" value="unusable"> Unusable
                </label>
              </div>
            </div>
          </fieldset>
        </div>

        <!-- Pairwise Exterior Preservation -->
        <fieldset>
          <legend>2. Exterior Preservation (Candidate B Relative to Candidate A)</legend>
          <div style="font-size: 0.85rem; color: var(--text-muted); margin-bottom: 8px;">
            Locked to 'not_applicable' for global edit scopes.
          </div>
          <div class="rating-group" id="group-preservation">
            <label class="radio-label">
              <input type="radio" name="exterior_preservation" value="preserved"> Preserved (P)
            </label>
            <label class="radio-label">
              <input type="radio" name="exterior_preservation" value="mild_drift"> Mild Drift (M)
            </label>
            <label class="radio-label">
              <input type="radio" name="exterior_preservation" value="corrupted"> Corrupted (C)
            </label>
            <label class="radio-label">
              <input type="radio" name="exterior_preservation"
                value="not_applicable"> Not Applicable (global only)
            </label>
          </div>
        </fieldset>

        <!-- Evaluation Notes -->
        <fieldset>
          <legend>3. Evaluation Notes (Optional)</legend>
          <textarea id="case-notes" class="notes-box"
            placeholder="Optional rationale, failure notes, or visual observations..."></textarea>
        </fieldset>
      </form>
    </section>

    <!-- Keyboard Shortcuts -->
    <div class="shortcuts-footer" aria-label="Keyboard Shortcuts Guide">
      <span><kbd>Space</kbd> / <kbd>T</kbd> Toggle Image A / B</span>
      <span><kbd>V</kbd> Switch View Mode</span>
      <span><kbd>[</kbd> / <kbd>]</kbd> or <kbd>J</kbd> / <kbd>K</kbd> Prev / Next Case</span>
      <span><kbd>1</kbd> / <kbd>2</kbd> / <kbd>3</kbd> Satisfied / Partly / Violated</span>
      <span><kbd>A</kbd> / <kbd>S</kbd> / <kbd>D</kbd> None / Minor / Severe</span>
      <span><kbd>Y</kbd> / <kbd>N</kbd> Usable / Unusable</span>
      <span><kbd>P</kbd> / <kbd>M</kbd> / <kbd>C</kbd> / <kbd>O</kbd> Exterior Preservation</span>
      <span><kbd>Ctrl+S</kbd> Export Dataset</span>
    </div>
  </main>

  <script id="evaluation-data" type="application/json">
{cases_json}
  </script>

  <script>
    (function() {{
      "use strict";

      const PAGE_VERSION = {script_json(page_version)};
      const SEED = {seed};
      const DISPLAY_DIGEST = {script_json(display_digest)};
      const STORAGE_KEY = "r3_e2e_ratings_" + PAGE_VERSION + "_" + SEED + "_" + DISPLAY_DIGEST;

      const rawData = JSON.parse(document.getElementById("evaluation-data").textContent);
      const cases = rawData;

      let currentIndex = 0;
      let focusedRequirementIndex = null;
      let activeToggleCandidate = "A"; // 'A' or 'B'
      let viewMode = "toggle"; // 'toggle' or 'sbs'
      let currentZoom = 100;

      // In-memory ratings map: case_id -> response object
      const ratingsState = {{}};

      // Initialize state from localStorage with safe try/catch wrapper
      function initStorage() {{
        try {{
          const saved = localStorage.getItem(STORAGE_KEY);
          if (saved) {{
            const parsed = JSON.parse(saved);
            if (parsed && parsed.display_digest === DISPLAY_DIGEST &&
                Array.isArray(parsed.responses)) {{
              parsed.responses.forEach(r => {{
                if (r && r.case_id) {{
                  ratingsState[r.case_id] = r;
                }}
              }});
            }}
            if (parsed.rater_id) {{
              document.getElementById("rater-id-input").value = parsed.rater_id;
            }}
          }}
        }} catch (err) {{
          console.warn("localStorage read failed or unavailable (offline file:// policy):", err);
        }}
      }}

      // Persist state to localStorage with safe try/catch wrapper
      function persistStorage() {{
        try {{
          const exportPayload = buildExportPayload();
          localStorage.setItem(STORAGE_KEY, JSON.stringify(exportPayload));
        }} catch (err) {{
          console.warn("localStorage write failed or quota exceeded:", err);
        }}
        updateCompletionCounter();
      }}

      function getCurrentCase() {{
        return cases[currentIndex];
      }}

      function updateCompletionCounter() {{
        let completed = 0;
        cases.forEach(c => {{
          const r = ratingsState[c.case_id];
          if (isCaseComplete(c, r)) {{
            completed++;
          }}
        }});
        document.getElementById("completion-counter").textContent =
          completed + " / " + cases.length + " Completed";
      }}

      function isCaseComplete(c, r) {{
        if (!r) return false;
        if (!r.ratings_a || !r.ratings_b) return false;
        if (!r.ratings_a.artefact || !r.ratings_a.usable) return false;
        if (!r.ratings_b.artefact || !r.ratings_b.usable) return false;
        if (!r.exterior_preservation) return false;
        const reqs = c.checkable_requirements || [];
        if (!r.ratings_a.requirements || r.ratings_a.requirements.length !== reqs.length) {{
          return false;
        }}
        if (!r.ratings_b.requirements || r.ratings_b.requirements.length !== reqs.length) {{
          return false;
        }}
        for (let i = 0; i < reqs.length; i++) {{
          if (!r.ratings_a.requirements[i] || !r.ratings_b.requirements[i]) return false;
        }}
        return true;
      }}

      function renderCurrentCase() {{
        const c = getCurrentCase();
        document.getElementById("case-counter").textContent =
          "Case " + (currentIndex + 1) + " of " + cases.length;
        document.getElementById("display-case-id").textContent = c.case_id;
        document.getElementById("display-prompt").textContent = c.prompt;

        const scopeEl = document.getElementById("display-edit-scope");
        scopeEl.textContent = (c.edit_scope || "local").toUpperCase();
        if (c.edit_scope === "global") {{
          scopeEl.style.backgroundColor = "#701a75";
          scopeEl.style.color = "#f5d0fe";
        }} else {{
          scopeEl.style.backgroundColor = "#1e3a8a";
          scopeEl.style.color = "#93c5fd";
        }}

        // Render Reference Drawer
        const refDrawer = document.getElementById("ref-drawer");
        const refListContainer = document.getElementById("ref-list-container");
        refListContainer.replaceChildren();
        if (c.needs_reference && Array.isArray(c.references) && c.references.length > 0) {{
          refDrawer.style.display = "block";
          refDrawer.open = true; // Open by default for reference cases per PM answer 3
          c.references.forEach(ref => {{
            const item = document.createElement("div");
            item.className = "ref-item";
            const image = document.createElement("img");
            image.src = ref.path;
            image.alt = "Reference Concept Image";
            const meta = document.createElement("div");
            meta.className = "ref-meta";
            item.append(image, meta);
            refListContainer.appendChild(item);
          }});
        }} else {{
          refDrawer.style.display = "none";
        }}

        // Update image sources
        document.getElementById("img-toggle-a").src = c.image_a;
        document.getElementById("img-toggle-b").src = c.image_b;
        document.getElementById("img-sbs-a").src = c.image_a;
        document.getElementById("img-sbs-b").src = c.image_b;

        updateToggleView();

        focusedRequirementIndex = null;
        // Render Requirements Form
        const reqContainer = document.getElementById("req-form-container");
        reqContainer.replaceChildren();
        const rState = ratingsState[c.case_id] || {{
          ratings_a: {{ requirements: [] }},
          ratings_b: {{ requirements: [] }}
        }};

        (c.checkable_requirements || []).forEach((reqText, idx) => {{
          const row = document.createElement("div");
          row.className = "req-row";

          const valA = (rState.ratings_a && rState.ratings_a.requirements)
            ? rState.ratings_a.requirements[idx] : "";
          const valB = (rState.ratings_b && rState.ratings_b.requirements)
            ? rState.ratings_b.requirements[idx] : "";

          row.tabIndex = 0;
          row.dataset.requirementIndex = String(idx);
          const text = document.createElement("div");
          text.className = "req-text";
          text.textContent = (idx + 1) + ". " + reqText;
          const grid = document.createElement("div");
          grid.className = "req-options-grid";
          ["a", "b"].forEach(arm => {{
            const group = document.createElement("fieldset");
            group.dataset.candidate = arm.toUpperCase();
            const legend = document.createElement("legend");
            legend.textContent = "Candidate " + arm.toUpperCase();
            group.appendChild(legend);
            ["satisfied", "partly", "violated"].forEach(value => {{
              const label = document.createElement("label");
              label.className = "radio-label";
              const radio = document.createElement("input");
              radio.type = "radio";
              radio.name = "req_" + arm + "_" + idx;
              radio.value = value;
              radio.checked = (arm === "a" ? valA : valB) === value;
              const caption = document.createElement("span");
              caption.textContent = value;
              label.append(radio, caption);
              group.appendChild(label);
            }});
            grid.appendChild(group);
          }});
          row.append(text, grid);
          // Radio listeners
          row.querySelectorAll('input[name="req_a_' + idx + '"]').forEach(r => {{
            r.addEventListener("change", () => saveFormState());
          }});
          row.querySelectorAll('input[name="req_b_' + idx + '"]').forEach(r => {{
            r.addEventListener("change", () => saveFormState());
          }});

          reqContainer.appendChild(row);
        }});

        // Restore Candidate A & B Artefact and Usability radios
        setRadioValue("a_artefact", rState.ratings_a ? rState.ratings_a.artefact : "");
        setRadioValue("a_usable", rState.ratings_a ? rState.ratings_a.usable : "");
        setRadioValue("b_artefact", rState.ratings_b ? rState.ratings_b.artefact : "");
        setRadioValue("b_usable", rState.ratings_b ? rState.ratings_b.usable : "");

        // Exterior Preservation Handling
        const presRadios = document.querySelectorAll('input[name="exterior_preservation"]');
        if (c.edit_scope === "global") {{
          // Locked to not_applicable for global edit scope per Protocol section 1
          setRadioValue("exterior_preservation", "not_applicable");
          presRadios.forEach(r => r.disabled = true);
        }} else {{
          presRadios.forEach(r => r.disabled = r.value === "not_applicable");
          setRadioValue("exterior_preservation", rState.exterior_preservation || "");
        }}

        // Notes
        document.getElementById("case-notes").value = rState.notes || "";
        updateCompletionCounter();
      }}

      function setRadioValue(name, val) {{
        const radios = document.querySelectorAll('input[name="' + name + '"]');
        radios.forEach(r => {{
          r.checked = (r.value === val);
        }});
      }}

      function getRadioValue(name) {{
        const checked = document.querySelector('input[name="' + name + '"]:checked');
        return checked ? checked.value : "";
      }}

      function saveFormState() {{
        const c = getCurrentCase();
        const reqs = c.checkable_requirements || [];
        const reqsA = [];
        const reqsB = [];

        for (let i = 0; i < reqs.length; i++) {{
          reqsA.push(getRadioValue("req_a_" + i));
          reqsB.push(getRadioValue("req_b_" + i));
        }}

        ratingsState[c.case_id] = {{
          case_id: c.case_id,
          ratings_a: {{
            requirements: reqsA,
            artefact: getRadioValue("a_artefact"),
            usable: getRadioValue("a_usable")
          }},
          ratings_b: {{
            requirements: reqsB,
            artefact: getRadioValue("b_artefact"),
            usable: getRadioValue("b_usable")
          }},
          exterior_preservation: getRadioValue("exterior_preservation"),
          notes: document.getElementById("case-notes").value
        }};

        persistStorage();
      }}

      function updateToggleView() {{
        const imgA = document.getElementById("img-toggle-a");
        const imgB = document.getElementById("img-toggle-b");
        const indicator = document.getElementById("toggle-status");

        if (activeToggleCandidate === "A") {{
          imgA.classList.remove("hidden");
          imgB.classList.add("hidden");
          indicator.textContent = "Active View: Candidate A (Press Space / T to switch to B)";
          indicator.style.color = "#38bdf8";
        }} else {{
          imgA.classList.add("hidden");
          imgB.classList.remove("hidden");
          indicator.textContent = "Active View: Candidate B (Press Space / T to switch to A)";
          indicator.style.color = "#4ade80";
        }}
      }}

      function toggleActiveCandidate() {{
        activeToggleCandidate = (activeToggleCandidate === "A") ? "B" : "A";
        updateToggleView();
      }}

      function setViewMode(mode) {{
        viewMode = mode;
        const toggleVp = document.getElementById("viewport-toggle");
        const sbsVp = document.getElementById("viewport-sbs");
        const btn = document.getElementById("btn-view-toggle");

        if (viewMode === "toggle") {{
          toggleVp.style.display = "block";
          sbsVp.style.display = "none";
          btn.textContent = "View: Toggle";
        }} else {{
          toggleVp.style.display = "none";
          sbsVp.style.display = "grid";
          btn.textContent = "View: Side-by-Side";
        }}
      }}

      function applyZoom(scale) {{
        currentZoom = scale;
        document.getElementById("zoom-value").textContent = scale + "%";
        const factor = scale / 100;
        document.getElementById("img-toggle-a").style.transform = "scale(" + factor + ")";
        document.getElementById("img-toggle-b").style.transform = "scale(" + factor + ")";
        document.getElementById("img-sbs-a").style.transform = "scale(" + factor + ")";
        document.getElementById("img-sbs-b").style.transform = "scale(" + factor + ")";
      }}

      function navigateCase(delta) {{
        saveFormState();
        const nextIdx = currentIndex + delta;
        if (nextIdx >= 0 && nextIdx < cases.length) {{
          currentIndex = nextIdx;
          renderCurrentCase();
          window.scrollTo({{ top: 0, behavior: "smooth" }});
        }}
      }}

      function buildExportPayload() {{
        const raterId = document.getElementById("rater-id-input").value.trim() || "user";
        const responsesList = cases.map(c => {{
          return ratingsState[c.case_id] || {{
            case_id: c.case_id,
            ratings_a: {{ requirements: [], artefact: "", usable: "" }},
            ratings_b: {{ requirements: [], artefact: "", usable: "" }},
            exterior_preservation: (c.edit_scope === "global" ? "not_applicable" : ""),
            notes: ""
          }};
        }});

        return {{
          page_version: PAGE_VERSION,
          display_digest: DISPLAY_DIGEST,
          seed: SEED,
          timestamp: new Date().toISOString(),
          rater_id: raterId,
          responses: responsesList
        }};
      }}

      function exportJson() {{
        saveFormState();
        const payload = buildExportPayload();
        const jsonStr = JSON.stringify(payload, null, 2);
        const rater = payload.rater_id.replace(/[^a-zA-Z0-9_-]/g, "_");
        const ts = payload.timestamp.replace(/[:.]/g, "-");
        const filename = "r3_e2e_ratings_" + rater + "_" + ts + ".json";
        downloadFile(filename, "application/json", jsonStr);
      }}

      function exportCsv() {{
        saveFormState();
        const payload = buildExportPayload();
        const rater = payload.rater_id.replace(/[^a-zA-Z0-9_-]/g, "_");
        const ts = payload.timestamp.replace(/[:.]/g, "-");
        const filename = "r3_e2e_ratings_" + rater + "_" + ts + ".csv";

        // Columns: case_id,page_version,seed,timestamp,req_idx,a_req_fidelity,
        // b_req_fidelity,a_artefact,b_artefact,exterior_preservation,a_usable,b_usable,notes
        const header = "case_id,page_version,seed,timestamp,req_idx," +
          "a_req_fidelity,b_req_fidelity,a_artefact,b_artefact," +
          "exterior_preservation,a_usable,b_usable,notes,display_digest";
        const rows = [header];

        payload.responses.forEach(r => {{
          const cid = r.case_id;
          const aArt = (r.ratings_a && r.ratings_a.artefact) || "";
          const bArt = (r.ratings_b && r.ratings_b.artefact) || "";
          const aUse = (r.ratings_a && r.ratings_a.usable) || "";
          const bUse = (r.ratings_b && r.ratings_b.usable) || "";
          const pres = r.exterior_preservation || "";
          const notesClean = r.notes || "";

          const reqsA = (r.ratings_a && r.ratings_a.requirements) || [];
          const reqsB = (r.ratings_b && r.ratings_b.requirements) || [];
          const numReqs = Math.max(reqsA.length, reqsB.length, 1);

          for (let i = 0; i < numReqs; i++) {{
            const reqIdx = i;
            const fidA = reqsA[i] || "";
            const fidB = reqsB[i] || "";
            rows.push([
              cid,
              PAGE_VERSION,
              SEED,
              payload.timestamp,
              reqIdx,
              fidA,
              fidB,
              aArt,
              bArt,
              pres,
              aUse,
              bUse,
              notesClean,
              DISPLAY_DIGEST || ""
            ].map(value => '"' + String(value).replace(/"/g, '""') + '"').join(","));
          }}
        }});

        downloadFile(filename, "text/csv;charset=utf-8;", rows.join("\\n"));
      }}

      function downloadFile(filename, mimeType, content) {{
        const blob = new Blob([content], {{ type: mimeType }});
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
      }}

      // Keyboard Event Handler
      window.addEventListener("keydown", function(e) {{
        if (e.ctrlKey || e.altKey || e.metaKey) {{ return; }}
        const target = e.target;
        if (target.isContentEditable || target.closest("[contenteditable]")) {{ return; }}
        if (["TEXTAREA", "SELECT"].includes(target.tagName) ||
            (target.tagName === "INPUT" && target.type !== "radio")) {{ return; }}
        if (target.tagName === "BUTTON" && [" ", "Enter"].includes(e.key)) {{ return; }}
        const key = e.key.toUpperCase();

        if (e.code === "Space" || key === "T") {{
          e.preventDefault();
          toggleActiveCandidate();
          return;
        }}

        if (key === "V") {{
          e.preventDefault();
          setViewMode(viewMode === "toggle" ? "sbs" : "toggle");
          return;
        }}

        if (e.key === "[" || key === "J") {{
          e.preventDefault();
          navigateCase(-1);
          return;
        }}

        if (e.key === "]" || key === "K") {{
          e.preventDefault();
          navigateCase(1);
          return;
        }}

        // Shortcuts 1, 2, 3: select fidelity on the focused requirement and candidate.
        if (key === "1" || key === "2" || key === "3") {{
          const mapVal = {{ "1": "satisfied", "2": "partly", "3": "violated" }};
          if (focusedRequirementIndex === null) {{ return; }}
          e.preventDefault();
          const prefix = "req_" + activeToggleCandidate.toLowerCase() +
            "_" + focusedRequirementIndex;
          setRadioValue(prefix, mapVal[key]);
          saveFormState();
          return;
        }}

        // Shortcuts A, S, D: Artefact Severity on active candidate
        if (key === "A" || key === "S" || key === "D") {{
          const mapArt = {{ "A": "none", "S": "minor", "D": "severe" }};
          const radioName = activeToggleCandidate === "A" ? "a_artefact" : "b_artefact";
          setRadioValue(radioName, mapArt[key]);
          saveFormState();
          return;
        }}

        // Shortcuts Y, N: Overall Usability on active candidate
        if (key === "Y" || key === "N") {{
          const radioName = activeToggleCandidate === "A" ? "a_usable" : "b_usable";
          setRadioValue(radioName, key === "Y" ? "usable" : "unusable");
          saveFormState();
          return;
        }}

        // Shortcuts P, M, C: local exterior preservation.
        if (["P", "M", "C"].includes(key)) {{
          const c = getCurrentCase();
          if (c.edit_scope !== "global") {{
            const mapPres = {{
              "P": "preserved", "M": "mild_drift", "C": "corrupted"
            }};
            setRadioValue("exterior_preservation", mapPres[key]);
            saveFormState();
          }}
          return;
        }}
      }});

      // Focus and pointer selection share the same shortcut context.
      function rememberFocus(event) {{
        const row = event.target.closest(".req-row");
        focusedRequirementIndex = row ? Number(row.dataset.requirementIndex) : null;
        const pane = event.target.closest("[data-candidate]");
        if (pane) {{
          activeToggleCandidate = pane.dataset.candidate;
          updateToggleView();
        }}
      }}
      document.addEventListener("focusin", rememberFocus);
      document.addEventListener("click", rememberFocus);

      // UI Element Event Listeners
      document.getElementById("btn-prev").addEventListener("click", () => navigateCase(-1));
      document.getElementById("btn-next").addEventListener("click", () => navigateCase(1));
      document.getElementById("btn-view-toggle").addEventListener("click", () => {{
        setViewMode(viewMode === "toggle" ? "sbs" : "toggle");
      }});
      document.getElementById("btn-export-json").addEventListener("click", exportJson);
      document.getElementById("btn-export-csv").addEventListener("click", exportCsv);
      document.getElementById("zoom-slider").addEventListener("input", (e) => {{
        applyZoom(parseInt(e.target.value, 10));
      }});
      document.getElementById("rater-id-input").addEventListener("change", persistStorage);
      document.getElementById("case-notes").addEventListener("input", saveFormState);

      // Listen for Artefact / Usability / Preservation form changes
      const ratingFields = [
        "a_artefact", "b_artefact", "a_usable", "b_usable", "exterior_preservation"
      ];
      ratingFields.forEach(name => {{
        document.querySelectorAll('input[name="' + name + '"]').forEach(r => {{
          r.addEventListener("change", saveFormState);
        }});
      }});

      // Initialize
      initStorage();
      renderCurrentCase();
    }})();
  </script>
</body>
</html>
"""
    return html_template.replace("</main>", build_add_section(add_cases or []) + "</main>")


def build_add_section(cases: list[dict[str, Any]]) -> str:
    """Integrated unblinded human audit, separate export and pipeline status."""
    if not cases:
        return ""
    data = script_json(cases)
    return """<section id="add-review" aria-label="ADD human review">
<h2>Added-object review</h2>
<p>Human judgements are separate from automatic pipeline status.</p>
<label>Reviewer <input id="add-rater" value="user"></label>
<div id="add-cases"></div><button id="add-export" type="button">Export ADD reviews</button>
<script>
(() => {
  const cases = __ADD_DATA__;
  const verdicts = ["added_correctly", "wrong_count", "wrong_placement_or_identity",
                    "damaged_elsewhere", "cannot_judge"];
  const selections = {};
  const storageKey = "r3_add_" + JSON.stringify(cases.map(c => c.evidence_hash));
  try {
    Object.assign(selections, JSON.parse(localStorage.getItem(storageKey) || "{}"));
  } catch (_) {}
  const host = document.getElementById("add-cases");
  for (const [index, c] of cases.entries()) {
    const field = document.createElement("fieldset");
    const title = document.createElement("legend"); title.textContent = c.case_id;
    field.append(title);
    const req = document.createElement("p");
    req.textContent = c.added_object_text + "; count: " + c.target_count +
                      "; placement: " + JSON.stringify(c.target_placement);
    field.append(req);
    const diag = document.createElement("p");
    diag.textContent = "Status: " + c.job_status + "; " + c.unverifiable_reasons.join("; ");
    field.append(diag);
    const pair = document.createElement("div"); pair.style.display = "flex";
    for (const [caption, path] of [["Source", c.source_asset], ["Candidate", c.candidate_asset]]) {
      const figure = document.createElement("figure");
      const text = document.createElement("figcaption"); text.textContent = caption;
      const image = document.createElement("img"); image.src = path; image.alt = caption;
      image.style.maxWidth = "100%"; figure.style.width = "45%";
      figure.append(text, image); pair.append(figure);
    }
    field.append(pair);
    for (const verdict of verdicts) {
      const label = document.createElement("label");
      const radio = document.createElement("input"); radio.type = "radio";
      radio.name = "add_" + index; radio.value = verdict;
      radio.checked = selections[c.case_id] === verdict;
      radio.addEventListener("change", () => {
        selections[c.case_id] = verdict;
        try { localStorage.setItem(storageKey, JSON.stringify(selections)); } catch (_) {}
      });
      label.append(radio, document.createTextNode(verdict.replaceAll("_", " ")));
      field.append(label);
    }
    host.append(field);
  }
  document.getElementById("add-export").addEventListener("click", () => {
    const rater = document.getElementById("add-rater").value.trim();
    if (!rater || cases.some(c => !verdicts.includes(selections[c.case_id]))) {
      alert("Choose a verdict for each ADD case and enter a reviewer."); return;
    }
    const timestamp = new Date().toISOString();
    const rows = cases.map(c => ({
      case_id: c.case_id, verdict: selections[c.case_id], rater_id: rater, timestamp,
      source_pixel_hash: c.source_pixel_hash, candidate_pixel_hash: c.candidate_pixel_hash,
      evidence_hash: c.evidence_hash, binding_id: c.binding_id
    }));
    const blob = new Blob([JSON.stringify(rows, null, 2)], {type: "application/json"});
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a"); link.href = url;
    link.download = "r3_add_reviews_" + timestamp.replace(/[:.]/g, "-") + ".json";
    link.click(); URL.revokeObjectURL(url);
  });
})();
</script></section>""".replace("__ADD_DATA__", data)


def prepare_add_display(
    root: Path, manifest: Path, output: Path
) -> tuple[list[dict[str, Any]], list[tuple[Path, Path]]]:
    if TYPE_CHECKING or __package__:
        from .add_review import add_image_path, load_add_cases
    else:
        from add_review import add_image_path, load_add_cases
    cases = load_add_cases(root, manifest)
    display, copies = [], []
    identity = new_binding_id()
    for index, case in enumerate(cases):
        row = {
            "case_id": f"add_{index + 1:03d}",
            "binding_id": identity,
            "added_object_text": case.added_object_text,
            "target_count": case.target_count,
            "target_placement": public_placement(case.target_placement),
            "job_status": case.job_status,
            # Fixed model-neutral categories, never arbitrary diagnostic prose.
            "unverifiable_reasons": sorted(
                {
                    reason if reason in PUBLIC_DIAGNOSTICS else "verification_unavailable"
                    for reason in case.unverifiable_reasons
                }
            ),
            "source_pixel_hash": case.source_pixel_hash,
            "candidate_pixel_hash": case.candidate_pixel_hash,
            "evidence_hash": case.evidence_hash,
        }
        for name in ("source", "candidate"):
            relative = f"assets/add_{index:03d}_{name}.png"
            source = add_image_path(root, manifest, getattr(case, name + "_image_path"))
            copies.append((source, validate_path_containment(output / relative, root)))
            row[name + "_asset"] = relative
        display.append(row)
    return display, copies


# Protocol-bound display categories and spatial grammar; unknown forms refuse.
PUBLIC_DIAGNOSTICS = frozenset(
    {
        "count_unverified",
        "placement_unverified",
        "identity_unverified",
        "preservation_unverified",
        "verification_unavailable",
    }
)
PUBLIC_REGIONS = frozenset(
    {
        "left",
        "right",
        "top",
        "bottom",
        "center",
        "top_left",
        "top_right",
        "bottom_left",
        "bottom_right",
        "whole_image",
    }
)


def public_placement(value: Any) -> Any:
    if isinstance(value, str) and value in PUBLIC_REGIONS:
        return value
    if isinstance(value, dict) and value and not value.keys() - {"region", "box"}:
        if "region" in value and (
            not isinstance(value["region"], str) or value["region"] not in PUBLIC_REGIONS
        ):
            raise ValueError("Unprojectable placement.")
        if "box" in value:
            box = value["box"]
            if (
                not isinstance(box, list)
                or len(box) != 4
                or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in box)
                or not box[0] < box[2]
                or not box[1] < box[3]
            ):
                raise ValueError("Unprojectable placement.")
        return value
    raise ValueError("Unprojectable placement: use a neutral region or normalized box.")


def generate_add_page(root: Path, manifest: Path, output: Path, *, binding_dir: Path) -> Path:
    """Simple offline ADD-only view sharing the integrated section and safe image path."""
    display, copies = prepare_add_display(root, manifest, output)
    target = validate_path_containment(output / "index.html", root)
    binding_destination(root, binding_dir, output, display[0]["binding_id"])
    if any(p.exists() for p in [target, *(p for _, p in copies)]):
        raise ValueError("Refusing to overwrite ADD page assets.")
    for source, destination in copies:
        sanitize_and_copy_png(source, destination)
    for item in display:
        for name in ("source", "candidate"):
            with decode_pixels(output / item[name + "_asset"]) as pixels:
                if pixel_hash(pixels) != item[name + "_pixel_hash"]:
                    raise ValueError("Copied ADD pixel evidence mismatch.")
    content = (
        """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' data:;
script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'none'">
<title>Added-object review</title></head><body><main>"""
        + build_add_section(display)
        + "</main></body></html>"
    )
    with target.open("x", encoding="utf-8") as stream:
        stream.write(content)
    persist_binding(root, binding_dir, manifest, target, display)
    return target


def enclosing_run_directory(image: Path, root: Path) -> Path | None:
    """The nearest directory above ``image``, inside ``root``, that holds an arm record."""

    for parent in image.parents:
        if not parent.is_relative_to(root):
            return None
        if (parent / RUN_ARM_FILE).is_file():
            return parent
    return None


def bind_run_identity(
    root: Path, identity: dict[str, Any], case_id: str, images: tuple[Path, ...]
) -> dict[str, Any]:
    """The case's hidden identity with its VLM arm taken from its run directory (decision 412).

    ``run_directory`` (project-relative) names the evaluation run that produced the case; the
    label and role table are read from that run's ``vlm-arm.json`` and ``run-summary.json`` and
    written into the key by code. A hand-written label must equal them, a label with no run
    record behind it is refused, and a case whose images sit inside a run that recorded an arm
    must name that run, so no manifest can omit or change the label of such a case.
    """

    declared = identity.get("run_directory")
    run_dir: Path | None = None
    if declared is not None:
        if not isinstance(declared, str) or not declared.strip():
            raise ValueError(f"Case {case_id}: hidden_arm_identity.run_directory must be text.")
        try:
            run_dir = validate_path_containment(root / declared, root)
        except PathContainmentError as error:
            raise ValueError(f"Case {case_id}: run_directory is refused: {error}") from None
        if not run_dir.is_dir():
            raise ValueError(f"Case {case_id}: run_directory is not a directory.")
    enclosing = {run for image in images if (run := enclosing_run_directory(image, root))}
    if enclosing and enclosing != {run_dir}:
        raise ValueError(
            f"Case {case_id}: its images are inside a run that recorded a VLM arm; "
            "hidden_arm_identity.run_directory must name that run."
        )
    try:
        run_arm = None if run_dir is None else run_arm_identity(run_dir, case_id)
        return bound_identity(identity, run_arm, require_claim=False)
    except RunArmError as error:
        raise ValueError(f"Case {case_id}: {error}.") from None


def generate_label_page(
    manifest_path: Path | str,
    seed: int,
    output_dir: Path | str,
    page_version: str = "1.0.0",
    root_dir: Path | str | None = None,
    *,
    key_dir: Path | str,
    evaluation_config: Any = None,
    add_manifest_path: Path | str | None = None,
) -> tuple[Path, Path]:
    """Generate public HTML/assets and a create-only key in a disjoint directory.

    Relative image paths are relative to the manifest, with no root fallback.
    Validate the entire manifest and every planned destination before writing.
    """
    if type(seed) is not int or abs(seed) > MAX_SAFE_SEED:
        raise ValueError("Seed must be a JavaScript-safe integer (absolute value <= 2**53-1).")
    if not isinstance(page_version, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", page_version):
        raise ValueError("Page version must contain only numeric version components.")
    effective_root = validate_path_containment(
        Path.cwd() if root_dir is None else root_dir, Path.cwd() if root_dir is None else root_dir
    )
    resolved_manifest = validate_path_containment(manifest_path, effective_root)
    output = validate_path_containment(output_dir, effective_root)
    keys = validate_path_containment(key_dir, effective_root)
    if output.is_relative_to(keys) or keys.is_relative_to(output):
        raise ValueError("Key and public output directories must be disjoint.")
    for directory in (output, keys):
        if directory.exists() and not directory.is_dir():
            raise ValueError(f"Not a directory: {directory}")
    manifest_data = json.loads(resolved_manifest.read_text(encoding="utf-8"))
    if not isinstance(manifest_data, list) or not manifest_data:
        raise ValueError("Manifest must contain a nonempty JSON list of case objects.")

    registry = None
    if evaluation_config is not None:
        if TYPE_CHECKING or __package__:
            from .tool_config import configured_prompts
        else:
            from tool_config import configured_prompts
        registry = {
            r["id"]: r for r in configured_prompts(effective_root, evaluation_config.prompt_set)
        }
        if {c.get("case_id") for c in manifest_data} != registry.keys():
            raise ValueError("Manifest case set differs from configured prompt registry.")

    def image_path(value: Any) -> Path:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Image path must be nonblank text.")
        path = Path(value)
        if not path.is_absolute():
            path = resolved_manifest.parent / path
        result = validate_path_containment(path, effective_root)
        if not result.is_file():
            raise FileNotFoundError(f"Image not found: {result}")
        return result

    seen: set[str] = set()
    bound_identities: dict[str, dict[str, Any]] = {}
    for case in manifest_data:
        if not isinstance(case, dict):
            raise ValueError("Every manifest row must be an object.")
        cid = case.get("case_id")
        if not isinstance(cid, str) or not cid.strip():
            raise ValueError("Missing or invalid case_id.")
        if cid in seen:
            raise ValueError(f"Duplicate case_id: {cid}")
        seen.add(cid)
        if case.get("edit_scope") not in ("local", "global"):
            raise ValueError(f"Case {cid}: edit_scope must be local or global.")
        if not isinstance(case.get("original_prompt"), str) or not case["original_prompt"].strip():
            raise ValueError(f"Case {cid}: original_prompt must be nonblank text.")
        if registry is not None and (
            case["original_prompt"] != registry[cid]["prompt"]
            or case.get("checkable_requirements") != registry[cid]["checkable_requirements"]
            or case["edit_scope"] != registry[cid]["preferred_edit_scope"]
        ):
            raise ValueError("Manifest prompt requirements/scope differ from registry.")
        reqs = case.get("checkable_requirements")
        if (
            not isinstance(reqs, list)
            or not reqs
            or any(not isinstance(req, str) or not req.strip() for req in reqs)
        ):
            raise ValueError(f"Case {cid}: checkable_requirements must be nonempty text list.")
        case_images = (
            image_path(case.get("generation_image_path")),
            image_path(case.get("corrected_image_path")),
        )
        refs = case.get("reference_images", [])
        if not isinstance(refs, list):
            raise ValueError(f"Case {cid}: reference_images must be a list.")
        needs_ref = case.get("needs_reference", False)
        if type(needs_ref) is not bool:
            raise ValueError(f"Case {cid}: needs_reference must be boolean.")
        # Registered reference-concept cases cannot be hidden by a missing/false flag.
        if (needs_ref or (registry is not None and registry[cid]["needs_reference"])) and not refs:
            raise ValueError(f"Case {cid}: reference images required.")
        for ref in refs:
            if not isinstance(ref, dict):
                raise ValueError(f"Case {cid}: reference must be an object.")
            image_path(ref.get("path"))
        identity = case.get("hidden_arm_identity", {})
        if not isinstance(identity, dict):
            raise ValueError(f"Case {cid}: hidden_arm_identity must be an object.")
        try:
            # Decision 412: a case names its VLM arm from the closed vocabulary, or none.
            arm_of(identity)
        except ValueError:
            raise ValueError(
                f"Case {cid}: hidden_arm_identity.vlm_arm is not a known arm."
            ) from None
        try:
            # The role-to-provider table the unblinder prints beside the arm's metrics.
            arm_roles_of(identity)
        except ValueError:
            raise ValueError(
                f"Case {cid}: hidden_arm_identity.vlm_roles is not a role table."
            ) from None
        bound_identities[cid] = bind_run_identity(effective_root, identity, cid, case_images)

    rng = random.Random(seed)
    cases = sorted(manifest_data, key=lambda case: case["case_id"])
    rng.shuffle(cases)
    key: dict[str, Any] = {
        "seed": seed,
        "page_version": page_version,
        "case_order": [],
        "blind_ids": {},
        "ab_assignment": {},
        "hidden_arm_identity": {},
        "no_op": {},
        "prompt_set": evaluation_config.prompt_set.model_dump()
        if evaluation_config is not None
        else None,
    }
    public = []
    display_rows = []
    copies: list[tuple[Path, Path]] = []
    for idx, case in enumerate(cases):
        cid = case["case_id"]
        blind_id = f"blind_{idx + 1:03d}"
        key["case_order"].append(cid)
        key["blind_ids"][cid] = blind_id
        key["hidden_arm_identity"][cid] = bound_identities[cid]
        gen = image_path(case["generation_image_path"])
        corr = image_path(case["corrected_image_path"])
        roles = ("generation", "correction")
        sources = (gen, corr)
        if rng.randint(0, 1):
            roles = roles[::-1]
            sources = sources[::-1]
        key["ab_assignment"][cid] = dict(zip(("A", "B"), roles, strict=True))
        item = {
            "case_id": blind_id,
            "prompt": case["original_prompt"],
            "checkable_requirements": case["checkable_requirements"],
            "edit_scope": case["edit_scope"],
            "needs_reference": bool(case.get("reference_images")),
            "references": [],
        }
        for arm, source in zip(("a", "b"), sources, strict=True):
            relative = f"assets/{blind_id}_{arm}.png"
            item[f"image_{arm}"] = relative
            copies.append((source, validate_path_containment(output / relative, effective_root)))
        for ri, ref in enumerate(case.get("reference_images", []), 1):
            relative = f"assets/{blind_id}_ref_{ri}.png"
            item["references"].append(
                {
                    "path": relative,
                }
            )
            copies.append(
                (
                    image_path(ref["path"]),
                    validate_path_containment(output / relative, effective_root),
                )
            )
        public.append(item)
        terminal_files = {
            (parent / "terminal.json").relative_to(effective_root).as_posix()
            for image in (gen, corr)
            for parent in image.parents
            if parent.is_relative_to(effective_root) and (parent / "terminal.json").is_file()
        }
        display_rows.append(
            {"case_id": cid, "display": item, "terminal_files": sorted(terminal_files)}
        )
    add_display: list[dict[str, Any]] = []
    if add_manifest_path is not None:
        add_path = validate_path_containment(add_manifest_path, effective_root)
        add_display, add_copies = prepare_add_display(effective_root, add_path, output)
        if evaluation_config is None:
            raise ValueError("ADD binding directory requires evaluation configuration.")
        add_binding_dir = effective_root / evaluation_config.add_review.binding_directory
        binding_destination(effective_root, add_binding_dir, output, add_display[0]["binding_id"])
        copies.extend(add_copies)
    html_path = validate_path_containment(output / "index.html", effective_root)
    key_path = validate_path_containment(keys / "blinding_key.json", effective_root)
    for target in (html_path, key_path, *(target for _, target in copies)):
        if target.exists():
            raise ValueError(f"Refusing to overwrite existing output: {target}")
    for source, target in copies:
        validate_path_containment(target, effective_root)
        sanitize_and_copy_png(source, target)
    for item in add_display:
        for name in ("source", "candidate"):
            with decode_pixels(output / item[name + "_asset"]) as pixels:
                if pixel_hash(pixels) != item[name + "_pixel_hash"]:
                    raise ValueError("Copied ADD pixel evidence mismatch.")
    # Bind no-op evidence to the decoded source pixels actually shown in the page.
    for row in display_rows:
        cid, item = row["case_id"], row["display"]
        assignment = key["ab_assignment"][cid]
        gen_asset = item["image_a"] if assignment["A"] == "generation" else item["image_b"]
        corr_asset = item["image_b"] if assignment["A"] == "generation" else item["image_a"]
        with (
            decode_pixels(output / gen_asset) as gen_pixels,
            decode_pixels(output / corr_asset) as corr_pixels,
        ):
            key["no_op"][cid] = {
                "is_noop": gen_pixels.size == corr_pixels.size
                and gen_pixels.tobytes() == corr_pixels.tobytes(),
                "generation_pixel_sha256": pixel_hash(gen_pixels),
                "correction_pixel_sha256": pixel_hash(corr_pixels),
            }
    digest = blind_display_digest(effective_root, output, key, display_rows)
    page = build_html_page(page_version, seed, public, add_display, display_digest=digest)
    key["display_evidence"] = {
        "digest": digest,
        "directory": output.relative_to(effective_root).as_posix(),
        "cases": display_rows,
        "page_sha256": hashlib.sha256(page.encode("utf-8")).hexdigest(),
    }
    validate_path_containment(key_path, effective_root)
    validate_path_containment(html_path, effective_root)
    keys.mkdir(parents=True, exist_ok=True)
    with key_path.open("x", encoding="utf-8") as stream:
        json.dump(key, stream, indent=2, sort_keys=True)
    with html_path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(page)
    if add_display:
        persist_binding(effective_root, add_binding_dir, add_path, html_path, add_display)
    return html_path, key_path


def main() -> None:
    """CLI entrypoint for generate_label_page.py."""
    parser = argparse.ArgumentParser(
        description="Generate R3-E2E Blind Label Page HTML and Blinding Key Manifest."
    )
    parser.add_argument(
        "--manifest",
        type=str,
        required=True,
        help="Path to generator input manifest JSON file.",
    )
    parser.add_argument(
        "--seed",
        type=int,
        required=True,
        help="Deterministic randomization seed integer.",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        required=True,
        help="Public output directory for index.html and assets/.",
    )
    parser.add_argument("--key-dir", required=True, help="Separate private key directory.")
    parser.add_argument(
        "--page-version",
        type=str,
        default="1.0.0",
        help="Page version string (defaults to 1.0.0).",
    )
    parser.add_argument(
        "--root-dir",
        type=str,
        required=True,
        help="Configured root boundary directory for path containment check.",
    )

    parser.add_argument("--config", help="Evaluation YAML; required for registered E2E cases.")
    parser.add_argument(
        "--add-manifest", help="Optional hash-bound ADD cases for the integrated section."
    )
    args = parser.parse_args()
    evaluation = None
    try:
        if args.config:
            if TYPE_CHECKING or __package__:
                from .tool_config import load_config
            else:
                from tool_config import load_config
            evaluation = load_config(Path(args.root_dir).absolute(), args.config)

        if evaluation is None:
            supplied = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
            if any(str(c.get("case_id", "")).startswith("e2e-") for c in supplied):
                raise ValueError("--config required for E2E prompts.")
        html_path, key_path = generate_label_page(
            manifest_path=args.manifest,
            seed=args.seed,
            output_dir=args.output_dir,
            page_version=args.page_version,
            root_dir=args.root_dir,
            key_dir=args.key_dir,
            evaluation_config=evaluation,
            add_manifest_path=args.add_manifest,
        )
        print("Successfully generated blind label page:")
        print(f"  HTML: {html_path}")
        print(f"  Key:  {key_path}")
    except (OSError, ValueError) as err:
        print(f"Error: {err}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
