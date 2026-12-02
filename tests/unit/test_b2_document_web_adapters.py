"""Unit tests for Faz B2: Docling PDF & Crawl4AI Web Adapters (MOD-013)."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import pathlib
import tempfile
import threading
import unittest

from company_os.broker.https_allowlist import HttpsAllowlistPolicy
from company_os.integrations.document_web_adapters import (
    CRAWL4AI_GATE,
    DOCLING_GATE,
    Crawl4AiWebAdapter,
    DoclingPdfAdapter,
    detect_b2_adapters,
)


class _SampleHtmlHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        body = (
            b"<html><head><title>Sozlesme Ozeti</title>"
            b"<style>body{color:red}</style><script>alert(1)</script></head>"
            b"<body><h1>Madde 1</h1><p>Yukumluluk metni <a href='https://example.org/doc'>detay</a>.</p></body></html>"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class TestB2DocumentWebAdapters(unittest.TestCase):
    def test_10_point_gates_and_detection(self) -> None:
        self.assertTrue(DOCLING_GATE.is_passed())
        self.assertTrue(CRAWL4AI_GATE.is_passed())
        status = detect_b2_adapters()
        self.assertTrue(status["docling"]["gate_passed"])
        self.assertTrue(status["crawl4ai"]["gate_passed"])
        self.assertEqual(status["docling"]["authority_mode"], "READ_ONLY_EXTRACTION_MOD_013")
        self.assertEqual(status["crawl4ai"]["authority_mode"], "READ_ONLY_EXTRACTION_MOD_013")

    def test_docling_pdf_adapter_extracts_valid_pdf_and_blocks_escapes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "ws"
            root.mkdir()
            pdf_file = root / "report.pdf"
            pdf_bytes = (
                b"%PDF-1.4\n1 0 obj << /Type /Page >> endobj\n"
                b"2 0 obj << >> stream\nBT (AI Proje Ofisi B2 PDF Test) Tj ET\nendstream endobj\n%%EOF\n"
            )
            pdf_file.write_bytes(pdf_bytes)

            adapter = DoclingPdfAdapter(root, max_pdf_bytes=1024 * 1024)
            res = adapter.parse_pdf("report.pdf")
            self.assertEqual(res.source_path, "report.pdf")
            self.assertEqual(res.page_count, 1)
            self.assertIn("AI Proje Ofisi B2 PDF Test", res.extracted_text)
            self.assertEqual(len(res.content_sha256), 64)
            self.assertEqual(res.authority_mode, "READ_ONLY_EXTRACTION_MOD_013")

            # Reject invalid PDF magic header
            fake_pdf = root / "fake.pdf"
            fake_pdf.write_bytes(b"NOT_A_PDF_HEADER")
            with self.assertRaisesRegex(ValueError, "INVALID_PDF_HEADER"):
                adapter.parse_pdf("fake.pdf")

            # Reject path traversal outside workspace
            outside = pathlib.Path(tmp) / "outside.pdf"
            outside.write_bytes(pdf_bytes)
            with self.assertRaisesRegex(PermissionError, "PDF_PATH_OUTSIDE_WORKSPACE"):
                adapter.parse_pdf("../outside.pdf")

            # Reject oversized PDF
            tiny_adapter = DoclingPdfAdapter(root, max_pdf_bytes=16)
            with self.assertRaisesRegex(ValueError, "PDF_SIZE_LIMIT_EXCEEDED"):
                tiny_adapter.parse_pdf("report.pdf")

    def test_crawl4ai_adapter_enforces_allowlist_ssrf_and_extracts_markdown(self) -> None:
        server = HTTPServer(("127.0.0.1", 0), _SampleHtmlHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            policy = HttpsAllowlistPolicy(
                allowed_domains=frozenset({"127.0.0.1"}),
                allow_loopback_http=True,
                max_response_bytes=64 * 1024,
            )
            adapter = Crawl4AiWebAdapter(policy)
            res = adapter.fetch_and_extract(f"http://127.0.0.1:{port}/page")
            self.assertEqual(res.title, "Sozlesme Ozeti")
            self.assertIn("# Madde 1", res.markdown)
            self.assertIn("Yukumluluk metni", res.markdown)
            self.assertNotIn("alert(1)", res.markdown)
            self.assertNotIn("color:red", res.markdown)
            self.assertEqual(res.links, ("https://example.org/doc",))
            self.assertEqual(len(res.raw_sha256), 64)

            # Fail-closed SSRF / non-allowlisted domain / credential URL checks
            strict_policy = HttpsAllowlistPolicy(allowed_domains=frozenset({"docs.example.com"}))
            strict_adapter = Crawl4AiWebAdapter(strict_policy)
            with self.assertRaisesRegex(PermissionError, "SSRF_IP_BLOCKED"):
                strict_adapter.fetch_and_extract("https://169.254.169.254/latest/meta-data/")
            with self.assertRaisesRegex(PermissionError, "DOMAIN_NOT_ALLOWLISTED"):
                strict_adapter.fetch_and_extract("https://evil.example.net/steal")
            with self.assertRaisesRegex(ValueError, "CREDENTIALS_IN_URL_FORBIDDEN"):
                strict_adapter.fetch_and_extract("https://user:pass@docs.example.com/")
        finally:
            server.shutdown()
            server.server_close()

    def test_owner_approved_https_domains_config_loads_and_validates(self) -> None:
        from scripts.operations.start_office_local import load_allowed_https_domains_file

        cfg_path = pathlib.Path(__file__).resolve().parents[2] / "config" / "allowed-https-domains.json"
        domains = load_allowed_https_domains_file(str(cfg_path))
        self.assertGreaterEqual(len(domains), 90)
        self.assertIn("www.mevzuat.gov.tr", domains)
        self.assertIn("docs.python.org", domains)
        policy = HttpsAllowlistPolicy(allowed_domains=domains)
        self.assertEqual(policy.validate_url("https://docs.python.org/3/"), "https://docs.python.org/3/")
        with self.assertRaisesRegex(PermissionError, "DOMAIN_NOT_ALLOWLISTED"):
            policy.validate_url("https://untrusted.example.invalid/")
        with self.assertRaisesRegex(PermissionError, "SSRF_IP_BLOCKED"):
            policy.validate_url("https://169.254.169.254/latest/meta-data/")


if __name__ == "__main__":
    unittest.main()
