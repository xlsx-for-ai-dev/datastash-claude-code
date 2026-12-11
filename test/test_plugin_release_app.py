#!/usr/bin/env python3
"""XLI-898: `plugin-release app V` makes the Gemini app day in one command, from the PUBLISHED vV tag.
In order, and a refusal at any point does nothing (rc 1, "plugin-release: stopped", apps and the releases untouched):
- T = vV^{commit} (the tag's commit, never main's tip, never the pin commit); T must be an ancestor of deploy/main and,
  when deploy has an apps branch, apps must be an ancestor of T; no apps branch yet is refused (first creation needs
  XPM's OK); a missing vV tag and an existing release vV are refused;
- datastash-gemini.zip is `git archive T` of exactly: gemini-extension.json, hooks/hooks.json,
  plugins/datastash/gemini/GEMINI.md, plugins/datastash/scripts/ (whole), plugins/datastash/.claude-plugin/plugin.json;
- `gh release create vV <that one zip> --verify-tag --latest` (published, one asset; never a draft, never --clobber);
- then apps is pushed to T as a plain fast-forward (a failed create leaves apps where it was);
- one record line: "apps: <old sha> -> <T> (vV), zip sha256 <h>, <date>Z".
Every case runs the real tools/plugin-release in a throwaway repo whose remote "deploy" is a throwaway bare repo, with a
FAKE gh first on PATH that records its argv (and copies the asset). The real gh is never called.
Run: python3 -I test/test_plugin_release_app.py"""
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(os.path.dirname(HERE), "tools", "plugin-release")
V = "1.0.0"
LIST = ["gemini-extension.json", "hooks/hooks.json", "plugins/datastash/gemini/GEMINI.md",
        "plugins/datastash/scripts/datastash", "plugins/datastash/scripts/parts/MANIFEST",
        "plugins/datastash/scripts/parts/comp_a.py", "plugins/datastash/.claude-plugin/plugin.json"]
OTHER = ["README.md", "plugins/datastash/commands/dds.md", "tools/other", ".claude-plugin/marketplace.json",
         "plugins/datastash/hooks/hooks.json"]
FAKE_GH = """#!/usr/bin/env python3
import json, os, shutil, sys
d = os.environ["FAKE_GH_DIR"]
with open(os.path.join(d, "calls.jsonl"), "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1:3] == ["release", "view"]:
    if os.path.exists(os.path.join(d, "exists")):
        print("found")
        sys.exit(0)
    print("release not found", file=sys.stderr)
    sys.exit(1)
if sys.argv[1:3] == ["release", "create"]:
    import subprocess
    r = subprocess.run(["git", "-C", os.environ["FAKE_GH_BARE"], "rev-parse", "-q", "--verify", "refs/heads/apps"],
                       capture_output=True, text=True)
    with open(os.path.join(d, "apps_at_create"), "w") as f:
        f.write(r.stdout.strip())
    if os.environ.get("FAKE_GH_CREATE_RC"):
        print("fake gh: create failed", file=sys.stderr)
        sys.exit(int(os.environ["FAKE_GH_CREATE_RC"]))
    for a in sys.argv[4:]:
        if a.endswith(".zip") and os.path.isfile(a):
            shutil.copy(a, os.path.join(d, "asset.zip"))
    sys.exit(0)
print("fake gh: unexpected call", file=sys.stderr)
sys.exit(9)
"""


def git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.invalid", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {r.stderr}")
    return r.stdout.strip()


