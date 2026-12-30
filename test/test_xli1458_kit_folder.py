#!/usr/bin/env python3
"""Offline tests for XLI-1458 part P (plan ops/plans/XLI-1458-plan.md, section a and Tests 1-5; PM triage build notes 1-4):
`dds kit` puts each PT kit release in its own new folder and never touches an agent's live tools.
The part under test is plugins/datastash/scripts/parts/comp_kit.py (ds.cmd_kit) and the help in scripts/datastash.
  dds kit, ~/src/pt-kit-<sha8> absent   writes the release whole there (via its own .part folder, then one rename) and
                                        prints the folder and the next steps: copy KIT/pt-kit.conf, fill it in, then
                                        PT_KIT_CONF=... KIT/install --check, then install --conf; installed already:
                                        KIT/install --diff PT_BIN. The release "kit-1a2b3c4d" lands at ~/src/pt-kit-1a2b3c4d
                                        (no doubled "kit-").
  dds kit, that folder exists           "already at", nothing written, exit 0
  dds kit update                        "dds kit update is gone", exit 1, no GET; the help names no update
  PT_BIN / PT_KIT_CONF                  never read, never written; no .kit-installed.json anywhere
  bad sha256 or a release name "../x"   nothing written under ~/src, exit 1
  .part folders                         a run removes only its own; another run's leftover is never touched
Every value is made up. No network, no key: the server reply is a fixture through ds.http (as test_xli1430_kit.py).
Run: python3 -m pytest -q test/test_xli1458_kit_folder.py"""
import builtins
import hashlib
import io
import json
import os
import stat
import sys
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402  (a throwaway HOME, datastash folder and Claude Code folder; no network)
from test_status import Base, ds  # noqa: E402

KIT_PATH = "/api/v1/agent/kit"
REL, SHA8 = "kit-1a2b3c4d", "1a2b3c4d"
SEEN = ".kit-installed.json"
REAL_OPEN = builtins.open  # the tests' own reads go past the open spy


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def kit_file(path, content, mode="644"):
    return {"path": path, "mode": mode, "sha256": sha(content), "content": content}


FILES = [
    kit_file("install", '#!/usr/bin/env python3\nprint("install")\n', "755"),
    kit_file("INSTALL.md", "# Install the PT kit\n\n1. Run dds kit: that folder is KIT.\n"),
    kit_file("pt-kit.conf", "# REQUIRED: your agent name\nPT_AGENT=\n"),
    kit_file("lib/pt_kit_config.py", 'def get(name):\n    return ""\n'),
    kit_file("hooks/stop-check", "#!/bin/sh\necho ok\n", "750"),
]


def reply(release, files):
    return {"release": release, "files": [dict(f) for f in files], "removed": []}


def tree(root):
    """Every file under root: relative path -> (bytes, mode)."""
    out = {}
    for d, _dirs, names in os.walk(root):
        for n in names:
            p = os.path.join(d, n)
            with REAL_OPEN(p, "rb") as f:
                out[os.path.relpath(p, root)] = (f.read(), stat.S_IMODE(os.stat(p).st_mode))
    return out


