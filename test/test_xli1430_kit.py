#!/usr/bin/env python3
"""Offline tests for XLI-1430 part B (plan ops/plans/XLI-1430-plan-v2.md, section 3 B, section 5 test 16):
`dds kit` / `datastash kit`, the PT kit from the free dds service.
The part under test is plugins/datastash/scripts/parts/comp_kit.py (the build writes it):
  ds.KIT_PATH = "/api/v1/agent/kit"
  ds.cmd_kit([])          first install: GET KIT_PATH (no have), check every file's sha256, then write the kit to PT_BIN
  ds.cmd_kit(["update"])  GET KIT_PATH?have=<installed release>, check every sha256, write what changed
  "kit" in ds.command_table()
The server's reply (x-live src/agents/kit.ts, kit-pack's row format):
  {"release": "fleet-r1", "files": [{"path", "mode" (octal string), "sha256", "content" (UTF-8 text)}], "removed": [path]}
PT_BIN comes from the environment here. The plugin keeps the installed release's sha256s on this computer (as dpkg keeps
md5sums) so an update can tell a file the person changed: that file is kept byte for byte, the new copy is written beside
it as <file>.new, and the output names it (dpkg conffile rule). The person's own conf (PT_KIT_CONF, never in a release)
is never touched. A reply with any file whose sha256 does not match its content writes nothing and names the file.
Every value is made up. No network, no key: the server reply is a fixture through ds.http; under test/harness.py.
Run: python3 -m pytest -q test/test_xli1430_kit.py"""
import hashlib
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
R1, R2 = "fleet-r1", "fleet-r2"


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def kit_file(path, content, mode="644"):
    return {"path": path, "mode": mode, "sha256": sha(content), "content": content}


R1_FILES = [
    kit_file("capacity", '#!/usr/bin/env python3\nprint("capacity r1")\n', "755"),
    kit_file("INSTALL.md", "# Install the PT kit\n\n1. Put the kit at KIT.\n"),
    kit_file("pt-kit.conf", "# REQUIRED: your agent name\nPT_AGENT=\n"),
    kit_file("lib/pt_kit_config.py", 'def get(name):\n    return ""\n'),
]
# r2 since r1: capacity, INSTALL.md and the conf template changed, card-ready added
R2_DELTA = [
    kit_file("capacity", '#!/usr/bin/env python3\nprint("capacity r2")\n', "755"),
    kit_file("INSTALL.md", "# Install the PT kit\n\n1. Put the kit at KIT (r2).\n"),
    kit_file("pt-kit.conf", "# REQUIRED: your agent name\nPT_AGENT=\n# REQUIRED: your card prefix\nPT_CARD_PREFIX=\n"),
    kit_file("card-ready", "#!/bin/sh\necho ready\n", "755"),
]
R2_FULL = [R2_DELTA[0], R2_DELTA[1], R2_DELTA[2], R1_FILES[3], R2_DELTA[3]]


def reply(release, files, removed=()):
    return {"release": release, "files": [dict(f) for f in files], "removed": list(removed)}


class Kit(Base):
    def setUp(self):
        super().setUp()
        self.sent = []
        self.replies = {}  # have value ("" = none) -> reply

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
            self.sent.append((method, path, key, body))
            if path == KIT_PATH or path.startswith(KIT_PATH + "?"):
                q = dict(urllib.parse.parse_qsl(path.split("?", 1)[1])) if "?" in path else {}
                r = self.replies.get(q.get("have", ""), self.replies.get("*"))
                if r is None:
                    raise ds.ApiError(404, {"error": "not_found"})
                return 200, "application/json", json.dumps(r)
            return 200, "application/json", json.dumps({"ok": True})
        ds.http = fake_http
        self.pt_bin = os.path.join(harness.tmpdir(self, prefix="ptbin-"), "pt-kit")  # not made yet: install makes it
        self.user_conf = os.path.join(harness.FAKE_HOME, "pt-kit.conf")
        self.saved_env = {k: os.environ.get(k) for k in ("PT_BIN", "PT_KIT_CONF")}
        os.environ["PT_BIN"] = self.pt_bin
        os.environ["PT_KIT_CONF"] = self.user_conf
        self.addCleanup(self._env_back)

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

    def kit_calls(self):
        return [c for c in self.sent if c[1] == KIT_PATH or c[1].startswith(KIT_PATH + "?")]

    def have_of(self, path):
        return dict(urllib.parse.parse_qsl(path.split("?", 1)[1])).get("have", "") if "?" in path else ""

    def read(self, rel):
        with open(os.path.join(self.pt_bin, rel), "rb") as f:
            return f.read()

    def written(self):
        out = []
        for d, _dirs, names in os.walk(self.pt_bin):
            out += [os.path.relpath(os.path.join(d, n), self.pt_bin) for n in names]
        return sorted(out)

    def install_r1(self):
        self.replies[""] = reply(R1, R1_FILES)
        rc, out, err = self.run_cmd(self.cmd(), [])
        self.assertEqual(rc, 0, out + err)
        return out

    def assert_files(self, files):
        for f in files:
            self.assertEqual(self.read(f["path"]), f["content"].encode("utf-8"), f["path"])
            self.assertEqual(oct(stat.S_IMODE(os.stat(os.path.join(self.pt_bin, f["path"])).st_mode))[2:], f["mode"],
                             f["path"])


