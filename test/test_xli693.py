#!/usr/bin/env python3
"""Offline tests for XLI-693: when an e2e CLI session does not start, the run says why in one line and keeps the
evidence (start time, exit status, output tail) in the run dir; the check still fails (no retry, no longer wait).
A fake CLI (a shell script) in a throwaway folder, on a tmux server of its own (TMUX_TMPDIR in that folder).
Run: python3 -I test/test_xli693.py"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
WATCH = os.path.join(HERE, "e2e_start_watch.sh")
READY = "for shortcuts|shift\\+tab"


@unittest.skipUnless(shutil.which("tmux"), "tmux missing")
class StartWatch(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="x693-"))
        self.env = dict(os.environ, TMUX_TMPDIR=self.top)
        self.env.pop("TMUX", None)
        self.addCleanup(self._down)

    def _down(self):
        subprocess.run(["tmux", "kill-server"], env=self.env, capture_output=True, timeout=10)
        shutil.rmtree(self.top, ignore_errors=True)

    def fake_cli(self, body):
        p = os.path.join(self.top, "fake-claude")
        with open(p, "w") as f:
            f.write("#!/usr/bin/env bash\n" + body + "\n")
        os.chmod(p, 0o700)
        return p

    def run_start(self, cli, secs):
        rec = os.path.join(self.top, "start-4")
        script = (f'source "{WATCH}"; start_session t693-4 "{self.top}" "{rec}" "{cli}" || echo "tmux failed"; '
                  f'start_wait t693-4 "{rec}" {secs} "{READY}"; echo "rc=$?"')
        t0 = time.time()
        out = subprocess.run(["bash", "-c", script], env=self.env, capture_output=True, text=True, timeout=60).stdout
        return out, rec, time.time() - t0

    def test_cli_that_exits_at_once(self):
        out, rec, took = self.run_start(self.fake_cli('echo "fatal: could not start" >&2; exit 3'), 20)
        self.assertIn("CLI did not start: exit 3", out)
        self.assertIn("rc=1", out)
        self.assertIn("output | fatal: could not start", out)
        self.assertLess(took, 15, "a dead CLI is reported at once, not after the full wait")
        report = open(rec + ".report").read()
        self.assertTrue(report.startswith("CLI did not start: exit 3\n"))
        self.assertIn("fatal: could not start", report)
        self.assertRegex(open(rec + ".started").read(), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(open(rec + ".tmux").read().strip(), "0")
        self.assert_exit_record(rec, "3")

    def test_cli_alive_without_prompt(self):
        out, rec, took = self.run_start(self.fake_cli("echo starting; sleep 30"), 2)
        self.assertRegex(out, r"CLI alive, no prompt after 2s \(pid \d+\)")
        self.assertIn("rc=1", out)
        self.assertGreaterEqual(took, 1)  # whole-second clock
        self.assertIn("starting", open(rec + ".report").read())

    def test_ready_prompt(self):
        out, rec, _ = self.run_start(self.fake_cli('echo "? for shortcuts"; sleep 30'), 10)
        self.assertIn("rc=0", out)
        self.assertNotIn("CLI", out)
        self.assertFalse(os.path.exists(rec + ".report"))
        # once ready the session behaves as before: no dead pane kept after the CLI ends
        opt = subprocess.run(["tmux", "show-options", "-t", "t693-4", "remain-on-exit"], env=self.env,
                             capture_output=True, text=True, timeout=10).stdout
        self.assertIn("off", opt)

    def never_status_tmux(self):
        """XLI-748: a fake tmux first on PATH that never gives a status: #{pane_dead_status}, #{pane_dead_signal} and
        #{pane_dead_time} are blanked wherever they sit, in every argument of every tmux call (as when tmux never reaps
        the CLI). Everything else goes to the real tmux."""
        b = os.path.join(self.top, "bin")
        os.makedirs(b)
        with open(os.path.join(b, "tmux"), "w") as f:
            f.write(f"""#!/usr/bin/env bash
a=("$@")
for i in "${{!a[@]}}"; do
  for k in pane_dead_status pane_dead_signal pane_dead_time; do a[$i]="${{a[$i]//"#{{$k}}"/}}"; done
