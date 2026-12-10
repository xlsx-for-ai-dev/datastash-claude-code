#!/usr/bin/env python3
"""XLI-887 part 1: `plugin-release pin V` pushes the pin commit to the release branch the vV tag was actually cut on.
After the gate and the pin commit, the tool looks only at the remote's branches named release-V and release-V-rN
(N >= 2), never at stale local refs and never at other versions' branches or other names:
- exactly one of them holds the vV tag commit AND its tip is an ancestor of HEAD: a plain fast-forward push to it, and
  the done line names it;
- no branch named for V exists on the remote: release-V, as before (w14, w20 in test_selfupdate.py);
- branches named for V exist but none matches, or two or more match: refused before any push, naming them, and
  nothing on the remote changes.
Every case runs the real tools/plugin-release (and tools/release-gate) in a throwaway repo whose remote "deploy" is a
throwaway bare repo (test_selfupdate.GateBase); never a real remote.
Run: python3 -I test/test_plugin_release_pin.py"""
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_selfupdate import GateBase, git  # noqa: E402  (the same throwaway repo, bare remote and records)

PIN_SUBJECT = "Pin the marketplace to v{v}"


def word(branch):
    """A regex for branch as a whole name: release-1.0.0 does not match inside release-1.0.0-r2 or release-1.0.01."""
    return rf"(?<![\w.-]){re.escape(branch)}(?![\w.-])"