class KitFolder(Base):
    def setUp(self):
        super().setUp()
        self.sent = []
        self.reply = reply(REL, FILES)

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
            self.sent.append((method, path, key, body))
            if path == KIT_PATH or path.startswith(KIT_PATH + "?"):
                return 200, "application/json", json.dumps(self.reply)
            return 200, "application/json", json.dumps({"ok": True})
        ds.http = fake_http
        self.home = os.path.realpath(os.path.expanduser("~"))
        self.src = os.path.join(self.home, "src")
        if os.path.lexists(self.src):  # a fresh ~/src per test: an earlier test's folder is moved aside, never deleted
            os.replace(self.src, os.path.join(harness.tmpdir(self, prefix="old-src-"), "src"))
        self.kit = os.path.join(self.src, "pt-kit-" + SHA8)
        # live tools and the person's own conf, both set in the environment and full of files
        self.live = harness.tmpdir(self, prefix="live-")
        self.pt_bin = os.path.join(self.live, "pt-kit")
        os.makedirs(os.path.join(self.pt_bin, "lib"))
        for rel, data, mode in (("install", b"#!/bin/sh\necho my live install\n", 0o755),
                                ("lib/pt_kit_config.py", b"# my live copy\n", 0o644),
                                (SEEN, json.dumps({"release": REL, "files": {}}).encode(), 0o600)):
            with open(os.path.join(self.pt_bin, rel), "wb") as f:
                f.write(data)
            os.chmod(os.path.join(self.pt_bin, rel), mode)
        self.conf = os.path.join(self.live, "pt-kit.conf")
        with open(self.conf, "wb") as f:
            f.write(b"PT_AGENT=Alpha\nPT_BIN=" + self.pt_bin.encode() + b"\n")
        self.live_before = tree(self.live)
        self.saved_env = {k: os.environ.get(k) for k in ("PT_BIN", "PT_KIT_CONF")}
        os.environ["PT_BIN"] = self.pt_bin
        os.environ["PT_KIT_CONF"] = self.conf
        self.addCleanup(self._env_back)
        # every file the command opens, to prove it never reads PT_BIN or PT_KIT_CONF
        self.opened = []
        real_open = builtins.open

        def spy_open(file, *a, **kw):
            if isinstance(file, (str, bytes, os.PathLike)):
                self.opened.append(os.path.realpath(os.fsdecode(file)))
            return real_open(file, *a, **kw)
        builtins.open = spy_open
        io.open = spy_open
        self.addCleanup(setattr, builtins, "open", real_open)
        self.addCleanup(setattr, io, "open", real_open)

    def _env_back(self):
        for k, v in self.saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def cmd(self):
        fn = getattr(ds, "cmd_kit", None)
        self.assertTrue(callable(fn), "ds.cmd_kit (parts/comp_kit.py) is not built")
        return fn

    def run_kit(self, args=()):
        fn = self.cmd()
        rc, out, err = self.run_cmd(fn, list(args))
        return rc, out + err

    def kit_calls(self):
        return [c for c in self.sent if c[1] == KIT_PATH or c[1].startswith(KIT_PATH + "?")]

    def assert_live_untouched(self):
        live = os.path.realpath(self.live)
        read = [p for p in self.opened if p == live or p.startswith(live + os.sep)]
        self.assertEqual(read, [], "dds kit never reads PT_BIN or PT_KIT_CONF")
        self.assertEqual(tree(self.live), self.live_before, "PT_BIN and PT_KIT_CONF are byte for byte unchanged")

    def src_entries(self):
        return sorted(os.listdir(self.src)) if os.path.isdir(self.src) else []

    def assert_no_seen_file(self):
        for root in (self.home, self.live):
            for d, _dirs, names in os.walk(root):
                self.assertNotIn(SEEN, [n for n in names if os.path.join(d, n) != os.path.join(self.pt_bin, SEEN)],
                                 f"no {SEEN} is written (found under {d})")


class FreshFolder(KitFolder):
    def test_dds_kit_writes_the_release_whole_into_a_new_src_folder_and_never_touches_pt_bin(self):
        rc, out = self.run_kit()
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.kit_calls()), 1, self.sent)
        self.assertEqual(self.kit_calls()[0][0], "GET")
        self.assertNotIn("have=", self.kit_calls()[0][1], "always the full release")
        self.assertTrue(os.path.isdir(self.kit), f"the release is at ~/src/pt-kit-{SHA8}: {self.src_entries()}")
        got = tree(self.kit)
        self.assertEqual(sorted(got), sorted(f["path"] for f in FILES), "the release whole, nothing else")
        for f in FILES:
            self.assertEqual(got[f["path"]][0], f["content"].encode("utf-8"), f["path"])
            self.assertEqual(oct(got[f["path"]][1])[2:], f["mode"], f["path"])
        self.assertEqual(self.src_entries(), ["pt-kit-" + SHA8], "only the new folder, no .part left over")
        self.assert_live_untouched()
        self.assertIn(REL, out)
        self.assertTrue(self.kit in out or "~/src/pt-kit-" + SHA8 in out, "the output names the new folder: " + out)

    def test_the_folder_has_no_doubled_kit_prefix(self):
        rc, out = self.run_kit()
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(os.path.join(self.src, "pt-kit-" + REL)), "no ~/src/pt-kit-kit-<sha8>")
        self.assertTrue(os.path.isdir(self.kit))

    def test_the_printed_next_steps_fill_in_the_conf_and_use_the_pt_kit_conf_prefix(self):
        rc, out = self.run_kit()
        self.assertEqual(rc, 0, out)
        self.assertIn("pt-kit.conf", out, "the new-agent line names the conf to copy")
        self.assertRegex(out, r"(?i)\bfill", "the new-agent line says to fill in the conf")
        self.assertRegex(out, r"PT_KIT_CONF=\S+\s+\S*install --check", "the --check runs with the PT_KIT_CONF= prefix")
        self.assertIn("install --conf", out)
        self.assertIn("install --diff", out, "the installed-agent line")
        self.assertIn("PT_BIN", out)
        self.assertRegex(out, r"(?i)not touched")

    def test_no_kit_installed_record_anywhere(self):
        rc, out = self.run_kit()
        self.assertEqual(rc, 0, out)
        self.assert_no_seen_file()
        self.assert_live_untouched()