class AppDay(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xli898-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, self.bare = os.path.join(self.tmp, "repo"), os.path.join(self.tmp, "deploy.git")
        self.ghdir, self.bin = os.path.join(self.tmp, "ghrec"), os.path.join(self.tmp, "bin")
        for d in (self.repo, self.ghdir, self.bin):
            os.makedirs(d)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.bare], check=True)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "remote", "add", "deploy", self.bare)
        with open(os.path.join(self.bin, "gh"), "w") as f:
            f.write(FAKE_GH)
        os.chmod(os.path.join(self.bin, "gh"), 0o755)
        self.c1 = self.commit("first", "one")

    # throwaway history
    def commit(self, msg, body, files=LIST + OTHER):
        for p in files:
            fp = os.path.join(self.repo, p)
            os.makedirs(os.path.dirname(fp), exist_ok=True)
            with open(fp, "w") as f:
                f.write(f"{p}\n{body}\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", msg)
        return git(self.repo, "rev-parse", "HEAD")

    def publish(self, apps=None, tag=True):
        """main (and the tag vV at T = c1) on the bare remote, apps at the given commit."""
        git(self.repo, "push", "-q", "deploy", "main")
        if tag:
            git(self.repo, "tag", f"v{V}", self.c1)
            git(self.repo, "push", "-q", "deploy", f"v{V}")
        if apps:
            git(self.repo, "push", "-q", "deploy", f"{apps}:refs/heads/apps")

    def ahead(self):
        """main moves on after the tag (the pin commit): T is no longer main's tip."""
        return self.commit("Pin the marketplace to v" + V, "pin", [".claude-plugin/marketplace.json"])

    # the tool, with the fake gh first on PATH
    def app(self, v=V, **extra):
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], FAKE_GH_DIR=self.ghdir,
                   FAKE_GH_BARE=self.bare, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null", **extra)
        r = subprocess.run([sys.executable, "-I", TOOL, "app", v], cwd=self.repo, capture_output=True, text=True,
                           env=env)
        return r.returncode, r.stdout + r.stderr

    def apps_ref(self):
        r = subprocess.run(["git", "-C", self.bare, "rev-parse", "-q", "--verify", "refs/heads/apps"],
                           capture_output=True, text=True)
        return r.stdout.strip() or None

    def calls(self):
        p = os.path.join(self.ghdir, "calls.jsonl")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return [json.loads(line) for line in f if line.strip()]

    def creates(self):
        return [c for c in self.calls() if c[:2] == ["release", "create"]]

    def refused(self, rc, out, apps_before):
        self.assertEqual(rc, 1, out)
        self.assertIn("plugin-release: stopped", out)
        self.assertNotIn("app done", out)
        self.assertEqual(self.apps_ref(), apps_before, out)
        self.assertEqual(self.creates(), [], out)

    # the subcommand exists
    def test_app_is_a_subcommand_with_one_argument(self):
        with open(TOOL) as f:
            src = f.read()
        self.assertRegex(src, r'"app":\s*1\b')
        self.assertIn("plugin-release app V", src)

    # the happy path
    def test_apps_already_at_the_tag_commit_still_publishes_the_release(self):
        self.publish(apps=self.c1)
        self.ahead()
        git(self.repo, "push", "-q", "deploy", "main")
        rc, out = self.app()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.apps_ref(), self.c1, out)
        self.assertEqual([c[:2] for c in self.calls()], [["release", "view"], ["release", "create"]], out)

    def test_apps_moves_forward_to_the_tag_commit_not_main_tip(self):
        old = self.c1
        self.c1 = self.commit("second", "two")  # the tagged release commit T
        self.publish(apps=old)  # apps at the older commit; the tag is at T
        tip = self.ahead()
        git(self.repo, "push", "-q", "deploy", "main")
        rc, out = self.app()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.apps_ref(), self.c1, out)
        self.assertNotEqual(self.apps_ref(), tip)
        r = subprocess.run(["git", "-C", self.bare, "merge-base", "--is-ancestor", old, self.apps_ref()])
        self.assertEqual(r.returncode, 0)
        line = [x for x in out.splitlines() if x.startswith("apps: ")]
        self.assertEqual(len(line), 1, out)
        m = re.fullmatch(rf"apps: {old} -> {self.c1} \(v{V}\), zip sha256 ([0-9a-f]{{64}}), "
                         r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d)?Z", line[0])
        self.assertIsNotNone(m, out)
        with open(os.path.join(self.ghdir, "asset.zip"), "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), m[1])

    def test_zip_members_are_exactly_the_list_with_committed_bytes(self):
        self.publish(apps=self.c1)
        self.ahead()
        git(self.repo, "push", "-q", "deploy", "main")
        rc, out = self.app()
        self.assertEqual(rc, 0, out)
        with open(os.path.join(self.ghdir, "asset.zip"), "rb") as f:
            z = zipfile.ZipFile(io.BytesIO(f.read()))
        names = sorted(n for n in z.namelist() if not n.endswith("/"))
        self.assertEqual(names, sorted(LIST))
        for n in names:
            want = subprocess.run(["git", "-C", self.repo, "show", f"v{V}:{n}"], capture_output=True).stdout
            self.assertEqual(z.read(n), want, n)

    def test_gh_release_create_argv(self):
        self.publish(apps=self.c1)
        rc, out = self.app()
        self.assertEqual(rc, 0, out)
        (argv,) = self.creates()
        self.assertEqual(argv[2], f"v{V}")
        self.assertEqual(os.path.basename(argv[3]), "datastash-gemini.zip")
        self.assertIn("--verify-tag", argv)
        self.assertIn("--latest", argv)
        for bad in ("-d", "--draft", "--clobber", "--prerelease", "-p", "--latest=false"):
            self.assertNotIn(bad, argv)
        self.assertEqual([a for a in argv[3:] if a.endswith((".zip", ".gz", ".tar"))], [argv[3]], "exactly one asset")

    def test_every_gh_call_names_the_repo(self):
        self.publish(apps=self.c1)
        rc, out = self.app()
        self.assertEqual(rc, 0, out)
        calls = self.calls()
        self.assertEqual(len(calls), 2, calls)
        for argv in calls:
            i = argv.index("--repo") if "--repo" in argv else -1
            self.assertTrue(i >= 0 and argv[i + 1:i + 2] == ["xlsx-for-ai-dev/datastash-claude-code"], argv)

    # refusals: nothing done
    def test_refuses_when_the_tag_commit_is_not_on_main(self):
        git(self.repo, "checkout", "-q", "-b", "side")
        older = self.commit("side older", "side1")
        self.c1 = self.commit("side only", "side")  # T, off main
        git(self.repo, "checkout", "-q", "main")
        self.publish(apps=None)
        git(self.repo, "push", "-q", "deploy", "side")
        git(self.repo, "push", "-q", "deploy", f"{older}:refs/heads/apps")  # apps BEHIND T (an ancestor), T off main
        before = self.apps_ref()
        self.assertNotEqual(before, self.c1)
        rc, out = self.app()
        self.refused(rc, out, before)

    def test_refuses_when_apps_would_move_backwards(self):
        newer = self.commit("second", "two")
        self.publish(apps=newer)  # tag vV at c1, apps already at the newer main commit
        rc, out = self.app()
        self.refused(rc, out, newer)

    def test_refuses_when_apps_has_diverged(self):
        git(self.repo, "checkout", "-q", "-b", "other")
        other = self.commit("other", "other")
        git(self.repo, "checkout", "-q", "main")
        self.commit("second", "two")
        self.publish(apps=other)
        rc, out = self.app()
        self.refused(rc, out, other)

    def test_refuses_when_there_is_no_apps_branch(self):
        self.publish(apps=None)
        rc, out = self.app()
        self.refused(rc, out, None)
        self.assertRegex(out, r"apps")

    def test_refuses_when_the_release_already_exists(self):
        old = self.c1
        self.c1 = self.commit("second", "two")  # the tagged release commit T
        self.publish(apps=old)  # apps BEHIND T: only the release check stops the move
        self.ahead()
        git(self.repo, "push", "-q", "deploy", "main")
        open(os.path.join(self.ghdir, "exists"), "w").close()
        rc, out = self.app()
        self.refused(rc, out, old)
        self.assertNotEqual(self.apps_ref(), self.c1, out)
        self.assertEqual([c[:2] for c in self.calls()], [["release", "view"]], out)

    def test_refuses_when_the_tag_is_missing(self):
        self.publish(apps=self.c1, tag=False)
        rc, out = self.app()
        self.refused(rc, out, self.c1)

    # XLI-911: the release is published first; apps moves only after the create succeeded
    def behind_t(self):
        """apps one commit behind T; main moved on after the tag. Returns (old apps, T)."""
        old = self.c1
        self.c1 = self.commit("second", "two")
        self.publish(apps=old)
        self.ahead()
        git(self.repo, "push", "-q", "deploy", "main")
        return old, self.c1

    def test_a_failed_release_create_leaves_apps_where_it_was(self):
        old, _ = self.behind_t()
        rc, out = self.app(FAKE_GH_CREATE_RC="1")
        self.assertEqual(rc, 1, out)
        self.assertIn("plugin-release: stopped", out)
        self.assertNotIn("app done", out)
        self.assertEqual(self.apps_ref(), old, out)
        self.assertEqual(len(self.creates()), 1, out)

    def test_apps_is_still_the_old_sha_when_the_release_is_created(self):
        old, t = self.behind_t()
        rc, out = self.app()
        self.assertEqual(rc, 0, out)
        with open(os.path.join(self.ghdir, "apps_at_create")) as f:
            self.assertEqual(f.read(), old)
        self.assertEqual(self.apps_ref(), t, out)

    def test_a_failed_apps_push_after_a_good_create_names_the_hand_push(self):
        old, t = self.behind_t()
        hook = os.path.join(self.bare, "hooks", "pre-receive")
        with open(hook, "w") as f:
            f.write("#!/bin/sh\nwhile read o n ref; do [ \"$ref\" = refs/heads/apps ] && exit 1; done\nexit 0\n")
        os.chmod(hook, 0o755)
        rc, out = self.app()
        self.assertEqual(rc, 1, out)
        self.assertEqual(len(self.creates()), 1, out)
        self.assertIn("apps was NOT moved", out)
        self.assertIn(f"{t}:refs/heads/apps", out)
        self.assertNotIn("app done", out)
        self.assertEqual(self.apps_ref(), old, out)


if __name__ == "__main__":
    unittest.main()