class PinTarget(GateBase):
    """tools/plugin-release pin: which remote release branch gets the pin commit."""

    # helpers: the throwaway remote
    def heads(self):
        """{branch: commit} for every refs/heads/* on the bare remote."""
        out = subprocess.run(["git", "-C", self.bare, "for-each-ref", "--format=%(refname:strip=2) %(objectname)",
                              "refs/heads/"], capture_output=True, text=True, check=True).stdout
        return dict(line.split() for line in out.splitlines() if line.strip())

    def push(self, rev, branch):
        git(self.repo, "push", "-q", "deploy", f"{rev}:refs/heads/{branch}")

    def remote_only_branch(self, branch, sha):
        """Make a branch on the bare remote only (no local remote-tracking ref); sha's objects must be there."""
        git(self.bare, "update-ref", f"refs/heads/{branch}", sha)

    # helpers: building releases
    def start_and_land(self, v):
        """A reviewed card XLI-7, then plugin-release start V and land XLI-7. HEAD = the merge on local release-V."""
        self.c7 = self.card("XLI-7 B: the fix")
        rc, out = self.pr("start", v)
        self.assertEqual(rc, 0, out)
        rc, out = self.pr("land", "XLI-7", self.c7)
        self.assertEqual(rc, 0, out)

    def branch_from(self, branch, base, note):
        """A local branch from base with the card merged (unless base already has it) and one file of its own."""
        git(self.repo, "checkout", "-q", "-b", branch, base)
        if not self.has(self.c7):
            git(self.repo, "merge", "--no-ff", "-q", "-m", f"Merge XLI-7 ({self.c7}) into {branch}", self.c7)
        with open(os.path.join(self.repo, f"{note}.txt"), "w") as f:
            f.write(note + "\n")

    def has(self, sha):
        r = subprocess.run(["git", "-C", self.repo, "merge-base", "--is-ancestor", sha, "HEAD"], capture_output=True)
        return r.returncode == 0

    def tag(self, r):
        """Review R (HEAD) and run plugin-release tag; vV must reach the remote at R."""
        self.assertEqual(self.head(), r)
        self.review(r)
        rc, out = self.pr("tag")
        self.assertEqual(rc, 0, out)
        return out

    def superseded(self, cuts, v="1.0.0"):
        """The 1.0.137 shape: release-V holds a superseded release commit (pushed), then release-V-r2 .. -r<cuts+1>
        are each cut from M with their own release commit and pushed. HEAD = the last one's release commit, tagged vV
        and pushed. Returns {branch: its release commit}."""
        self.start_and_land(v)
        got = {f"release-{v}": self.release(v)}
        self.push("HEAD", f"release-{v}")
        for k in range(2, 2 + cuts):
            b = f"release-{v}-r{k}"
            self.branch_from(b, self.main, f"r{k}")
            got[b] = self.release(v)
            self.push("HEAD", b)
        self.tag(self.head())
        return got

    def gate_pin_by_hand(self, v="1.0.0"):
        """The pin commit made by hand the way the tool makes it (release-gate pin, then the same subject)."""
        rc, out = self.gate("pin", "v" + v)
        self.assertEqual(rc, 0, out)
        git(self.repo, "commit", "-q", "-m", PIN_SUBJECT.format(v=v), "--", ".claude-plugin/marketplace.json")
        return self.head()

    # helpers: the result
    def assert_pinned_to(self, rc, out, branch, r, v="1.0.0"):
        """Success: HEAD is the one pin commit on R, the remote branch is at it, and the done line names branch."""
        self.assertEqual(rc, 0, out)
        p = self.head()
        self.assertEqual(self.head("HEAD^"), r, out)
        self.assertEqual(self.subject(), PIN_SUBJECT.format(v=v))
        self.assertEqual(self.remote_ref(f"refs/heads/{branch}"), p, out)
        done = [line for line in out.splitlines() if line.startswith("plugin-release: pin done")]
        self.assertEqual(len(done), 1, out)
        self.assertRegex(done[0], word(branch))
        return p

    def assert_refused(self, rc, out, before, *branches):
        """Refused by the tool before any push (not by git), naming each branch; no remote branch moved."""
        self.assertEqual(rc, 1, out)
        self.assertNotIn("rejected", out)
        self.assertNotIn("pin done", out)
        self.assertIn("plugin-release: stopped", out)
        for b in branches:
            self.assertRegex(out, word(b))
        self.assertEqual(self.heads(), before, out)

    # the plain branch and no branch: as today
    def test_plain_only_the_tag_on_release_v_pins_there(self):
        """w18's flow: the release commit R is pushed to release-1.0.0 before the tag; the pin goes there."""
        self.start_and_land("1.0.0")
        r = self.release("1.0.0")
        self.push("HEAD", "release-1.0.0")
        self.tag(r)
        rc, out = self.pr("pin", "1.0.0")
        self.assertNotRegex(out, word("release-1.0.0-r2"))
        p = self.assert_pinned_to(rc, out, "release-1.0.0", r)
        self.assertEqual(self.heads(), {"main": self.main, "release-1.0.0": p})

    def test_no_branch_of_the_version_pins_to_release_v(self):
        """w14's flow: no release-1.0.0* branch on the remote at pin time; the pin makes release-1.0.0."""
        self.start_and_land("1.0.0")
        r = self.release("1.0.0")
        self.tag(r)
        self.assertEqual(sorted(self.heads()), ["main"])
        rc, out = self.pr("pin", "1.0.0")
        p = self.assert_pinned_to(rc, out, "release-1.0.0", r)
        self.assertEqual(self.heads(), {"main": self.main, "release-1.0.0": p})

    # -rN: the branch that holds the tag
    def test_r2_the_1_0_137_shape_pins_to_r2(self):
        """release-1.0.0 holds a superseded R; release-1.0.0-r2 (cut from M) holds the tagged R2."""
        got = self.superseded(1)
        r2 = got["release-1.0.0-r2"]
        rc, out = self.pr("pin", "1.0.0")
        p = self.assert_pinned_to(rc, out, "release-1.0.0-r2", r2)
        self.assertEqual(self.remote_ref("refs/heads/release-1.0.0"), got["release-1.0.0"])
        self.assertEqual(self.heads(), {"main": self.main, "release-1.0.0": got["release-1.0.0"],
                                        "release-1.0.0-r2": p})

    def test_r2_cut_from_the_plain_branch_pins_to_r2_not_the_plain_one(self):
        """release-1.0.0 (R, pushed) is an ancestor of HEAD but does not hold the tag; release-1.0.0-r2 was cut from it
        and holds the tagged R2. A fast-forward alone does not pick the branch: the pin goes to -r2."""
        self.start_and_land("1.0.0")
        r = self.release("1.0.0")
        self.push("HEAD", "release-1.0.0")
        self.branch_from("release-1.0.0-r2", r, "r2")
        r2 = self.release("1.0.0")
        self.push("HEAD", "release-1.0.0-r2")
        self.tag(r2)
        rc, out = self.pr("pin", "1.0.0")
        p = self.assert_pinned_to(rc, out, "release-1.0.0-r2", r2)
        self.assertEqual(self.remote_ref("refs/heads/release-1.0.0"), r)
        self.assertEqual(self.heads(), {"main": self.main, "release-1.0.0": r, "release-1.0.0-r2": p})

    def test_r3_made_on_the_remote_only_pins_to_r3(self):
        """release-1.0.0 and -r2 hold superseded commits; -r3 exists only on the remote (no local tracking ref) and
        holds the tagged R3: the tool reads the remote, and -r2 is left alone."""
        self.start_and_land("1.0.0")
        r1 = self.release("1.0.0")
        self.push("HEAD", "release-1.0.0")
        self.branch_from("release-1.0.0-r2", self.main, "r2")
        r2 = self.release("1.0.0")
        self.push("HEAD", "release-1.0.0-r2")
        self.branch_from("release-1.0.0-r3", self.main, "r3")
        r3 = self.release("1.0.0")
        self.tag(r3)  # pushes v1.0.0, so R3's objects are on the remote
        self.remote_only_branch("release-1.0.0-r3", r3)
        rc, out = self.pr("pin", "1.0.0")
        p = self.assert_pinned_to(rc, out, "release-1.0.0-r3", r3)
        self.assertEqual(self.heads(), {"main": self.main, "release-1.0.0": r1, "release-1.0.0-r2": r2,
                                        "release-1.0.0-r3": p})

    def test_a_rerun_after_the_pin_was_pushed_by_hand_to_r2(self):
        """The pin commit P is already on release-1.0.0-r2 (pushed by hand); a re-run makes no second pin commit and
        leaves every branch where it is."""
        got = self.superseded(1)
        p = self.gate_pin_by_hand()
        self.push("HEAD", "release-1.0.0-r2")
        before = self.heads()
        rc, out = self.pr("pin", "1.0.0")
        self.assertEqual(self.assert_pinned_to(rc, out, "release-1.0.0-r2", got["release-1.0.0-r2"]), p)
        self.assertEqual(self.heads(), before)
        self.assertEqual(before["release-1.0.0"], got["release-1.0.0"])

    # nothing matches, or more than one: refused before any push
    def test_tag_on_none_of_the_version_s_branches_refuses(self):
        """release-1.0.0 on the remote holds another release line's commit; the tagged R2 (local release-1.0.0-r2)
        was never pushed to any release-1.0.0* branch."""
        self.c7 = self.card("XLI-7 B: the fix")
        git(self.repo, "checkout", "-q", "-b", "elsewhere", self.main)
        other = self.release("1.0.0")
        self.push("HEAD", "release-1.0.0")
        self.branch_from("release-1.0.0-r2", self.main, "r2")
        r2 = self.release("1.0.0")
        self.tag(r2)
        before = self.heads()
        rc, out = self.pr("pin", "1.0.0")
        self.assert_refused(rc, out, before, "release-1.0.0")
        self.assertEqual(self.remote_ref("refs/heads/release-1.0.0"), other)
        self.assertIsNone(self.remote_ref("refs/heads/release-1.0.0-r2"))

    def test_plain_branch_pushed_before_the_release_commit_refuses(self):
        """release-1.0.0 on the remote is the land merge (an ancestor of HEAD) but not the tagged R: a fast-forward
        that does not hold the tag is not a match, so the family exists with no match: refused."""
        self.start_and_land("1.0.0")
        merge = self.head()
        self.push("HEAD", "release-1.0.0")
        r = self.release("1.0.0")
        self.tag(r)
        before = self.heads()
        rc, out = self.pr("pin", "1.0.0")
        self.assert_refused(rc, out, before, "release-1.0.0")
        self.assertEqual(self.remote_ref("refs/heads/release-1.0.0"), merge)

    def test_branch_holds_the_tag_but_moved_past_head_refuses(self):
        """release-1.0.0 on the remote holds the tagged R and one more commit X that HEAD does not have: not a
        fast-forward, so no match: refused by the tool, not by git."""
        self.start_and_land("1.0.0")
        r = self.release("1.0.0")
        self.tag(r)
        git(self.repo, "checkout", "-q", "-b", "moved-on", r)
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "X: pushed after the tag")
        x = self.head()
        self.push("HEAD", "release-1.0.0")
        git(self.repo, "checkout", "-q", "release-1.0.0")
        before = self.heads()
        rc, out = self.pr("pin", "1.0.0")
        self.assert_refused(rc, out, before, "release-1.0.0")
        self.assertEqual(self.remote_ref("refs/heads/release-1.0.0"), x)

    def test_two_rn_branches_at_the_tag_refuse_naming_both(self):
        got = self.superseded(1)
        r2 = got["release-1.0.0-r2"]
        self.push("HEAD", "release-1.0.0-r3")
        before = self.heads()
        rc, out = self.pr("pin", "1.0.0")
        self.assert_refused(rc, out, before, "release-1.0.0-r2", "release-1.0.0-r3")
        self.assertEqual(self.remote_ref("refs/heads/release-1.0.0-r2"), r2)
        self.assertEqual(self.remote_ref("refs/heads/release-1.0.0-r3"), r2)
        self.assertEqual(self.remote_ref("refs/heads/release-1.0.0"), got["release-1.0.0"])

    def test_plain_and_r2_both_at_the_tag_refuse_naming_both(self):
        """Both fast-forward to HEAD and both hold the tag: two matches, refused (no pick of the highest)."""
        self.start_and_land("1.0.0")
        r = self.release("1.0.0")
        self.push("HEAD", "release-1.0.0")
        self.push("HEAD", "release-1.0.0-r2")
        self.tag(r)
        before = self.heads()
        rc, out = self.pr("pin", "1.0.0")
        self.assert_refused(rc, out, before, "release-1.0.0", "release-1.0.0-r2")
        self.assertEqual(self.remote_ref("refs/heads/release-1.0.0"), r)
        self.assertEqual(self.remote_ref("refs/heads/release-1.0.0-r2"), r)

    # other versions' branches and other names never count
    def test_a_later_version_s_branch_holding_the_tag_is_not_picked(self):
        """v1.0.1's commit sits on release-1.0.10 (an ancestor of HEAD) and no release-1.0.1* branch of 1.0.1's own
        exists: the pin makes release-1.0.1 and release-1.0.10 stays where it is."""
        self.start_and_land("1.0.1")
        r = self.release("1.0.1")
        self.push("HEAD", "release-1.0.10")
        self.tag(r)
        rc, out = self.pr("pin", "1.0.1")
        self.assertNotRegex(out, word("release-1.0.10"))
        p = self.assert_pinned_to(rc, out, "release-1.0.1", r, v="1.0.1")
        self.assertEqual(self.heads(), {"main": self.main, "release-1.0.1": p, "release-1.0.10": r})

    def test_other_versions_and_other_names_holding_the_tag_never_count(self):
        """release-1.0.1 holds the tag; so do release-1.0.2, release-1.0.10, release-1.0.1-r1, release-1.0.1-rc2 and
        release-1.0.1-old, none of them V's family (only release-V and release-V-rN, N >= 2): one match, pinned there."""
        self.start_and_land("1.0.1")
        r = self.release("1.0.1")
        others = ("release-1.0.2", "release-1.0.10", "release-1.0.1-r1", "release-1.0.1-rc2", "release-1.0.1-old")
        for b in ("release-1.0.1",) + others:
            self.push("HEAD", b)
        self.tag(r)
        rc, out = self.pr("pin", "1.0.1")
        p = self.assert_pinned_to(rc, out, "release-1.0.1", r, v="1.0.1")
        want = {"main": self.main, "release-1.0.1": p}
        want.update({b: r for b in others})
        self.assertEqual(self.heads(), want)


if __name__ == "__main__":
    unittest.main()