class FolderExists(KitFolder):
    def test_an_existing_folder_is_never_written(self):
        os.makedirs(self.kit)
        mine = os.path.join(self.kit, "install")
        with open(mine, "wb") as f:
            f.write(b"# my edited copy\n")
        before = tree(self.kit)
        rc, out = self.run_kit()
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"(?i)already at")
        self.assertRegex(out, r"(?i)nothing written")
        self.assertEqual(tree(self.kit), before, "the existing folder is byte for byte unchanged")
        self.assertEqual(self.src_entries(), ["pt-kit-" + SHA8], "no .part folder left over")
        self.assert_live_untouched()


class UpdateGone(KitFolder):
    def test_update_is_gone_with_no_get(self):
        rc, out = self.run_kit(["update"])
        self.assertEqual(rc, 1, out)
        self.assertIn("dds kit update is gone", out)
        self.assertIn("install --diff", out)
        self.assertEqual(self.kit_calls(), [], "update makes no GET")
        self.assertEqual(self.src_entries(), [])
        self.assert_live_untouched()

    def test_the_usage_and_the_help_name_no_update(self):
        rc, out = self.run_kit(["--help"])
        self.assertEqual(rc, 0, out)
        self.assertNotIn("update", out)
        self.assertNotIn("update", getattr(ds, "KIT_USAGE", ""))
        lines = (ds.__doc__ or "").splitlines()
        at = [i for i, ln in enumerate(lines) if ln.startswith("  kit")]
        self.assertEqual(len(at), 1, "one kit entry in the help")
        entry = [lines[at[0]]]
        for ln in lines[at[0] + 1:]:
            if not ln.startswith(" " * 28):
                break
            entry.append(ln)
        self.assertNotIn("update", "\n".join(entry), entry)


class Refused(KitFolder):
    def test_a_bad_sha256_writes_nothing(self):
        bad = dict(FILES[1], content="# swapped on the way\n")
        self.reply = reply(REL, [FILES[0], bad] + FILES[2:])
        rc, out = self.run_kit()
        self.assertEqual(rc, 1, out)
        self.assertIn("INSTALL.md", out)
        self.assertRegex(out, r"(?i)sha256")
        self.assertEqual(self.src_entries(), [], "nothing under ~/src")
        self.assert_live_untouched()

    def test_a_release_name_that_is_a_path_writes_nothing(self):
        for name in ("../x", "kit-../../x", "a/b", ".hidden"):
            with self.subTest(release=name):
                self.sent.clear()
                self.reply = reply(name, FILES)
                rc, out = self.run_kit()
                self.assertEqual(rc, 1, out)
                self.assertEqual(self.src_entries(), [], "nothing under ~/src")
                self.assertFalse(os.path.exists(os.path.join(self.home, "x")), "nothing beside ~/src")
                self.assert_live_untouched()


class PartFolders(KitFolder):
    def test_a_leftover_part_folder_from_another_run_is_never_touched(self):
        other = os.path.join(self.src, f"pt-kit-{SHA8}.part-999999")
        os.makedirs(other)
        with open(os.path.join(other, "install"), "wb") as f:
            f.write(b"half written by a killed run\n")
        before = tree(other)
        rc, out = self.run_kit()
        self.assertEqual(rc, 0, out)
        self.assertEqual(tree(other), before)
        self.assertEqual(self.src_entries(), sorted(["pt-kit-" + SHA8, os.path.basename(other)]),
                         "only the new folder and the other run's leftover")
        self.assertEqual(sorted(tree(self.kit)), sorted(f["path"] for f in FILES))

    def test_the_loser_of_two_runs_removes_only_its_own_part_folder(self):
        other = os.path.join(self.src, f"pt-kit-{SHA8}.part-999999")
        os.makedirs(other)
        with open(os.path.join(other, "x"), "wb") as f:
            f.write(b"another run\n")
        real = {n: getattr(os, n) for n in ("rename", "replace")}
        kit = self.kit

        def racing(n):
            def move(src, dst, *a, **kw):
                if os.path.realpath(os.fsdecode(dst)) == os.path.realpath(kit) and not os.path.exists(kit):
                    os.makedirs(kit)  # the other run's rename got there first
                    with REAL_OPEN(os.path.join(kit, "theirs"), "wb") as f:
                        f.write(b"the winner's file\n")
                return real[n](src, dst, *a, **kw)
            return move
        for n in real:
            setattr(os, n, racing(n))
            self.addCleanup(setattr, os, n, real[n])
        rc, out = self.run_kit()
        for n in real:
            setattr(os, n, real[n])
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"(?i)already at")
        self.assertEqual(tree(kit), {"theirs": (b"the winner's file\n", tree(kit)["theirs"][1])},
                         "the winner's folder is untouched")
        self.assertEqual(self.src_entries(), sorted(["pt-kit-" + SHA8, os.path.basename(other)]),
                         "the loser removed its own .part folder and nothing else")
        self.assertEqual(sorted(tree(other)), ["x"])
        self.assert_live_untouched()


