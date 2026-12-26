"""Built HTML cache-busts style.css with an 8-char SHA-256 prefix."""

import hashlib
import unittest
from pathlib import Path

import extras

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"


class CssCacheBustTest(unittest.TestCase):
    def test_built_html_links_hashed_stylesheet(self):
        if not (SITE / "translator.html").exists():
            extras.build_translator(ROOT / "templates")
        extras.apply_css_cache_bust_to_site()
        digest = hashlib.sha256((SITE / "assets/css/style.css").read_bytes()).hexdigest()[:8]
        self.assertRegex(digest, r"^[0-9a-f]{8}$")
        pages = {
            "translator.html": f'href="assets/css/style.css?v={digest}"',
            "episodes/ep-001.html": f'href="../assets/css/style.css?v={digest}"',
        }
        for rel, href in pages.items():
            text = (SITE / rel).read_text()
            self.assertIn(href, text, rel)
            extras.apply_css_cache_bust_to_site()
            self.assertEqual((SITE / rel).read_text(), text, rel)
