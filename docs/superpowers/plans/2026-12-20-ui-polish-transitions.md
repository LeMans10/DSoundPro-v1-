# UI Polish & Screen Transitions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Apply surgical UI/UX polish across DSoundPro's 4 most-viewed screens (Fullscreen Cover, Synced Lyrics, Search/Track Rows, Home) while moving `#fs-quality-pill` to the fullscreen top header and adding smooth screen/modal/stage transitions.

**Architecture:** Pure Vanilla HTML/CSS with minimal class-toggle hooks in `static/js/app.js`, preserving all 6 color themes, the accent Play/Pause morph, the existing visualizer, and full parity between Windows Desktop and Android WebView (`static/` single source of truth). Automated verification via a lightweight Python structural/CSS/JS smoke test (`tests/test_ui_polish.py`) plus `unittest discover` and `node --check`.

**Tech Stack:** Vanilla HTML5, CSS3 (`mask-image`, `backdrop-filter`, `@media (hover: hover)`, `@media (prefers-reduced-motion: reduce)`), Vanilla ES Modules (`static/js/app.js`), Python `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-20-ui-polish-transitions-design.md`

## Global Constraints
- Preserve existing visual identity: 6 color themes, accent-colored Play/Pause morph, and current visualizer on cover art.
- Zero new third-party dependencies or bundlers (100% Vanilla HTML/CSS/JS).
- Respect `@media (prefers-reduced-motion: reduce)` for all new animations and blur transitions.
- Mobile touch usability: never hide row actions behind hover on touch devices (gate hover-reveal strictly behind `@media (hover: hover) and (pointer: fine)`).
- Never edit `android_app/app/src/main/assets/static/` directly (`static/` is the single source of truth).

## Review Focus
- **Long album names in `.fs-header-info`:** Moving `#fs-quality-pill` into `.fs-header-info` must not push `#btn-close-fs` or `#btn-fs-menu` off-screen on narrow mobile viewports (360px) — `.fs-header-info` must keep `min-width: 0; flex: 1;` and `#fs-album` must keep ellipsis truncation.
- **Touch devices (Android WebView):** `.track-row .track-actions` must stay `opacity: 1` on touch screens; hover-dimming applies only inside `@media (hover: hover) and (pointer: fine)`.
- **Reduced motion accessibility:** Every new keyframe animation (`modalCardEnter`, `fsStageEnter`, `staggerFadeUp`) and lyrics blur transition must be disabled inside `@media (prefers-reduced-motion: reduce)`.
- **Long track lists (+60 rows):** Stagger animation delays must only apply to the first 6 items (`:nth-child(-n+6)`) so long lists never feel sluggish.
- **ID preservation for JS bindings:** `#fs-quality-pill` must keep its exact `id="fs-quality-pill"` and `hidden` attribute so `app.js` L4102 (`$("#fs-quality-pill")`) updates it without breakage.

---

### Task 1: Fullscreen Header Quality Pill & Mode Switch Polish

**Files:**
- Modify: `static/index.html:299-335`
- Modify: `static/css/styles.css:2280-2375`
- Test: `tests/test_ui_polish.py`

**Interfaces:**
- Consumes: `#fs-quality-pill` JS updates in `static/js/app.js:4102-4108` (sets `textContent`, `.is-offline`, `hidden`).
- Produces: `#fs-quality-pill` inside `.fs-header-info` (removed from `.player-sub-row`), frosted `.fs-mode-switch` pill container, refined `.fs-header-meta` layout.

- [ ] **Step 1: Write the failing test in `tests/test_ui_polish.py`**

```python
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "static" / "index.html"
STYLES_CSS = ROOT / "static" / "css" / "styles.css"


class TestUiPolishTask1(unittest.TestCase):
    def test_fs_quality_pill_lives_in_fs_header_info_not_player_sub_row(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        header_match = re.search(r'<div class="fs-header-info">([\s\S]*?)</div>', html)
        self.assertIsNotNone(header_match)
        self.assertIn('id="fs-quality-pill"', header_match.group(1))
        sub_row_match = re.search(r'<div class="player-sub-row">([\s\S]*?)</div>', html)
        self.assertIsNotNone(sub_row_match)
        self.assertNotIn('id="fs-quality-pill"', sub_row_match.group(1))

    def test_fs_header_and_mode_switch_styles_exist(self):
        css = STYLES_CSS.read_text(encoding="utf-8")
        self.assertIn(".fs-header-info .source-quality-pill", css)
        self.assertIn("backdrop-filter: blur(", css)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m unittest tests/test_ui_polish.py -v`
Expected: FAIL (`id="fs-quality-pill"` still inside `.player-sub-row`).

- [ ] **Step 3: Move `#fs-quality-pill` to `.fs-header-info` in `static/index.html` and style `.fs-header-info` / `.fs-mode-switch` in `static/css/styles.css`**

