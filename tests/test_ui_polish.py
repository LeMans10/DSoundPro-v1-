"""Structural and CSS polish tests for DSoundPro UI/UX & transitions."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "static" / "index.html"
STYLES_CSS = ROOT / "static" / "css" / "styles.css"


class TestUiPolishTask1(unittest.TestCase):
    def test_fs_quality_pill_lives_in_fs_header_info_not_player_sub_row(self) -> None:
        html = INDEX_HTML.read_text(encoding="utf-8")
        header_match = re.search(r'<div class="fs-header-info">([\s\S]*?)</div>', html)
        self.assertIsNotNone(header_match)
        self.assertIn('id="fs-quality-pill"', header_match.group(1))
        sub_row_match = re.search(r'<div class="player-sub-row">([\s\S]*?)</div>', html)
        self.assertIsNotNone(sub_row_match)
        self.assertNotIn('id="fs-quality-pill"', sub_row_match.group(1))

    def test_fs_header_and_mode_switch_styles_exist(self) -> None:
        css = STYLES_CSS.read_text(encoding="utf-8")
        self.assertIn(".fs-header-info .source-quality-pill", css)
        self.assertIn(".fs-mode-switch", css)
        self.assertIn("backdrop-filter: blur(12px)", css)


class TestUiPolishTask2(unittest.TestCase):
    def test_fullscreen_lyrics_mask_and_blur_rules(self) -> None:
        css = STYLES_CSS.read_text(encoding="utf-8")
        self.assertIn(".fs-substage .lyrics-container", css)
        self.assertIn("mask-image: linear-gradient(", css)
        self.assertIn("filter: blur(", css)

    def test_track_actions_hover_reveal_is_desktop_pointer_only(self) -> None:
        css = STYLES_CSS.read_text(encoding="utf-8")
        self.assertIn("@media (hover: hover) and (pointer: fine)", css)
        self.assertIn(".track-row .track-actions", css)

    def test_home_hero_specular_highlight(self) -> None:
        css = STYLES_CSS.read_text(encoding="utf-8")
        self.assertIn("inset 0 1px 0 rgba(255, 255, 255,", css)


if __name__ == "__main__":
    unittest.main()
