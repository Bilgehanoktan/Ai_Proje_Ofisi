"""UI-2: durum/filtre/rol/olay yüzeylerinin arka uç sözleşmesiyle eşleşmesi.

Statik HTML/CSS/JS incelemesidir; tarayıcıda çalışan arayüz kanıtı değildir.
"""

import re
import shutil
import subprocess
import unittest
from pathlib import Path

from company_os.runtime.live_task_runner import PILOT_ROLE_IDS

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "product" / "frontend"
DASHBOARD = (FRONTEND / "office" / "scenes" / "dashboard.html").read_text(encoding="utf-8")
OFFICE_CSS = (FRONTEND / "assets" / "office.css").read_text(encoding="utf-8")
LIVE_EVENTS = (FRONTEND / "live-events.html").read_text(encoding="utf-8")


def select_values(html: str, element_id: str) -> set[str]:
    match = re.search(rf'<select[^>]*id="{element_id}"[^>]*>(.*?)</select>', html, re.S)
    assert match, f"{element_id} bulunamadı"
    return set(re.findall(r'<option value="([^"]*)"', match.group(1)))


class JavaScriptUnitTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js kurulu değil; JS birim testleri çalışmadı")
    def test_node_suite_passes(self):
        files = sorted(str(path) for path in (ROOT / "tests" / "js").glob("*.test.mjs"))
        self.assertTrue(files, "tests/js altında test dosyası yok")
        result = subprocess.run(
            ["node", "--test", *files],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
            check=False,
        )
        self.assertEqual(result.returncode, 0, (result.stdout + result.stderr)[-3000:])


class RunFilterTests(unittest.TestCase):
    def test_filter_offers_every_visible_state(self):
        values = select_values(DASHBOARD, "office-runs-filter")
        self.assertTrue(
            {"ALL", "QUEUED", "RUNNING", "WAITING_HUMAN", "BLOCKED", "ACCEPTED", "REJECTED", "ERROR"}
            <= values
        )

    def test_waiting_human_and_blocked_have_status_colours(self):
        for state in ("WAITING_HUMAN", "BLOCKED"):
            with self.subTest(state=state):
                run_selector = f'[data-state="{state}"] > .run-card-head .run-status'
                tree_selector = f'.run-tree-node[data-state="{state}"] .run-tree-status'
                self.assertTrue(run_selector in OFFICE_CSS, f"{run_selector} stili yok")
                self.assertTrue(tree_selector in OFFICE_CSS, f"{tree_selector} stili yok")


class TaskFormTests(unittest.TestCase):
    def test_role_select_offers_every_backend_pilot_role(self):
        values = select_values(DASHBOARD, "office-task-role")
        self.assertTrue(PILOT_ROLE_IDS <= values, sorted(PILOT_ROLE_IDS - values))

    def test_read_path_field_is_only_for_research_tasks(self):
        self.assertTrue('id="office-task-read-path-field"' in DASHBOARD, "alan kapsayıcısı yok")
        main_js = (FRONTEND / "office" / "modules" / "main.js").read_text(encoding="utf-8")
        self.assertTrue("office-task-read-path-field" in main_js, "main.js alanı yönetmiyor")
        self.assertTrue("RESEARCH" in main_js, "main.js RESEARCH koşulunu bilmiyor")


class LiveEventsPageTests(unittest.TestCase):
    def test_live_events_reuses_the_single_event_list(self):
        self.assertTrue("SUPPORTED_SSE_EVENTS" in LIVE_EVENTS, "ortak liste kullanılmıyor")
        self.assertTrue("/office/modules/sse-client.js" in LIVE_EVENTS, "modül içe aktarılmıyor")
        self.assertTrue('"WorkerTaskClaimed"' not in LIVE_EVENTS, "olay listesi kopyalanmış")

    def test_dashboard_main_module_uses_shared_state_helpers(self):
        main_js = (FRONTEND / "office" / "modules" / "main.js").read_text(encoding="utf-8")
        self.assertTrue("countPendingApprovals" in main_js, "ortak sayaç kullanılmıyor")
        self.assertTrue(
            "pendingPromotions + unknownEffects," not in main_js, "KPI sayacı hâlâ eksik toplam"
        )


if __name__ == "__main__":
    unittest.main()
