"""R3-E2E Blind Label Page Generator.

Generates an offline, self-contained single-page HTML evaluation interface and
companion blinding key manifest from an input manifest of test cases.

Primary sources:
  - input/E2E_LABEL_PAGE_SPEC.md (sections 1-4, 6, 8)
  - input/QUALITY_ACCEPTANCE_PROTOCOL.md (sections 1, 5)
  - input/E2E_PROMPTS.json
  - input/README_E2E_PROMPTS.md
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

from PIL import Image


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
    resolved_root = Path(root_dir).resolve()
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
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src_path) as img:
        # Retain alpha if original has transparency, else RGB
        mode = "RGBA" if img.mode in ("RGBA", "LA") or ("transparency" in img.info) else "RGB"
        converted = img.convert(mode)
        # Create a fresh image with clean memory buffer and zero info dictionary
        clean_img = Image.new(mode, converted.size)
        clean_img.putdata(list(converted.getdata()))
        # Saving without passing exif or pnginfo ensures no metadata chunks
        clean_img.save(dst_path, format="PNG")


def build_html_page(
    page_version: str,
    seed: int,
    cases_data: list[dict[str, Any]],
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
    cases_json = json.dumps(cases_data, indent=2, sort_keys=True)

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
      --primary-hover: #0284c7;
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
      <span class="badge" id="case-counter">Case 1 of 50</span>
      <span class="badge badge-progress" id="completion-counter">0 / 50 Completed</span>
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
      <button type="button" id="btn-export-json" title="Export JSON (Ctrl+S)">Export JSON</button>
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

      <!-- Collapsible Reference Drawer (Cases 41-50) -->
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
          <div class="sbs-col">
            <div class="sbs-col-header" style="color: #38bdf8;">Candidate A</div>
            <div class="sbs-img-wrapper">
              <img id="img-sbs-a" src="" alt="Candidate A side-by-side">
            </div>
          </div>
          <div class="sbs-col">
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
          <fieldset>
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
          <fieldset>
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
                value="not_applicable"> Not Applicable (O)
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

      const PAGE_VERSION = "{page_version}";
      const SEED = {seed};
      const STORAGE_KEY = "r3_e2e_ratings_" + PAGE_VERSION + "_" + SEED;

      const rawData = JSON.parse(document.getElementById("evaluation-data").textContent);
      const cases = rawData;

      let currentIndex = 0;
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
            if (parsed && Array.isArray(parsed.responses)) {{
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
        refListContainer.innerHTML = "";
        if (c.needs_reference && Array.isArray(c.references) && c.references.length > 0) {{
          refDrawer.style.display = "block";
          refDrawer.open = true; // Open by default for reference cases per PM answer 3
          c.references.forEach(ref => {{
            const item = document.createElement("div");
            item.className = "ref-item";
            item.innerHTML = '<img src="' + ref.path + '" alt="Reference Concept Image">' +
              '<div class="ref-meta">' +
              '<span class="badge" style="background:#0284c7;color:#fff;">' +
              (ref.license || "CC") + '</span><br>' +
              (ref.attribution ? '<span style="color:#cbd5e1;">' +
              ref.attribution + '</span>' : '') +
              '</div>';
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

        // Render Requirements Form
        const reqContainer = document.getElementById("req-form-container");
        reqContainer.innerHTML = "";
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

          row.innerHTML = '<div class="req-text">' + (idx + 1) + '. ' + reqText + '</div>' +
            '<div class="req-options-grid">' +
              '<div>' +
                '<span style="font-size:0.8rem;color:#38bdf8;font-weight:700;">' +
                'Candidate A:</span>' +
                '<div class="rating-group">' +
                  '<label class="radio-label"><input type="radio" name="req_a_' + idx +
                  '" value="satisfied"' + (valA === 'satisfied' ? ' checked' : '') +
                  '> Satisfied (1)</label>' +
                  '<label class="radio-label"><input type="radio" name="req_a_' + idx +
                  '" value="partly"' + (valA === 'partly' ? ' checked' : '') +
                  '> Partly (2)</label>' +
                  '<label class="radio-label"><input type="radio" name="req_a_' + idx +
                  '" value="violated"' + (valA === 'violated' ? ' checked' : '') +
                  '> Violated (3)</label>' +
                '</div>' +
              '</div>' +
              '<div>' +
                '<span style="font-size:0.8rem;color:#4ade80;font-weight:700;">' +
                'Candidate B:</span>' +
                '<div class="rating-group">' +
                  '<label class="radio-label"><input type="radio" name="req_b_' + idx +
                  '" value="satisfied"' + (valB === 'satisfied' ? ' checked' : '') +
                  '> Satisfied</label>' +
                  '<label class="radio-label"><input type="radio" name="req_b_' + idx +
                  '" value="partly"' + (valB === 'partly' ? ' checked' : '') +
                  '> Partly</label>' +
                  '<label class="radio-label"><input type="radio" name="req_b_' + idx +
                  '" value="violated"' + (valB === 'violated' ? ' checked' : '') +
                  '> Violated</label>' +
                '</div>' +
              '</div>' +
            '</div>';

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
          presRadios.forEach(r => r.disabled = false);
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
          "exterior_preservation,a_usable,b_usable,notes";
        const rows = [header];

        payload.responses.forEach(r => {{
          const cid = r.case_id;
          const aArt = (r.ratings_a && r.ratings_a.artefact) || "";
          const bArt = (r.ratings_b && r.ratings_b.artefact) || "";
          const aUse = (r.ratings_a && r.ratings_a.usable) || "";
          const bUse = (r.ratings_b && r.ratings_b.usable) || "";
          const pres = r.exterior_preservation || "";
          const notesClean = '"' + (r.notes || "").replace(/"/g, '""') + '"';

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
              notesClean
            ].join(","));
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
        // Do not intercept hotkeys if typing in text inputs or textarea
        if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") {{
          if (e.ctrlKey && (e.key === "s" || e.key === "S")) {{
            e.preventDefault();
            exportJson();
          }}
          return;
        }}

        if (e.ctrlKey && (e.key === "s" || e.key === "S")) {{
          e.preventDefault();
          exportJson();
          return;
        }}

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

        // Shortcuts 1, 2, 3: select Requirement Fidelity on first or active requirement
        if (key === "1" || key === "2" || key === "3") {{
          const mapVal = {{ "1": "satisfied", "2": "partly", "3": "violated" }};
          const prefix = activeToggleCandidate === "A" ? "req_a_0" : "req_b_0";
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

        // Shortcuts P, M, C, O: Exterior Preservation
        if (["P", "M", "C", "O"].includes(key)) {{
          const c = getCurrentCase();
          if (c.edit_scope !== "global") {{
            const mapPres = {{
              "P": "preserved", "M": "mild_drift", "C": "corrupted", "O": "not_applicable"
            }};
            setRadioValue("exterior_preservation", mapPres[key]);
            saveFormState();
          }}
          return;
        }}
      }});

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
    return html_template


def generate_label_page(
    manifest_path: Path | str,
    seed: int,
    output_dir: Path | str,
    page_version: str = "1.0.0",
    root_dir: Path | str | None = None,
) -> tuple[Path, Path]:
    """Generate the static R3-E2E blind rating page and key manifest.

    Args:
        manifest_path: Path to input manifest JSON file.
        seed: Random integer seed for deterministic permutation and A/B flipping.
        output_dir: Target output directory for index.html, assets, and blinding_key.json.
        page_version: Version tag for rating page contract.
        root_dir: Configured root boundary. If None, defaults to current working directory.

    Returns:
        Tuple of (generated_html_path, blinding_key_path).

    Raises:
        PathContainmentError: If any path escapes root_dir.
        FileNotFoundError: If manifest or referenced images cannot be found.
        ValueError: If manifest schema is invalid.
    """
    effective_root = Path(root_dir or Path.cwd()).resolve()

    # Validate CLI arguments containment
    resolved_manifest = validate_path_containment(manifest_path, effective_root)
    resolved_output_dir = validate_path_containment(output_dir, effective_root)

    resolved_output_dir.mkdir(parents=True, exist_ok=True)
    assets_dir = resolved_output_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    with open(resolved_manifest, encoding="utf-8") as f:
        manifest_data = json.load(f)

    if not isinstance(manifest_data, list):
        raise ValueError("Manifest must contain a JSON list of case objects.")

    # Sort cases first by case_id to ensure determinism before shuffle
    sorted_cases = sorted(manifest_data, key=lambda c: str(c.get("case_id", "")))

    # Deterministic permutation using the provided seed
    rng = random.Random(seed)
    shuffled_cases = list(sorted_cases)
    rng.shuffle(shuffled_cases)

    case_order: list[str] = []
    ab_assignment: dict[str, dict[str, str]] = {}
    hidden_arm_identity: dict[str, Any] = {}
    blind_ids: dict[str, str] = {}
    sanitized_cases_for_html: list[dict[str, Any]] = []

    for idx, case in enumerate(shuffled_cases):
        case_id = str(case["case_id"])
        case_order.append(case_id)

        blind_id = f"blind_{idx + 1:03d}"
        blind_ids[case_id] = blind_id

        # Record hidden arm identity for unblinding
        hidden_arm_identity[case_id] = case.get("hidden_arm_identity", {})

        # Resolve input image paths (checked against containment root)
        manifest_dir = resolved_manifest.parent
        gen_path = Path(case["generation_image_path"])
        if not gen_path.is_absolute():
            gen_path = (manifest_dir / gen_path).resolve()
            if not gen_path.exists():
                gen_path = (effective_root / case["generation_image_path"]).resolve()

        corr_path = Path(case["corrected_image_path"])
        if not corr_path.is_absolute():
            corr_path = (manifest_dir / corr_path).resolve()
            if not corr_path.exists():
                corr_path = (effective_root / case["corrected_image_path"]).resolve()

        validate_path_containment(gen_path, effective_root)
        validate_path_containment(corr_path, effective_root)

        if not gen_path.exists():
            raise FileNotFoundError(f"Generation image not found: {gen_path}")
        if not corr_path.exists():
            raise FileNotFoundError(f"Corrected image not found: {corr_path}")

        # Deterministic A/B coin-flip: 0 => A is Gen, B is Corr; 1 => A is Corr, B is Gen
        coin_flip = rng.randint(0, 1)
        if coin_flip == 0:
            a_source = gen_path
            b_source = corr_path
            ab_assignment[case_id] = {"A": "generation", "B": "correction"}
        else:
            a_source = corr_path
            b_source = gen_path
            ab_assignment[case_id] = {"A": "correction", "B": "generation"}

        asset_a_rel = f"assets/{blind_id}_a.png"
        asset_b_rel = f"assets/{blind_id}_b.png"
        asset_a_target = resolved_output_dir / asset_a_rel
        asset_b_target = resolved_output_dir / asset_b_rel

        # Re-encode and strip EXIF using Pillow
        sanitize_and_copy_png(a_source, asset_a_target)
        sanitize_and_copy_png(b_source, asset_b_target)

        # Process reference images if present
        sanitized_references: list[dict[str, str]] = []
        raw_refs = case.get("reference_images") or []
        for r_idx, ref_obj in enumerate(raw_refs):
            ref_rel_path = ref_obj.get("path", "")
            if not ref_rel_path:
                continue
            ref_path = Path(ref_rel_path)
            if not ref_path.is_absolute():
                ref_path = (manifest_dir / ref_path).resolve()
                if not ref_path.exists():
                    ref_path = (effective_root / ref_rel_path).resolve()

            validate_path_containment(ref_path, effective_root)
            if not ref_path.exists():
                raise FileNotFoundError(f"Reference image not found: {ref_path}")

            sanitized_ref_rel = f"assets/{blind_id}_ref_{r_idx + 1}.png"
            sanitized_ref_target = resolved_output_dir / sanitized_ref_rel
            sanitize_and_copy_png(ref_path, sanitized_ref_target)

            sanitized_references.append(
                {
                    "path": sanitized_ref_rel,
                    "license": str(ref_obj.get("license", "CC")),
                    "attribution": str(ref_obj.get("attribution", "")),
                }
            )

        # Build clean data structure for the HTML
        needs_ref = bool(case.get("needs_reference", False) or len(sanitized_references) > 0)
        sanitized_cases_for_html.append(
            {
                "case_id": case_id,
                "prompt": case.get("original_prompt") or case.get("prompt", ""),
                "checkable_requirements": case.get("checkable_requirements", []),
                "edit_scope": case.get("edit_scope") or case.get("preferred_edit_scope", "local"),
                "needs_reference": needs_ref,
                "image_a": asset_a_rel,
                "image_b": asset_b_rel,
                "references": sanitized_references,
            }
        )

    # Write blinding key manifest
    blinding_key_payload = {
        "seed": seed,
        "page_version": page_version,
        "case_order": case_order,
        "blind_ids": blind_ids,
        "ab_assignment": ab_assignment,
        "hidden_arm_identity": hidden_arm_identity,
    }
    blinding_key_path = resolved_output_dir / "blinding_key.json"
    with open(blinding_key_path, "w", encoding="utf-8") as f:
        json.dump(blinding_key_payload, f, indent=2, sort_keys=True)

    # Render static HTML
    html_markup = build_html_page(
        page_version=page_version,
        seed=seed,
        cases_data=sanitized_cases_for_html,
    )
    html_path = resolved_output_dir / "index.html"
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html_markup)

    return html_path, blinding_key_path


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
        help="Output directory to write index.html, assets/, and blinding_key.json.",
    )
    parser.add_argument(
        "--page-version",
        type=str,
        default="1.0.0",
        help="Page version string (defaults to 1.0.0).",
    )
    parser.add_argument(
        "--root-dir",
        type=str,
        default=".",
        help="Configured root boundary directory for path containment check.",
    )

    args = parser.parse_args()

    try:
        html_path, key_path = generate_label_page(
            manifest_path=args.manifest,
            seed=args.seed,
            output_dir=args.output_dir,
            page_version=args.page_version,
            root_dir=args.root_dir,
        )
        print("Successfully generated blind label page:")
        print(f"  HTML: {html_path}")
        print(f"  Key:  {key_path}")
    except (PathContainmentError, FileNotFoundError, ValueError) as err:
        print(f"Error: {err}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
