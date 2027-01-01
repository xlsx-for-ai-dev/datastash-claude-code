"""XLI-1129b: the README no longer sends the person to the site for a yes (P1-P5)."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))

OLD = {
    "P1": "needs your yes on the datastash site",
    "P2": "need your click on the site",
    "P3": "without a site click",
    "P4": "person-only steps on the datastash site",
    "P5": "after one click on the datastash site",
}
NEW = {
    "P1": "needs your yes, typed in this session",
    "P2": "asks with effects still need your typed yes",
    "P3": "go without a held yes only through the plugin's own typed check",
    "P4": "the person-only steps, which wait for your typed yes",
    "P5": "after you type yes in this session, which only you can do",
}


def readme_text():
    with open(os.path.join(HERE, "..", "README.md")) as f:
        return re.sub(r"\s+", " ", f.read())


class ReadmeSiteLines(unittest.TestCase):
    def test_old_phrases_gone(self):
        text = readme_text()
        for k, p in OLD.items():
            self.assertNotIn(p, text, k)

    def test_new_phrases_present(self):
        text = readme_text()
        for k, p in NEW.items():
            self.assertIn(p, text, k)


if __name__ == "__main__":
    unittest.main()