done
exec "{shutil.which('tmux')}" "${{a[@]}}"
""")
        os.chmod(os.path.join(b, "tmux"), 0o700)
        self.env["PATH"] = b + os.pathsep + self.env["PATH"]

    def assert_exit_record(self, rec, code):
        self.assertTrue(os.path.isfile(rec + ".exit"), "no exit record written by the started command")
        self.assertEqual(open(rec + ".exit").read().strip(), code)

    def test_exit_code_comes_from_the_cli_not_tmux(self):
        self.never_status_tmux()
        out, rec, took = self.run_start(self.fake_cli('echo "fatal: could not start" >&2; exit 3'), 20)
        self.assertIn("CLI did not start: exit 3\n", out)
        self.assertIn("rc=1", out)
        self.assertLess(took, 15)
        self.assertTrue(open(rec + ".report").read().startswith("CLI did not start: exit 3\n"))
        self.assert_exit_record(rec, "3")

    def test_no_exit_record_and_no_tmux_status_is_said(self):
        self.never_status_tmux()
        os.mkdir(os.path.join(self.top, "start-4.exit"))  # the record cannot be written
        out, rec, took = self.run_start(self.fake_cli("exit 3"), 20)
        self.assertIn("CLI did not start: exit unknown (no exit record, tmux gave no status)\n", out)
        self.assertIn("rc=1", out)
        self.assertLess(took, 15)

    def test_cli_killed_by_a_signal(self):
        self.never_status_tmux()
        out, rec, took = self.run_start(self.fake_cli("kill -TERM $$"), 20)
        self.assertIn("CLI did not start: killed by signal 15\n", out)
        self.assertIn("rc=1", out)


class Wiring(unittest.TestCase):
    def test_e2e_uninstall_start_uses_the_watch(self):
        src = open(os.path.join(HERE, "e2e-uninstall.sh")).read()
        body = re.search(r"\nstart\(\) \{.*?\n\}\n", src, re.S).group(0)
        self.assertIn("start_session ", body)
        self.assertIn("start_wait ", body)
        self.assertIn('fail "$id: session $N did not start"', body)  # the check still fails, same name
        self.assertNotIn("tmux new-session", body)
        self.assertIn('e2e_start_watch.sh"', src)

    def step_F(self, cli):
        """XLI-748: step F of e2e-uninstall.sh on stubs and a fake claude (no network, no account): its output."""
        src = open(os.path.join(HERE, "e2e-uninstall.sh")).read()
        body = re.search(r"\nstep_F\(\) \{.*?\n\}\n", src, re.S).group(0)
        top = tempfile.mkdtemp(prefix="x748-")
        self.addCleanup(shutil.rmtree, top, True)
        fake = os.path.join(top, "claude")
        with open(fake, "w") as f:
            f.write("#!/usr/bin/env bash\n" + cli + "\n")
        os.chmod(fake, 0o700)
        stubs = (f'set -uo pipefail; say() {{ echo "$*"; }}; pass() {{ say "PASS $*"; }}; fail() {{ say "FAIL $*"; }}; '
                 f'installed() {{ :; }}; start() {{ return 1; }}; hold_self_update() {{ :; }}; '
                 f'H_X="{top}/home"; TARGET_VERSION=9.9.9; TARGET_CATALOG="{top}/catalog"; FROM=local; ACCOUNT=e2e; '
                 f'CLAUDE_BIN="{fake}"; WORK="{top}"; FOLDER=f\n')
        return subprocess.run(["bash", "-c", stubs + body + "step_F; echo rc=$?"], capture_output=True, text=True,
                              timeout=60).stdout

    def test_step_F_says_why_the_install_failed(self):
        out = self.step_F('[[ "$2" == marketplace ]] && exit 0\n'
                          'echo "error: could not fetch the plugin source" >&2; exit 1')
        line = next((x for x in out.splitlines() if x.startswith("FAIL F:")), "")
        self.assertIn("exit 1", line, out)
        self.assertIn("could not fetch the plugin source", line, out)

    def test_step_F_says_why_the_marketplace_add_failed(self):
        out = self.step_F('[[ "$2" == marketplace ]] && { echo "marketplace add failed" >&2; exit 2; }\n'
                          'echo "error: could not fetch the plugin source" >&2; exit 1')
        lines = out.splitlines()
        why = [i for i, x in enumerate(lines) if "marketplace add failed" in x]
        self.assertTrue(why, "the marketplace add's reason is not said:\n" + out)
        self.assertIn("exit 2", lines[why[0]], out)
        self.assertTrue(any(x.startswith("FAIL F:") for x in lines[why[0]:]), out)


if __name__ == "__main__":
    unittest.main()
