"""Skills library checks: Claude frontmatter, zip shape, old-URL redirect."""

import json
import subprocess
import unittest
import zipfile
from pathlib import Path

import extras

ROOT = Path(__file__).resolve().parents[1]


class LegacyRedirectTest(unittest.TestCase):
    def test_deck_pdfs_go_to_the_library(self):
        for name in extras.LEGACY_PDFS:
            for path in (f"/assets/{name}", f"/assets/{name.upper()}", f"/{name}"):
                self.assertEqual(extras.legacy_library_redirect(path), "/lessons.html", path)

    def test_retired_lesson_pages_go_to_the_library(self):
        for path in ("/50-lessons.html", "/50-lessons", "/lessons-archive.html", "/foo/50-lessons.html"):
            self.assertEqual(extras.legacy_library_redirect(path), "/lessons.html", path)

    def test_live_pages_stay_put(self):
        for path in ("/lessons.html", "/index.html", "/episodes/ep-045.html", "/assets/cc-logo.png", ""):
            self.assertEqual(extras.legacy_library_redirect(path), "", path)

    def test_browser_script_matches(self):
        cases = [
            {"path": "/assets/cc-expensive-lessons-deck.pdf", "expect": "/lessons.html"},
            {"path": "/assets/cc-expensive-lessons-super.pdf", "expect": "/lessons.html"},
            {"path": "/assets/cc-expensive-lessons-pm.pdf", "expect": "/lessons.html"},
            {"path": "/assets/cc-expensive-lessons-exec.pdf", "expect": "/lessons.html"},
            {"path": "/assets/cc-50-expensive-lessons.pdf", "expect": "/lessons.html"},
            {"path": "/50-lessons.html", "expect": "/lessons.html"},
            {"path": "/lessons.html", "expect": ""},
            {"path": "/episodes/ep-045.html", "expect": ""},
        ]
        program = (
            extras.legacy_redirect_script()
            + "const cases = "
            + json.dumps(cases)
            + ";\n"
            + "for (const c of cases) {\n"
            + "  const got = legacyLibraryRedirect(c.path) || '';\n"
            + "  if (got !== c.expect) {\n"
            + "    console.error(c.path, JSON.stringify(got), JSON.stringify(c.expect));\n"
            + "    process.exit(1);\n"
            + "  }\n"
            + "}\n"
            + "console.log('js redirect cases', cases.length);\n"
        )
        subprocess.run(["node", "-e", program], check=True, cwd=ROOT)


class SkillFilesTest(unittest.TestCase):
    def test_frontmatter_and_one_liners(self):
        records = extras.load_skill_records()
        self.assertEqual(len(records), 11)
        for row in records:
            self.assertEqual(row["_issues"], [], row["slug"])
            fm = extras.skill_frontmatter(row["_text"])
            self.assertEqual(fm["name"], row["slug"])
            self.assertEqual(row["one_liner"], extras.first_sentence(fm["description"]))

    def test_zip_has_the_folder_at_the_top(self):
        raw = b"---\nname: trial-lawyer-lens\ndescription: Test.\n---\n\n# Hi\n"
        dest = ROOT / "site" / "skills" / "_zip-test.zip"
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            extras.write_skill_zip(dest, "trial-lawyer-lens", raw)
            with zipfile.ZipFile(dest) as zf:
                self.assertEqual(zf.namelist(), ["trial-lawyer-lens/SKILL.md"])
                self.assertEqual(zf.read("trial-lawyer-lens/SKILL.md"), raw)
        finally:
            dest.unlink(missing_ok=True)

    def test_book_disclaimer_sits_under_the_credit_line(self):
        books = [
            "the-goal",
            "how-big-things-get-done",
            "lean-thinking",
            "the-toyota-way",
            "the-five-dysfunctions-of-a-team",
        ]
        line = "Based on ideas from the book. Not endorsed by the author(s)."
        for slug in books:
            lines = (ROOT / "skills" / slug / "SKILL.md").read_text().splitlines()
            idx = next(i for i, row in enumerate(lines) if row.startswith("Based on ideas from *"))
            self.assertEqual(lines[idx + 1], line, slug)

    def test_procore_line_is_unchanged(self):
        text = (ROOT / "skills" / "ops-executive-rollout-lens" / "SKILL.md").read_text()
        self.assertIn("audit overage", text)
        self.assertNotIn("Not endorsed by the author(s).", text)


if __name__ == "__main__":
    unittest.main()