In `static/index.html:304-332`:
- Move `<span class="source-quality-pill" id="fs-quality-pill" hidden></span>` into `.fs-header-info` directly below `#fs-album` (keeping exact `id`, class, and `hidden`).
- Remove it from `.player-sub-row` next to `#fs-artist`.

In `static/css/styles.css:2280-2375`:
- Give `.fs-header-info` `flex: 1; min-width: 0; display: flex; flex-direction: column; align-items: center; gap: 3px;` so long album titles truncate cleanly with `#fs-quality-pill` centered beneath as a compact pill (`.fs-header-info .source-quality-pill` with `margin-top: 2px; font-size: 0.62rem; padding: 2px 8px;`).
- Style `.fs-mode-switch` as a centered frosted capsule (`width: fit-content; margin: 0 auto 16px; padding: 4px; border-radius: var(--radius-pill); background: rgba(255, 255, 255, 0.06); border: 1px solid rgba(255, 255, 255, 0.08); backdrop-filter: blur(12px);`) with `.fs-mode-btn` transparent until `.active` (preserving `var(--accent)` active state).

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m unittest tests/test_ui_polish.py -v`
Expected: PASS (2 tests OK).

- [ ] **Step 5: Commit**

```bash
git add static/index.html static/css/styles.css tests/test_ui_polish.py
git commit -m "feat(ui): move fs-quality-pill to fullscreen header and polish mode switch"
```

---

### Task 2: Synced Lyrics Depth, Search Row Hover Polish & Home Hero Elevation

**Files:**
- Modify: `static/css/styles.css:665-745`, `1017-1130`, `1488-1530`, `3730-3805`
- Test: `tests/test_ui_polish.py`

**Interfaces:**
- Consumes: `.fs-substage .lyrics-container`, `.lyric-line`, `.track-row`, `.track-actions`, `.home-resume-hero`, `.quick-card`.
- Produces: Apple Music-inspired fullscreen lyrics mask/blur/scale, desktop-only hover reveal for `.track-actions`, specular highlight & smooth hover lift for Home hero and cards.

- [ ] **Step 1: Add failing tests to `tests/test_ui_polish.py`**

```python
class TestUiPolishTask2(unittest.TestCase):
    def test_fullscreen_lyrics_mask_and_blur_rules(self):
        css = STYLES_CSS.read_text(encoding="utf-8")
        self.assertIn(".fs-substage .lyrics-container", css)
        self.assertIn("mask-image: linear-gradient(", css)
        self.assertIn("filter: blur(", css)

    def test_track_actions_hover_reveal_is_desktop_pointer_only(self):
        css = STYLES_CSS.read_text(encoding="utf-8")
        self.assertIn("@media (hover: hover) and (pointer: fine)", css)
        self.assertIn(".track-row .track-actions", css)

    def test_home_hero_specular_highlight(self):
        css = STYLES_CSS.read_text(encoding="utf-8")
        self.assertIn("inset 0 1px 0 rgba(255, 255, 255,", css)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m unittest tests/test_ui_polish.py -v`
Expected: FAIL on the 3 new Task 2 tests.

- [ ] **Step 3: Apply surgical CSS upgrades in `static/css/styles.css`**

1. **Synced Lyrics (`L1488-1530`):**
   - Add `.fs-substage .lyrics-container` with `gap: 18px; padding: 28px 8px 56px; mask-image: linear-gradient(to bottom, transparent 0%, #000 10%, #000 88%, transparent 100%); -webkit-mask-image: linear-gradient(to bottom, transparent 0%, #000 10%, #000 88%, transparent 100%);`.
   - Give `.fs-substage .lyric-line` editorial sizing (`font-size: clamp(1.22rem, 2.5vw, 1.55rem); letter-spacing: -0.02em; line-height: 1.38; filter: blur(0.45px); transition: color 0.28s ease, transform 0.32s cubic-bezier(0.22, 1, 0.36, 1), filter 0.28s ease;`) and clear blur (`filter: blur(0)`) on `:hover` and `.active`.
2. **Search / Track Rows (`L1017-1130`):**
   - Add smooth transition on `.track-row` (`transition: background 0.18s ease, transform 0.16s cubic-bezier(0.22, 1, 0.36, 1);`) and `.track-thumb` (`transition: transform 0.22s cubic-bezier(0.22, 1, 0.36, 1), box-shadow 0.22s ease;`).
   - Inside `@media (hover: hover) and (pointer: fine)`, set `.track-row .track-actions { opacity: 0.28; transition: opacity 0.18s ease; }` and restore `opacity: 1;` on `.track-row:hover .track-actions`, `.track-row:focus-within .track-actions`, and `.track-row.playing .track-actions`, plus subtle thumb scale (`transform: scale(1.04)`) on `.track-row:hover .track-thumb`.
3. **Home Hero & Cards (`L665-745`, `L3730-3805`):**
   - Add specular top edge & smooth hover lift to `.home-resume-hero` (`box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.14), 0 14px 36px rgba(0, 0, 0, 0.38); transition: transform 0.28s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.24s ease, box-shadow 0.28s ease;`).
   - Refine `.quick-card` and `.mix-card` hover transitions to `cubic-bezier(0.22, 1, 0.36, 1)`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m unittest tests/test_ui_polish.py -v`
Expected: PASS (5 tests OK).

- [ ] **Step 5: Commit**

```bash
git add static/css/styles.css tests/test_ui_polish.py
git commit -m "feat(ui): polish synced lyrics, search track rows, and home hero depth"
```

---

### Task 3: Screen, Fullscreen Stage & Modal Transitions + Staggered Entrance

**Files:**
- Modify: `static/css/styles.css:2460-2505`, `3365-3430`
- Modify: `static/js/app.js` (only targeted range for fullscreen mode switch animation hook, if not already triggering `.subtab-enter`)
- Test: `tests/test_ui_polish.py`

**Interfaces:**
- Consumes: `.view-tab-enter`, `.subtab-enter`, `#modal-overlay`, `#modal-card`, `#fs-stage-player`, `#fs-stage-extra`.
- Produces: `@keyframes fsStageEnter`, `@keyframes modalCardEnter`, `@keyframes staggerFadeUp` (capped to `:nth-child(-n+6)`), and complete `@media (prefers-reduced-motion: reduce)` guards.

- [ ] **Step 1: Add failing tests to `tests/test_ui_polish.py`**

```python
class TestUiPolishTask3(unittest.TestCase):
    def test_modal_and_stage_transition_keyframes_exist(self):
        css = STYLES_CSS.read_text(encoding="utf-8")
        self.assertIn("@keyframes modalCardEnter", css)
        self.assertIn("@keyframes fsStageEnter", css)
        self.assertIn("@keyframes staggerFadeUp", css)
        self.assertIn(":nth-child(-n+6)", css)

    def test_reduced_motion_disables_new_animations_and_lyrics_blur(self):
        css = STYLES_CSS.read_text(encoding="utf-8")
        rm_blocks = re.findall(r'@media\s*\(prefers-reduced-motion:\s*reduce\)\s*\{([\s\S]*?)\n\}', css)
        combined = "\n".join(rm_blocks)
        self.assertIn(".modal-card", combined)
        self.assertIn(".fs-substage .lyric-line", combined)
        self.assertIn("filter: none !important", combined)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m unittest tests/test_ui_polish.py -v`
Expected: FAIL on the 2 new Task 3 tests.

- [ ] **Step 3: Implement screen, stage, modal, and stagger animations in `static/css/styles.css` (and bump `sw.js` cache if needed)**

1. In `static/css/styles.css:2460-2505`:
   - Add `@keyframes modalCardEnter` (`0% { opacity: 0; transform: translateY(10px) scale(0.96); } 100% { opacity: 1; transform: translateY(0) scale(1); }`) and apply `animation: modalCardEnter 0.24s cubic-bezier(0.22, 1, 0.36, 1) both;` on `.modal-overlay:not([hidden]) .modal-card`.
2. In `static/css/styles.css:3365-3430`:
   - Refine `.view-tab-enter` to `0.3s cubic-bezier(0.22, 1, 0.36, 1) both` and `.subtab-enter` to `0.24s cubic-bezier(0.22, 1, 0.36, 1) both`.
   - Add `@keyframes fsStageEnter` (`0% { opacity: 0; transform: translateY(8px) scale(0.99); } 100% { opacity: 1; transform: translateY(0) scale(1); }`) applied to `.fs-stage:not([hidden])`.
   - Add `@keyframes staggerFadeUp` applied strictly to `.view-tab-enter .quick-grid > :nth-child(-n+6)` and `.view-tab-enter .cards-grid > :nth-child(-n+6)` with tiny `30ms` step delays (`0ms..150ms`) so Home & Search cards cascade smoothly without slowing down long lists.
   - Extend `@media (prefers-reduced-motion: reduce)` to disable `.modal-card`, `.fs-stage`, staggered cards (`animation: none !important; transition: none !important;`), and `.fs-substage .lyric-line { filter: none !important; }`.

- [ ] **Step 4: Run full test suite & syntax checks**

Run: `.\.venv\Scripts\python.exe -m unittest discover -s tests -q`
Run: `node --check static/sw.js`
Expected: All tests PASS (55 tests OK) and JS syntax OK.

- [ ] **Step 5: Commit**

```bash
git add static/css/styles.css tests/test_ui_polish.py
git commit -m "feat(ui): add smooth screen, stage, modal, and staggered card transitions"
```
