"""UX: Koyu/Açık tema ve ekran paylaşımı gizlilik maskesi kontrolleri."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "product" / "frontend"


class ThemeAndPrivacyMaskTests(unittest.TestCase):
    def test_tokens_and_office_css_define_dark_theme_and_privacy_mask(self):
        tokens = (FRONTEND / "assets" / "tokens.css").read_text(encoding="utf-8")
        office = (FRONTEND / "assets" / "office.css").read_text(encoding="utf-8")
        self.assertIn('[data-theme="dark"]', tokens)
        self.assertIn('[data-theme="dark"] .office-dashboard', office)
        self.assertIn("body.privacy-mask", office)

    def test_dashboard_and_main_js_wire_theme_and_privacy_toggles(self):
        html = (FRONTEND / "office" / "scenes" / "dashboard.html").read_text(encoding="utf-8")
        js = (FRONTEND / "office" / "modules" / "main.js").read_text(encoding="utf-8")
        self.assertIn('id="toggle-theme"', html)
        self.assertIn('id="toggle-privacy-mask"', html)
        self.assertIn("toggle-theme", js)
        self.assertIn("toggle-privacy-mask", js)

    def test_dashboard_and_js_wire_dry_run_substeps_and_onboarding_wizard(self):
        html = (FRONTEND / "office" / "scenes" / "dashboard.html").read_text(encoding="utf-8")
        main_js = (FRONTEND / "office" / "modules" / "main.js").read_text(encoding="utf-8")
        panels_js = (FRONTEND / "office" / "modules" / "panels.js").read_text(encoding="utf-8")
        self.assertIn('id="office-task-dry-run"', html)
        self.assertIn('id="office-dry-run-preview"', html)
        self.assertIn('id="role-onboarding-wizard"', html)
        self.assertIn("buildDryRunPreview", main_js)
        self.assertIn("buildCandidateRoleDraft", main_js)
        self.assertIn("deriveAgentSubstep", panels_js)

    def test_virtual_office_appears_above_task_form_and_canvas_draws_rich_office(self):
        html = (FRONTEND / "office" / "scenes" / "dashboard.html").read_text(encoding="utf-8")
        canvas_js = (FRONTEND / "office" / "modules" / "office-canvas.js").read_text(encoding="utf-8")
        office_pos = html.index('id="office"')
        task_pos = html.index('id="live-task-panel"')
        self.assertLess(office_pos, task_pos, "Sanal ofis ilk bakışta görev formundan önce gelmeli")
        self.assertIn("drawDeskCluster", canvas_js)
        self.assertIn("deriveAgentSubstep", canvas_js)
        self.assertIn("data-theme", canvas_js)

    def test_expand_mode_sets_inert_and_budget_has_legend_and_no_dead_agent_detail(self):
        main_js = (FRONTEND / "office" / "modules" / "main.js").read_text(encoding="utf-8")
        panels_js = (FRONTEND / "office" / "modules" / "panels.js").read_text(encoding="utf-8")
        office_css = (FRONTEND / "assets" / "office.css").read_text(encoding="utf-8")
        self.assertIn(".inert =", main_js)
        self.assertIn("budget-legend", panels_js)
        self.assertIn(".budget-legend", office_css)
        self.assertFalse(
            (FRONTEND / "office" / "modules" / "agent-detail.js").exists(),
            "Kullanılmayan agent-detail.js kaldırılmalı",
        )


if __name__ == "__main__":
    unittest.main()
