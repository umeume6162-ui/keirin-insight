"""Keep the public JRA research summary static and free of private source links."""
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
import unittest


class ResearchArticles(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.sections = {}
        self.current = None

    def handle_starttag(self, tag, pairs):
        attrs = dict(pairs)
        ident = attrs.get("id", "")
        if ident:
            self.ids.append(ident)
        if tag == "article" and ident.startswith("JRA-R-"):
            self.current = ident
            self.sections[ident] = {"heading": attrs.get("aria-labelledby"), "links": [],
                                    "text": [], "unsafe": []}
        if self.current:
            section = self.sections[self.current]
            if tag == "a":
                section["links"].append(attrs.get("href", ""))
            if tag in {"script", "iframe", "form", "object"} or any(
                key.startswith("on") for key in attrs
            ):
                section["unsafe"].append(tag)

    def handle_endtag(self, tag):
        if tag == "article":
            self.current = None

    def handle_data(self, data):
        if self.current:
            self.sections[self.current]["text"].append(data)


class TestPublicResearchSummary(unittest.TestCase):
    def test_summary_integrity(self):
        page = Path(__file__).resolve().parents[1] / "jra-research.html"
        parser = ResearchArticles()
        parser.feed(page.read_text(encoding="utf-8"))
        self.assertEqual(len(parser.ids), len(set(parser.ids)))
        self.assertIn("JRA-R-20261205-FRAME-GOOD-MULTI-V1", parser.sections)
        for section in parser.sections.values():
            self.assertIn(section["heading"], parser.ids)
            self.assertFalse(section["unsafe"])
            self.assertTrue(section["links"])
            self.assertNotIn("docs.google", " ".join(section["text"]).lower())
            for link in section["links"]:
                source = urlsplit(link)
                self.assertEqual((source.scheme, source.netloc), ("https", "www.jra.go.jp"))
        summary = " ".join(parser.sections["JRA-R-20261205-FRAME-GOOD-MULTI-V1"]["text"])
        for value in ("106レース", "64/417", "116/501", "61/313", "77/368", "13/88", "20/71"):
            self.assertIn(value, summary)


if __name__ == "__main__":
    unittest.main()
