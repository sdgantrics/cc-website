"""Share-tag helper: canonical URLs, escaping, 404, and no duplicate tags."""

import unittest

import extras


HOME = """<!DOCTYPE html>
<html lang="en">
<head>
<title>Construction Conversations | Whole Careers</title>
<meta name="description" content="The construction podcast for everything they don't teach you.">
<link rel="icon" href="assets/img/cc-logo.png">
</head>
<body>
<p>Visible copy stays put.</p>
</body>
</html>
"""

EPISODE = """<!DOCTYPE html>
<html lang="en">
<head>
<!-- GUEST DATA PLACEHOLDER: prepend them to the <title> and <h1>, e.g.
     "Jane Doe, VP of VDC at Example Co: &quot;Quoted&quot; &amp; Advice" -->
<title>&quot;Quoted&quot; &amp; Advice | Construction Conversations</title>
<meta name="description" content="Join us on &quot;Construction Conversations&quot; about VDC &amp; culture.">
</head>
<body></body>
</html>
"""

QUOTED = """<!DOCTYPE html>
<html lang="en">
<head>
<title>&quot;I&#x27;m Going In Surgical&quot;: Culture &amp; Hard-Won Advice</title>
<meta name="description" content="Join us on &quot;Construction Conversations&quot; about VDC &amp; culture.">
</head>
<body></body>
</html>
"""

NOT_FOUND = """<!DOCTYPE html>
<html lang="en">
<head>
<title>Page not found | Construction Conversations</title>
<meta name="description" content="That address is not on Construction Conversations.">
</head>
<body></body>
</html>
"""

REDIRECT = """<!DOCTYPE html>
<html lang="en">
<head>
<title>Redirect</title>
<link rel="canonical" href="https://constructionconversations.com/episodes/ran-2026-11-10.html">
</head>
<body></body>
</html>
"""


class ShareTagsTest(unittest.TestCase):
    def test_homepage_canonical_is_the_site_root(self):
        out = extras.apply_share_tags(HOME, "index.html")
        self.assertIn('<link rel="canonical" href="https://constructionconversations.com/">', out)
        self.assertIn('<meta property="og:url" content="https://constructionconversations.com/">', out)
        self.assertIn(
            '<meta property="og:description" content="The construction podcast for everything they don\'t teach you.">',
            out,
        )
        self.assertNotIn("index.html", out.split("<body>", 1)[0])
        self.assertIn("<p>Visible copy stays put.</p>", out)

    def test_episode_comment_title_is_ignored(self):
        out = extras.apply_share_tags(EPISODE, "episodes/ep-058.html")
        self.assertIn(
            '<meta property="og:title" content="&quot;Quoted&quot; &amp; Advice | Construction Conversations">',
            out,
        )
        self.assertNotIn("Jane Doe", out.split("<body>", 1)[0].split("-->", 1)[-1])

    def test_other_pages_keep_the_html_address(self):
        for rel in ("field-memory.html", "field-read.html", "episodes/ep-022.html"):
            out = extras.apply_share_tags(HOME, rel)
            url = f"https://constructionconversations.com/{rel}"
            self.assertIn(f'<link rel="canonical" href="{url}">', out, rel)
            self.assertIn(f'<meta property="og:url" content="{url}">', out, rel)

    def test_quotes_and_ampersands_are_escaped_once(self):
        out = extras.apply_share_tags(QUOTED, "episodes/ep-058.html")
        self.assertIn(
            '<meta property="og:title" content="&quot;I&#x27;m Going In Surgical&quot;: Culture &amp; Hard-Won Advice">',
            out,
        )
        self.assertIn(
            '<meta property="og:description" content="Join us on &quot;Construction Conversations&quot; about VDC &amp; culture.">',
            out,
        )
        self.assertNotIn("&amp;amp;", out)
        self.assertNotIn("&amp;quot;", out)
        self.assertNotIn("&amp;#x27;", out)

    def test_404_has_preview_tags_without_canonical_or_og_url(self):
        out = extras.apply_share_tags(NOT_FOUND, "404.html")
        self.assertNotIn('rel="canonical"', out)
        self.assertNotIn("og:url", out)
        self.assertIn('<meta property="og:title" content="Page not found | Construction Conversations">', out)
        self.assertIn('<meta name="twitter:card" content="summary">', out)
        self.assertIn(
            '<meta property="og:image" content="https://constructionconversations.com/assets/img/cover-art.jpg">',
            out,
        )

    def test_legacy_special_redirects_are_left_alone(self):
        self.assertEqual(extras.apply_share_tags(REDIRECT, "episodes/special-1.html"), REDIRECT)

    def test_second_pass_does_not_duplicate_tags(self):
        once = extras.apply_share_tags(HOME, "index.html")
        twice = extras.apply_share_tags(once, "index.html")
        self.assertEqual(once, twice)
        self.assertEqual(twice.count('rel="canonical"'), 1)
        self.assertEqual(twice.count('property="og:title"'), 1)
        self.assertEqual(twice.count('name="twitter:card"'), 1)


if __name__ == "__main__":
    unittest.main()
