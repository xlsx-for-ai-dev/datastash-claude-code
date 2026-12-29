#!/usr/bin/env python3
"""XLI-1471: the plugin lane lock lets an EPM-ruled hub stack claim together (stack lines on the cards).
Blind tests from the plan (ops/plans/XLI-1471-plan.md, Tests S1-S6): every expected string is copied from the plan.
A pair of claims is stacked only when both cards' comments carry the same line `stack: <cards> (EPM <n>)` naming both,
and every card that line names carries that same line. Any other pair keeps today's rule and today's message.
Harness: test_lanelock.LaneLockTest (made-up script; hubs are areas 18 and 43). LANELOCK_COMMENTS names a stub that
prints the comments for its last argument from a JSON map, writes a marker line per read, and exits with map["__rc__"].
On today's code S1 and S5 fail: the stacked claims are held ("holds hub area 18", "holds path README.md").
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_xli1471_stack.py"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_lanelock  # noqa: E402

LaneLockTest = test_lanelock.LaneLockTest

STUB = """import json, sys
m = json.load(open(sys.argv[1]))
with open(sys.argv[2], "a") as f:
    f.write(sys.argv[-1] + "\\n")
sys.stdout.write(m.get(sys.argv[-1], ""))
sys.exit(m.get("__rc__", 0))
"""
LINE3 = "stack: XLI-1 XLI-2 XLI-3 (EPM 9)"
OLD, NEW = "2026-12-29T01:00:00.000Z", "2026-12-29T20:00:00.000Z"
OLD2, OLD3 = "stack: XLI-1 XLI-2 (EPM 9)", LINE3
NEW3 = "stack: XLI-1 XLI-2 XLI-3 (EPM 10)"


def cmts(*pairs):
    """Comments as `linear-card comments` prints them: (createdAt, body) pairs, in the order given."""
    out = ""
    for i in range(0, len(pairs), 2):
        out += "--- %s  Robert Senoff\n%s\n\n" % (pairs[i], pairs[i + 1])
    return out + "%d comments on XLI-0\n" % (len(pairs) // 2)


class StackTest(LaneLockTest):
    def setUp(self):
        super().setUp()
        self.stub = os.path.join(self.tmp, "comments_stub.py")
        self.map = os.path.join(self.tmp, "comments.json")
        self.marker = os.path.join(self.tmp, "reads.txt")
        with open(self.stub, "w") as f:
            f.write(STUB)
        self.comments({})

    def comments(self, m):
        with open(self.map, "w") as f:
            json.dump(m, f)

    def run_tool(self, *args, env=None, **kw):
        env = dict(env or {})
        env.setdefault("LANELOCK_COMMENTS", "%s -I %s %s %s" % (sys.executable, self.stub, self.map, self.marker))
        return super().run_tool(*args, env=env, **kw)

    def reads(self):
        if not os.path.exists(self.marker):
            return []
        with open(self.marker) as f:
            return f.read().split()

    def assert_claimed(self, card, rc_out, areas, hubs, stacks_with, paths=0, epm=9):
        rc, out = rc_out
        self.assertEqual(rc, 0, out)
        lines = out.splitlines()
        self.assertEqual(lines[-1], self.claimed(card, self.base12, areas, hubs, paths), out)
        for other in stacks_with:
            self.assertIn("lanelock: %s stacks with %s (EPM %d)" % (card, other, epm), lines, out)
        self.assertIn(card + ".json", self.claims())

    def test_s1_mutual_stack_claims_together(self):
        """S1: XLI-1, XLI-2 and XLI-3 all carry the same stack line; hub cards claim beside each other."""
        self.comments({"XLI-1": "first\n" + LINE3 + "\n", "XLI-2": LINE3 + "\n", "XLI-3": "note\n" + LINE3 + "\n"})
        c1, c2, c3 = self.card("b", 18), self.card("b", 18), self.card("b", 43)
        self.assert_claimed("XLI-1", self.claim("XLI-1", c1), "18", "18", [])
        self.assert_claimed("XLI-2", self.claim("XLI-2", c2), "18", "18", ["XLI-1"])
        self.assert_claimed("XLI-3", self.claim("XLI-3", c3), "43", "43", ["XLI-1", "XLI-2"])
        self.assertEqual(self.claims(), ["XLI-1.json", "XLI-2.json", "XLI-3.json"])

    def test_s2_line_names_a_card_without_it_is_held(self):
        """S2 (negative control): XLI-1 and XLI-2 carry `stack: XLI-1 XLI-2 XLI-3 (EPM 9)`, XLI-3 has no line.
        So no pair is stacked: XLI-2 and XLI-3 are held with today's text."""
        self.comments({"XLI-1": LINE3 + "\n", "XLI-2": LINE3 + "\n", "XLI-3": "no stack here\n"})
        c1, c2, c3 = self.card("b", 50), self.card("b", 18), self.card("b", 43)
        self.assertEqual(self.claim("XLI-1", c1)[0], 0)
        self.assertEqual(self.claim("XLI-2", c2),
                         (1, "lanelock: held: XLI-2 waits: XLI-2 reaches hub area 18 and XLI-1 holds the lock"))
        self.assertEqual(self.claim("XLI-3", c3),
                         (1, "lanelock: held: XLI-3 waits: XLI-3 reaches hub area 43 and XLI-1 holds the lock"))
        self.assertEqual(self.claims(), ["XLI-1.json"])

    def test_one_sided_naming_is_held(self):
        """XLI-1's line names XLI-1 and XLI-2; XLI-2 carries no line, then the reverse: held both ways, today's text."""
        one = "stack: XLI-1 XLI-2 (EPM 9)\n"
        self.comments({"XLI-1": one, "XLI-2": ""})
        c1, c2 = self.card("b", 18), self.card("b", 18)
        self.assertEqual(self.claim("XLI-1", c1)[0], 0)
        self.assertEqual(self.claim("XLI-2", c2), (1, "lanelock: held: XLI-2 waits: XLI-1 holds hub area 18"))
        self.comments({"XLI-1": "", "XLI-2": one})
        self.assertEqual(self.claim("XLI-2", c2), (1, "lanelock: held: XLI-2 waits: XLI-1 holds hub area 18"))
        self.assertEqual(self.claims(), ["XLI-1.json"])

    def test_s3_different_epm_number_is_held(self):
        """S3: XLI-2's line says (EPM 8), the others (EPM 9): not the same line, held with today's text."""
        self.comments({"XLI-1": LINE3 + "\n", "XLI-2": "stack: XLI-1 XLI-2 XLI-3 (EPM 8)\n", "XLI-3": LINE3 + "\n"})
        c1, c2 = self.card("b", 18), self.card("b", 18)
        self.assertEqual(self.claim("XLI-1", c1)[0], 0)
        self.assertEqual(self.claim("XLI-2", c2), (1, "lanelock: held: XLI-2 waits: XLI-1 holds hub area 18"))

    def test_s4_failed_comment_read_is_held(self):
        """S4: the comment reader exits 1: no stack, held with today's text (not rc 4)."""
        self.comments({"XLI-1": LINE3 + "\n", "XLI-2": LINE3 + "\n", "XLI-3": LINE3 + "\n", "__rc__": 1})
        c1, c2 = self.card("b", 18), self.card("b", 18)
        self.assertEqual(self.claim("XLI-1", c1)[0], 0)
        self.assertEqual(self.claim("XLI-2", c2), (1, "lanelock: held: XLI-2 waits: XLI-1 holds hub area 18"))

    def test_s5_stacked_pair_sharing_a_path_claims(self):
        """S5: a stacked pair that shares a path (README.md) claims together."""
        self.comments({"XLI-1": LINE3 + "\n", "XLI-2": LINE3 + "\n", "XLI-3": LINE3 + "\n"})
        r1, r2 = self.card("readme"), self.card("readme")
        self.assert_claimed("XLI-1", self.claim("XLI-1", r1), "none", "none", [], paths=1)
        self.assert_claimed("XLI-2", self.claim("XLI-2", r2), "none", "none", ["XLI-1"], paths=1)

    def test_s6_unheld_pair_never_reads_comments(self):
        """S6: two non-hub cards on different areas claim as today and the comment reader is never run."""
        self.comments({"XLI-1": LINE3 + "\n", "XLI-2": LINE3 + "\n", "XLI-3": LINE3 + "\n"})
        c1, c2 = self.card("b", 48), self.card("b", 50)
        self.assertEqual(self.claim("XLI-1", c1), (0, self.claimed("XLI-1", self.base12, "48")))
        self.assertEqual(self.claim("XLI-2", c2), (0, self.claimed("XLI-2", self.base12, "50")))
        self.assertEqual(self.reads(), [])

    def test_unstacked_hub_pair_keeps_todays_rule(self):
        """No card carries a line: the hub pair is held exactly as test_w03 says."""
        c1, c2 = self.card("b", 50), self.card("b", 18)
        self.assertEqual(self.claim("XLI-1", c1)[0], 0)
        self.assertEqual(self.claim("XLI-2", c2),
                         (1, "lanelock: held: XLI-2 waits: XLI-2 reaches hub area 18 and XLI-1 holds the lock"))
        self.assertEqual(self.claims(), ["XLI-1.json"])


    # --- follow-up (PM ruling): a card's NEWEST stack comment is its stack; older stack comments are ignored.
    # The stub prints `linear-card comments` shape: "--- <createdAt>  <who>" then the body; the real tool lists the
    # newest comment first.
    def test_n1_newest_stack_line_counts(self):
        """Each card carries an older 2-card line (EPM 9) and a newer 3-card line (EPM 10): the newer one counts."""
        card = lambda: cmts(NEW, NEW3, OLD, OLD2)
        self.comments({"XLI-1": card(), "XLI-2": card(), "XLI-3": card()})
        c1, c2, c3 = self.card("b", 18), self.card("b", 18), self.card("b", 43)
        self.assert_claimed("XLI-1", self.claim("XLI-1", c1), "18", "18", [])
        self.assert_claimed("XLI-2", self.claim("XLI-2", c2), "18", "18", ["XLI-1"], epm=10)
        self.assert_claimed("XLI-3", self.claim("XLI-3", c3), "43", "43", ["XLI-1", "XLI-2"], epm=10)

    def test_n2_newest_is_by_time_not_print_order(self):
        """The same two lines printed oldest first: the comment with the later time still counts."""
        card = lambda: cmts(OLD, OLD2, NEW, NEW3)
        self.comments({"XLI-1": card(), "XLI-2": card(), "XLI-3": card()})
        c1, c2 = self.card("b", 18), self.card("b", 18)
        self.assert_claimed("XLI-1", self.claim("XLI-1", c1), "18", "18", [])
        self.assert_claimed("XLI-2", self.claim("XLI-2", c2), "18", "18", ["XLI-1"], epm=10)

    def test_n3_newest_line_must_be_mutual(self):
        """XLI-1 and XLI-2's newest line names XLI-1 XLI-2 XLI-3 (EPM 10); XLI-3's newest is still the old EPM 9 line.
        The newer line is not on every card it names: held with today's text."""
        self.comments({"XLI-1": cmts(NEW, NEW3, OLD, OLD3), "XLI-2": cmts(NEW, NEW3, OLD, OLD3),
                       "XLI-3": cmts(OLD, OLD3)})
        c1, c2, c3 = self.card("b", 18), self.card("b", 18), self.card("b", 43)
        self.assertEqual(self.claim("XLI-1", c1)[0], 0)
        self.assertEqual(self.claim("XLI-2", c2), (1, "lanelock: held: XLI-2 waits: XLI-1 holds hub area 18"))
        self.assertEqual(self.claim("XLI-3", c3), (1, "lanelock: held: XLI-3 waits: XLI-1 holds hub area 18"))
        self.assertEqual(self.claims(), ["XLI-1.json"])

    def test_n4_older_mutual_line_does_not_count(self):
        """Both cards share an older mutual line (EPM 9), but XLI-1's newest line (EPM 10) names XLI-3, which lacks it:
        the older line is ignored, so XLI-2 is held."""
        self.comments({"XLI-1": cmts(NEW, NEW3, OLD, OLD2), "XLI-2": cmts(OLD, OLD2), "XLI-3": ""})
        c1, c2 = self.card("b", 18), self.card("b", 18)
        self.assertEqual(self.claim("XLI-1", c1)[0], 0)
        self.assertEqual(self.claim("XLI-2", c2), (1, "lanelock: held: XLI-2 waits: XLI-1 holds hub area 18"))

for _n in dir(LaneLockTest):  # run only the stack cases here, not test_lanelock's W cases again
    if _n.startswith("test_"):
        setattr(StackTest, _n, None)
del LaneLockTest

if __name__ == "__main__":
    unittest.main()
