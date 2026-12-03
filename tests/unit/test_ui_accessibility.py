"""UI-3: WCAG 2.2 AA kontrast, semantik etiketler ve CSS temizliği testleri."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "product" / "frontend"


class AccessibilityAndCssTests(unittest.TestCase):
    def test_live_events_page_has_viewport_label_live_region_and_no_low_contrast(self):
        html = (FRONTEND / "live-events.html").read_text(encoding="utf-8")
        self.assertIn('name="viewport"', html)
        self.assertIn('<label for="tenant">', html)
        self.assertIn('role="status" aria-live="polite"', html)
        self.assertNotIn("#cbd5e1", html)

    def test_phaser_scene_has_no_sub_aa_slate_text_on_dark_floor(self):
        js = (FRONTEND / "office" / "modules" / "phaser-scene.js").read_text(encoding="utf-8")
        self.assertNotIn("color: '#64748b'", js)

    def test_dashboard_module_table_headers_declare_col_scope(self):
        html = (FRONTEND / "office" / "scenes" / "dashboard.html").read_text(encoding="utf-8")
        thead = re.search(r"<thead>(.*?)</thead>", html, re.S)
        self.assertIsNotNone(thead)
        headers = re.findall(r"<th\b[^>]*>", thead.group(1))
        self.assertEqual(len(headers), 6)
        for th in headers:
            self.assertIn('scope="col"', th)

    def test_budget_progressbar_has_accessible_name(self):
        js = (FRONTEND / "office" / "modules" / "panels.js").read_text(encoding="utf-8")
        self.assertIn("bar.setAttribute('aria-label', 'Bütçe kullanımı')", js)

    def test_office_css_defines_badge_and_action_styles_without_dead_grid_rules(self):
        css = (FRONTEND / "assets" / "office.css").read_text(encoding="utf-8")
        self.assertIn(".badge {", css)
        self.assertIn(".memory-summary-input {", css)
        self.assertIn(".delivery-decision-actions {", css)
        self.assertNotIn("grid-row: 1 / span 2;\n    grid-area: auto;", css)


if __name__ == "__main__":
    unittest.main()