class Command(Kit):
    def test_kit_is_a_command(self):
        self.cmd()
        self.assertIn("kit", ds.command_table())
        self.assertEqual(getattr(ds, "KIT_PATH", None), KIT_PATH)


class FirstInstall(Kit):
    def test_dds_kit_fetches_once_checks_sha256_and_writes_every_file_with_its_mode(self):
        out = self.install_r1()
        calls = self.kit_calls()
        self.assertEqual(len(calls), 1, self.sent)
        self.assertEqual(calls[0][0], "GET")
        self.assertEqual(self.have_of(calls[0][1]), "", "a first install asks for the full set")
        self.assertIsNone(calls[0][3], "the kit call sends nothing from this computer")
        self.assert_files(R1_FILES)
        self.assertEqual([p for p in self.written() if not p.startswith(".")],
                         sorted(f["path"] for f in R1_FILES))
        self.assertIn(R1, out)

    def test_a_file_whose_sha256_does_not_match_writes_nothing_and_is_named(self):
        bad = dict(R1_FILES[0], content='#!/usr/bin/env python3\nprint("changed on the way")\n')
        self.replies[""] = reply(R1, [R1_FILES[1], bad, R1_FILES[2], R1_FILES[3]])
        rc, out, err = self.run_cmd(self.cmd(), [])
        self.assertNotEqual(rc, 0, out + err)
        self.assertIn("capacity", out + err)
        self.assertRegex(out + err, r"(?i)sha256")
        self.assertEqual(self.written(), [], "nothing is written when any file fails its check")

    def test_no_kit_yet_writes_nothing(self):
        self.cmd()
        self.replies[""] = {"release": None, "files": [], "removed": [], "message": "no kit yet"}
        rc, out, err = self.run_cmd(self.cmd(), [])
        self.assertIn("no kit yet", out + err)
        self.assertEqual(self.written(), [])


class Update(Kit):
    USER_CONF = b"# my own conf\nPT_AGENT=Alpha\nPT_BIN=/somewhere/mine\n\xe2\x9c\x93 kept as typed, no newline at end"

    def test_update_keeps_the_conf_byte_for_byte_and_a_changed_kit_file_as_new_named(self):
        self.install_r1()
        with open(self.user_conf, "wb") as f:
            f.write(self.USER_CONF)
        mine = b'#!/usr/bin/env python3\nprint("capacity r1, my local fix")\n'
        with open(os.path.join(self.pt_bin, "capacity"), "wb") as f:
            f.write(mine)
        conf_template_mine = b"# REQUIRED: your agent name\nPT_AGENT=Alpha\n"
        with open(os.path.join(self.pt_bin, "pt-kit.conf"), "wb") as f:
            f.write(conf_template_mine)
        self.sent.clear()
        self.replies[R1] = reply(R2, R2_DELTA)
        rc, out, err = self.run_cmd(self.cmd(), ["update"])
        self.assertEqual(rc, 0, out + err)
        calls = self.kit_calls()
        self.assertEqual(len(calls), 1, self.sent)
        self.assertEqual(calls[0][0], "GET")
        self.assertEqual(self.have_of(calls[0][1]), R1, "update asks with the release it has")
        # the person's own conf: never touched
        with open(self.user_conf, "rb") as f:
            self.assertEqual(f.read(), self.USER_CONF)
        # files the person changed: kept byte for byte, the new copy beside as .new, each named
        self.assertEqual(self.read("capacity"), mine)
        self.assertEqual(self.read("capacity.new"), R2_DELTA[0]["content"].encode())
        self.assertEqual(self.read("pt-kit.conf"), conf_template_mine)
        self.assertEqual(self.read("pt-kit.conf.new"), R2_DELTA[2]["content"].encode())
        self.assertIn("capacity", out)
        self.assertIn("pt-kit.conf", out)
        self.assertIn(".new", out)
        # files the person did not change: the new release in place; added files written; the rest as installed
        self.assert_files([R2_DELTA[1], R2_DELTA[3], R1_FILES[3]])
        self.assertNotIn("INSTALL.md.new", self.written())
        self.assertIn(R2, out)

    def test_after_an_update_the_next_update_asks_with_the_new_release(self):
        self.install_r1()
        self.replies[R1] = reply(R2, R2_DELTA)
        rc, out, err = self.run_cmd(self.cmd(), ["update"])
        self.assertEqual(rc, 0, out + err)
        self.assert_files(R2_FULL)
        self.sent.clear()
        self.replies[R2] = reply(R2, [])
        rc, out, err = self.run_cmd(self.cmd(), ["update"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual([self.have_of(c[1]) for c in self.kit_calls()], [R2])
        self.assert_files(R2_FULL)
        self.assertFalse([p for p in self.written() if p.endswith(".new")], self.written())

    def test_a_bad_sha256_in_an_update_changes_nothing(self):
        self.install_r1()
        before = {p: self.read(p) for p in self.written()}
        bad = dict(R2_DELTA[1], content="# Install the PT kit\n\nswapped on the way\n")
        self.replies[R1] = reply(R2, [R2_DELTA[0], bad, R2_DELTA[3]])
        rc, out, err = self.run_cmd(self.cmd(), ["update"])
        self.assertNotEqual(rc, 0, out + err)
        self.assertIn("INSTALL.md", out + err)
        self.assertRegex(out + err, r"(?i)sha256")
        self.assertEqual({p: self.read(p) for p in self.written()}, before)


if __name__ == "__main__":
    unittest.main()