if __name__ == "__main__":
    unittest.main()


REAL_KIT_SRC = os.environ.get("PT_KIT_PICKUP") or "/home/xpm/src/bin-instruments/pt-kit"  # a local pickup of the kit; the real-kit test skips without it
STUB_INSTALL = '''#!/usr/bin/env python3
import os, sys
from pathlib import Path
KIT = Path(__file__).resolve().parent
if sys.argv[1:] == ["--check"]:
    print("install --check: KIT=%s, nothing written" % KIT)
    sys.exit(0)
sys.exit(2)
'''


def dir_files(src):
    out = []
    for d, dirs, names in os.walk(src):
        dirs[:] = sorted(x for x in dirs if x not in ("tests", "__pycache__"))
        for n in sorted(names):
            p = os.path.join(d, n)
            if os.path.islink(p):
                continue
            with REAL_OPEN(p, "r", encoding="utf-8") as f:
                try:
                    text = f.read()
                except UnicodeDecodeError:
                    continue
            mode = "755" if os.stat(p).st_mode & stat.S_IXUSR else "644"
            out.append(kit_file(os.path.relpath(p, src), text, mode))
    return out


class InstallProof(KitFolder):
    """XLI-1458 end to end: dds kit against a local pickup of kit-45db59ab, in a throwaway HOME. The kit lands in a
    fresh folder, its own install step runs from there and leaves a working kit, and PT_BIN is untouched."""

    def _run_install(self, kitdir, *args):
        import subprocess
        env = {"HOME": self.home, "PATH": os.environ["PATH"], "DATASTASH_CONFIG_DIR": os.path.join(self.home, ".config", "datastash"), "DATASTASH_NO_NETWORK": "1"}  # no PT_BIN, no PT_KIT_CONF
        return subprocess.run([os.path.join(kitdir, "install"), *args], cwd=self.home, env=env, text=True,
                              capture_output=True, timeout=120)

    def _land(self, files):
        self.reply = reply("kit-45db59ab", files)
        kit = os.path.join(self.src, "pt-kit-45db59ab")
        rc, out = self.run_kit()
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.isdir(kit), self.src_entries())
        self.assertEqual(self.src_entries(), ["pt-kit-45db59ab"])
        self.assertTrue(os.access(os.path.join(kit, "install"), os.X_OK), "install is executable")
        return kit, out

    def test_stub_kit_lands_installs_and_leaves_live_tools_alone(self):
        kit, out = self._land([kit_file("install", STUB_INSTALL, "755"), kit_file("pt-kit.conf", "PT_AGENT=\n")])
        r = self._run_install(kit, "--check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("KIT=" + kit, r.stdout, "install runs from the fresh folder and finds itself there")
        self.assert_live_untouched()
        self.assert_no_seen_file()

    def test_real_kit_pickup_lands_and_its_install_check_runs(self):
        if not os.path.isfile(os.path.join(REAL_KIT_SRC, "install")):
            self.skipTest("no local pt-kit pickup at " + REAL_KIT_SRC)
        files = dir_files(REAL_KIT_SRC)
        kit, out = self._land(files)
        got = tree(kit)
        for f in files:
            self.assertEqual(got[f["path"]][0], f["content"].encode("utf-8"), f["path"])
        r = self._run_install(kit, "--check")  # a fresh box: it names what is missing, writes nothing, never crashes
        text = r.stdout + r.stderr
        self.assertNotIn("Traceback", text)
        self.assertIn("install --check:", text)
        self.assertIn("nothing written", text)
        import subprocess
        c = subprocess.run([os.path.join(kit, "card-ref")], cwd=self.home, env={"HOME": self.home, "PATH": os.environ["PATH"], "DATASTASH_CONFIG_DIR": os.path.join(self.home, ".config", "datastash"), "DATASTASH_NO_NETWORK": "1"},
                           text=True, capture_output=True, timeout=60)
        self.assertIn("usage: card-ref", c.stdout + c.stderr, "a kit tool runs from the new folder")
        self.assertEqual(sorted(os.listdir(kit)).count("pt-kit.conf"), 1)
        self.assert_live_untouched()
