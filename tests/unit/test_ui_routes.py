"""UI-1: canlı ofis sunucusunun (:8765) sayfa rotaları ve güvenlik başlıkları.

Bu testler yalnız HTTP katmanını sınar; ajan çalışması veya Kernel kabulü kanıtı değildir.
"""

import json
import re
import unittest
from io import BytesIO
from wsgiref.util import setup_testing_defaults

from company_os.api.http.app import make_wsgi_app

HTML_PAGES = ("/", "/office", "/progress", "/tasks", "/live-events", "/preview/phaser")


def call(app, path):
    environ = {}
    setup_testing_defaults(environ)
    environ.update(REQUEST_METHOD="GET", PATH_INFO=path, QUERY_STRING="")
    environ["wsgi.input"] = BytesIO(b"")
    seen = {}

    def start_response(status, headers):
        seen["status"] = status
        seen["headers"] = {k.lower(): v for k, v in headers}

    body = b"".join(app(environ, start_response))
    return seen["status"], seen["headers"], body


class LiveOfficeRouteTests(unittest.TestCase):
    def setUp(self):
        self.app = make_wsgi_app()

    def test_progress_page_renders_instead_of_crashing(self):
        status, headers, body = call(self.app, "/progress")
        self.assertEqual(status, "200 OK")
        self.assertTrue(headers["content-type"].startswith("text/html"))
        self.assertIn("Proje ne durumda?", body.decode("utf-8"))

    def test_linked_stylesheets_and_task_assets_are_served(self):
        expected = {
            "/progress.css": "text/css",
            "/tasks.css": "text/css",
            "/tasks.js": "text/javascript",
        }
        for path, kind in expected.items():
            with self.subTest(path=path):
                status, headers, body = call(self.app, path)
                self.assertEqual(status, "200 OK")
                self.assertTrue(headers["content-type"].startswith(kind))
                self.assertTrue(body)

    def test_every_nav_target_of_the_progress_page_resolves(self):
        _, _, body = call(self.app, "/progress")
        html = body.decode("utf-8")
        targets = set(re.findall(r'(?:href|src)="(/[^"#?]*)"', html))
        self.assertTrue({"/tasks", "/office", "/tasks.css", "/progress.css"} <= targets)
        for path in sorted(targets):
            with self.subTest(path=path):
                status, _, _ = call(self.app, path)
                self.assertEqual(status, "200 OK")

    def test_office_alias_serves_the_same_dashboard_as_root(self):
        root_status, _, root_body = call(self.app, "/")
        office_status, _, office_body = call(self.app, "/office")
        self.assertEqual((root_status, office_status), ("200 OK", "200 OK"))
        self.assertEqual(root_body, office_body)

    def test_connection_state_is_explicitly_unconfigured_here(self):
        status, _, body = call(self.app, "/api/connection")
        self.assertEqual(status, "200 OK")
        self.assertEqual(
            json.loads(body), {"configured": False, "execution_verified": False}
        )

    def test_unknown_route_stays_404(self):
        self.assertTrue(call(self.app, "/tasks.py")[0].startswith("404"))
        self.assertTrue(call(self.app, "/../app.py")[0].startswith("404"))


class HtmlSecurityHeaderTests(unittest.TestCase):
    def setUp(self):
        self.app = make_wsgi_app()

    def test_html_pages_send_frame_and_content_security_headers(self):
        for path in HTML_PAGES:
            with self.subTest(path=path):
                status, headers, _ = call(self.app, path)
                self.assertEqual(status, "200 OK")
                csp = headers["content-security-policy"]
                self.assertIn("default-src 'self'", csp)
                self.assertIn("frame-ancestors 'none'", csp)
                self.assertIn("base-uri 'none'", csp)
                self.assertNotIn("unsafe-inline", csp)
                self.assertNotIn("unsafe-eval", csp)
                self.assertEqual(headers["x-frame-options"], "DENY")
                self.assertEqual(headers["x-content-type-options"], "nosniff")
                self.assertEqual(headers["referrer-policy"], "no-referrer")

    def test_inline_blocks_are_allowed_only_by_hash(self):
        for path in HTML_PAGES:
            with self.subTest(path=path):
                _, headers, body = call(self.app, path)
                html = body.decode("utf-8")
                csp = headers["content-security-policy"]
                for tag in ("script", "style"):
                    inline = [
                        block
                        for attrs, block in re.findall(
                            rf"<{tag}([^>]*)>(.*?)</{tag}>", html, re.S
                        )
                        if "src=" not in attrs and block.strip()
                    ]
                    if inline:
                        self.assertIn("'sha256-", csp, f"{path}: inline {tag} needs a hash")

    def test_pages_never_use_inline_style_attributes(self):
        for path in HTML_PAGES:
            with self.subTest(path=path):
                _, _, body = call(self.app, path)
                self.assertIsNone(
                    re.search(r'<[a-zA-Z][^>]*\sstyle="', body.decode("utf-8")),
                    f"{path} would be blocked by the style CSP",
                )


if __name__ == "__main__":
    unittest.main()
