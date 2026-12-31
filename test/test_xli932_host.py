#!/usr/bin/env python3
"""Offline tests for XLI-932h (the file map's hook-path host): a hook only records and kicks; one detached worker, rate-limited
and non-blocking, does all the cache work under a per-cache lock and a hard time budget. Nothing is printed or sent by a hook.
The interface these tests pin (plan v3 D6, section 8 (h) T1-T7, errata E1-E4):
- ds.filemap_kick(units): units = unit names ("r-"/"p-" + 20 hex). A unit is due when STATE/filemap-due-<U> is missing or its
  mtime is over 60 s old. None due -> nothing. Else every due stamp is touched and ONE ds.spawn_detached([sys.executable,
  realpath(script), "filemap-work", *due], cwd=STATE) is made; it returns at once (no cache read, lock, network or wait).
- ds.filemap_note(inp) (comp_a_25) calls ds.filemap_kick(the units it appended journal lines to) once, after its appends,
  on PostToolUse only (PreToolUse and Agent/Task never kick). Called with a list (or any iterable) of unit names.
- The worker is the command "filemap-work U..." in ds.command_table() and ds.HOOK_COMMANDS. Per unit in turn: the journal's
  first line -> _fm_root -> repo id (STATE/filemap-roots.json memo, else _fp_repo) -> the repo cache path (private unit: the
  private slug cache path of b2); takes flock LOCK_EX|LOCK_NB on "<cache path>.lock" (held: skip, stats "busy" +1, journal
  kept); filemap_fold(U, cache); filemap_prune(cache) when the cache's pruned_at is over 24 h old; releases. Exit 0. Each stage
  is its own try/except Exception (stats failed[stage] +1) and the worker goes on. Stdout and stderr are empty.
- Budget: FILEMAP_BUDGET_S = 30, env DATASTASH_FILEMAP_BUDGET_S (read when the worker starts; a module constant of the same
  name is also patched here, so either way of reading it is honoured): a daemon timer counts "killed" +1 and calls os._exit(124).
- ds._filemap_stat(name, stage=None) (comp_a_26): bumps a counter in STATE/filemap-stats.json {"spawned", "busy", "killed",
  "failed": {stage: n}, "hook_fail"} with write_private; it never raises and prints nothing. cmd_agent_tool's recorder
  try/except (Exception, SystemExit) calls ds._filemap_stat("hook_fail").
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli932_host.py"""
import fcntl
import hashlib
import io
import json
import os
import signal
import subprocess
import sys
import time
import traceback
import unittest
import warnings
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
import test_xli932_fold as F  # noqa: E402  (its FoldBase, helpers; module-qualified so none of its tests run here)
from test_status import ds  # noqa: E402

BIN = os.path.realpath(os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash"))
README = os.path.join(HERE, "..", "README.md")
NEW_NAMES = ("filemap_kick", "_filemap_stat")
DAY = 86400
unit_repo, unit_plain, repo_cache, private_cache = F.unit_repo, F.unit_plain, F.repo_cache, F.private_cache
write, load, count = F.write, F.load, F.count


def stats():
    try:
        with open(os.path.join(ds.STATE, "filemap-stats.json")) as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    return d if isinstance(d, dict) else {}


def stat(name, stage=None):
    d = stats()
    if stage is not None:
        return (d.get("failed") or {}).get(stage, 0)
    return d.get(name, 0)


class HostBase(F.FoldBase):
    def setUp(self):
        for name in NEW_NAMES:  # red at base by assertion, never by AttributeError (first, so no state is set up to leak)
            self.assertTrue(callable(getattr(ds, name, None)), f"the plugin has no {name} yet")
        self.assertIn("filemap-work", ds.command_table(), "the worker command is not in command_table")
        self.assertIn("filemap-work", ds.HOOK_COMMANDS, "the worker command is not in HOOK_COMMANDS")
        super().setUp()
        self.spawns = []  # (argv, cwd) of every ds.spawn_detached made

        def record_spawn(argv, cwd, env=None):
            self.spawns.append((list(argv), cwd))
        ds.spawn_detached = record_spawn  # Base.tearDown puts the real one back
        self.root = self.repo("proj", "acme/proj")
        self.app = self.mk(self.root, "src/app.py")
        self.unit = unit_repo(self.root)
        self.cache = repo_cache("acme/proj")
        self.child_n = 0

    # --- the hook side ---
    def inp(self, tool, event="PostToolUse", sid="sess1", cwd=None, **tool_input):
        d = {"session_id": sid, "hook_event_name": event, "tool_name": tool, "tool_input": tool_input,
             "cwd": cwd or self.root}
        if event.startswith("PostToolUse"):
            d["tool_response"] = {"output": "ok"}
        return d

    def run_hook(self, inp):
        ds.hook_input = lambda: inp
        return self.run_cmd(ds.cmd_agent_tool, [])

    def stamp(self, unit=None):
        return os.path.join(ds.STATE, "filemap-due-" + (unit or self.unit))

    def age_stamp(self, unit=None, seconds=61):
        t = time.time() - seconds
        os.utime(self.stamp(unit), (t, t))

    def kick(self, *units):
        out, err = io.StringIO(), io.StringIO()
        with warnings.catch_warnings():
            # the real spawn_detached drops its Popen while the child runs: a ResourceWarning, not a print
            warnings.simplefilter("ignore", ResourceWarning)
            with redirect_stdout(out), redirect_stderr(err):
                ds.filemap_kick(list(units))
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""), "the kick printed something")

    # --- the worker side ---
    def memo(self, **roots):
        """Plant STATE/filemap-roots.json so no worker needs git (a fresh {root: [repo id, now]})."""
        ds.write_private(os.path.join(ds.STATE, "filemap-roots.json"),
                         json.dumps({r: [rid, time.time()] for r, rid in roots.items()}))

    def plant_cache(self, cache, rid, root, paths, pruned_at=None):
        now = time.time()
        d = {"v": 1, "repo": rid, "roots": {root: now}, "paths": paths, "synced_at": None, "pruned_at": pruned_at,
             "last_fold": None, "send_as": None}
        ds.write_private(cache, json.dumps(d))

    def journal_path(self, unit=None):
        return os.path.join(ds.STATE, f"filemap-journal-{unit or self.unit}.jsonl")

    def journal_bytes(self, unit=None):
        with open(self.journal_path(unit), "rb") as f:
            return f.read()

    def work(self, *units, timeout=5, **env):
        """The worker as the hook's own detached process runs it: a subprocess of the script."""
        e = dict(os.environ)
        e.update(env)
        try:
            return subprocess.run([sys.executable, BIN, "filemap-work", *units], env=e, cwd=ds.STATE, timeout=timeout,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        except subprocess.TimeoutExpired:
            self.fail(f"filemap-work did not finish in {timeout} s")

    def fork_run(self, fn, timeout):
        """fn() in a forked child with stdout/stderr to a file; the child is killed past `timeout`. Returns (exit code or
        None when killed, seconds, output). Nothing is left running."""
        self.child_n += 1
        outp = os.path.join(self.world, f"child-{self.child_n}.out")
        pid = os.fork()
        if pid == 0:
            code = 97
            try:
                fd = os.open(outp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                os.dup2(fd, 1)
                os.dup2(fd, 2)
                sys.stdout, sys.stderr = open(1, "w", closefd=False), open(2, "w", closefd=False)
                rc = fn()
                sys.stdout.flush()
                sys.stderr.flush()
                code = rc if isinstance(rc, int) else 0
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 0
            except BaseException:  # noqa: BLE001
                traceback.print_exc()
                sys.stderr.flush()
                code = 98
            finally:
                os._exit(code)
        t0, code = time.time(), None
        while True:
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                code = os.WEXITSTATUS(status) if os.WIFEXITED(status) else None
                break
            if time.time() - t0 > timeout:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
                break
            time.sleep(0.02)
        try:
            with open(outp, errors="replace") as f:
                text = f.read()
        except OSError:
            text = ""
        return code, time.time() - t0, text

    def worker_fn(self, *units):
        return lambda: ds.command_table()["filemap-work"](list(units))

    def held_lock(self, cache):
        fd = os.open(cache + ".lock", os.O_WRONLY | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd

    def assert_lock_free(self, cache):
        fd = os.open(cache + ".lock", os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                self.fail("the repo lock is still held")
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


class Kick(HostBase):
    """T1, T6 and the shape of the one spawn."""

    def test_t1_a_due_kick_returns_while_the_spawned_worker_still_runs(self):
        marker = os.path.join(self.world, "worker-marker")
        real = self.saved["spawn_detached"]
        seen = []

        def fake_worker(argv, cwd, env=None):  # the real detached spawn of a worker that sleeps 3 s, then writes a marker
            seen.append((list(argv), cwd))
            real([sys.executable, "-c", "import sys, time; time.sleep(3); open(sys.argv[1], 'w').write('done')", marker], cwd)
        ds.spawn_detached = fake_worker
        t0 = time.perf_counter()
        self.kick(self.unit)
        took = time.perf_counter() - t0
        self.assertEqual(len(seen), 1, "a due unit must spawn the worker (detached) once")
        self.assertLess(took, 0.2, f"the kick took {took:.3f} s: it waited for the worker")
        self.assertFalse(os.path.exists(marker), "the worker had already finished: it ran inline")
        for _ in range(100):  # leave nothing running: wait for the fake worker
            if os.path.exists(marker):
                break
            time.sleep(0.1)
        self.assertTrue(os.path.exists(marker), "the fake worker never finished")

    def test_the_spawn_is_one_detached_filemap_work_with_every_due_unit(self):
        other = unit_plain(self.folder)
        self.kick(self.unit, other)
        self.assertEqual(len(self.spawns), 1)
        argv, cwd = self.spawns[0]
        self.assertEqual(argv[0], sys.executable)
        self.assertEqual(os.path.realpath(argv[1]), BIN)
        self.assertEqual(argv[2], "filemap-work")
        self.assertEqual(sorted(argv[3:]), sorted([self.unit, other]))
        self.assertEqual(cwd, ds.STATE)
        for u in (self.unit, other):
            self.assertTrue(os.path.exists(self.stamp(u)), "a due unit's stamp is touched")

    def test_t6_two_kicks_one_second_apart_spawn_once_and_a_stamp_aged_61_s_spawns_again(self):
        self.kick(self.unit)
        self.assertEqual(len(self.spawns), 1)
        self.assertTrue(os.path.exists(self.stamp()), "the stamp is STATE/filemap-due-<unit>")
        time.sleep(1.0)
        self.kick(self.unit)
        self.assertEqual(len(self.spawns), 1, "a second kick within 60 s must not spawn")
        self.age_stamp(seconds=59)
        self.kick(self.unit)
        self.assertEqual(len(self.spawns), 1, "a stamp aged 59 s is not due yet")
        self.age_stamp(seconds=61)
        self.kick(self.unit)
        self.assertEqual(len(self.spawns), 2, "a stamp aged 61 s is due again")
        self.assertEqual(self.spawns[1][0][3:], [self.unit])

    def test_only_the_due_units_are_passed_to_the_worker(self):
        fresh, stale = unit_plain(self.folder), self.unit
        self.kick(stale)
        self.age_stamp(stale)
        self.spawns.clear()
        self.kick(fresh)  # touches fresh's stamp
        self.spawns.clear()
        self.kick(fresh, stale)
        self.assertEqual(len(self.spawns), 1)
        self.assertEqual(self.spawns[0][0][3:], [stale])

    def test_no_unit_due_spawns_nothing_and_an_empty_kick_spawns_nothing(self):
        self.kick(self.unit)
        self.spawns.clear()
        self.kick(self.unit)
        self.kick()
        self.assertEqual(self.spawns, [])


class Recorder(HostBase):
    """E2: filemap_note kicks once, after its appends, on PostToolUse only; and T2: no hook makes a network call."""

    def setUp(self):
        super().setUp()
        self.root2 = self.repo("proj2", "acme/other")
        self.app2 = self.mk(self.root2, "lib/two.py")
        self.kicks = []
        patcher = mock.patch.object(ds, "filemap_kick", lambda units: self.kicks.append(sorted(units)))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_post_tool_use_read_kicks_the_unit_it_appended_to_once(self):
        rc, out, err = self.run_hook(self.inp("Read", file_path=self.app))
        self.assertEqual((rc, out, err), (0, "", ""))
        self.assertEqual(self.kicks, [[self.unit]])

    def test_one_command_touching_two_repos_kicks_once_with_both_units(self):
        rc, out, err = self.run_hook(self.inp("Bash", command=f"diff {self.app} {self.app2}"))
        self.assertEqual((rc, out, err), (0, "", ""))
        self.assertEqual(self.kicks, [sorted([self.unit, unit_repo(self.root2)])])

    def test_pre_tool_use_and_agent_calls_never_kick(self):
        rc, out, err = self.run_hook(self.inp("Read", file_path=self.app))  # the control: a Post Read does kick
        self.assertEqual(self.kicks, [[self.unit]], "the control Read did not kick")
        self.kicks.clear()
        main = "main7"
        ds.write_private(ds._main_path(main), "{}")
        calls = [self.inp("Read", event="PreToolUse", file_path=self.app),
                 self.inp("Edit", event="PreToolUse", file_path=self.app, old_string="a", new_string="b"),
                 self.inp("Bash", event="PreToolUse", command=f"cat {self.app}")]
        for tool in ("Agent", "Task"):
            for event in ("PreToolUse", "PostToolUse"):
                d = self.inp(tool, event=event, description="XLI-1 x", prompt=f"see {self.app}", subagent_type="general-purpose")
                d["tool_use_id"] = "toolu_x"
                calls.append(d)
                h = dict(d, agent_id="agentxyz789")
                calls.append(h)
        for d in calls:
            with self.subTest(event=d["hook_event_name"], tool=d["tool_name"]):
                rc, out, err = self.run_hook(d)
                if (d["hook_event_name"] == "PreToolUse" and d["tool_name"] in ("Agent", "Task")
                        and "agent_id" not in d):
                    # XLI-1491: a main session's foreground Agent/Task call is backgrounded via updatedInput only
                    # (the full input, run_in_background true, no permissionDecision); XLI-932's rule stays: no kick.
                    self.assertEqual((rc, err), (0, ""))
                    self.assertEqual(json.loads(out), {"hookSpecificOutput": {
                        "hookEventName": "PreToolUse", "updatedInput": dict(d["tool_input"], run_in_background=True)}})
                else:
                    self.assertEqual((rc, out, err), (0, "", ""))
        self.assertEqual(self.kicks, [], "a hook other than a PostToolUse file tool kicked")

    def test_a_post_tool_use_that_records_nothing_kicks_no_unit(self):
        self.run_hook(self.inp("Bash", command="ls -la && echo done"))
        self.run_hook(self.inp("Read", file_path=os.path.join(self.root, "src", "missing.py")))
        self.assertEqual([k for k in self.kicks if k], [], "a kick with units although nothing was appended")

    def test_the_kick_comes_after_the_journal_line_is_written(self):
        seen = []

        def look(units):
            with open(self.journal_path()) as f:
                seen.append(len(f.read().splitlines()))
        with mock.patch.object(ds, "filemap_kick", look):
            self.run_hook(self.inp("Read", file_path=self.app))
        self.assertEqual(seen, [1])


class NoNetwork(HostBase):
    def test_t2_fifty_post_tool_use_hook_runs_make_no_network_call_and_spawn_at_most_once(self):
        guards = [mock.patch.object(ds, n, side_effect=AssertionError(n + " called from a hook")) for n in
                  ("computer_workbook",)]
        for g in guards:
            g.start()
            self.addCleanup(g.stop)
        kinds = [("Read", {"file_path": self.app}), ("Edit", {"file_path": self.app, "old_string": "a", "new_string": "b"}),
                 ("Bash", {"command": f"cat {self.app}"}), ("Grep", {"pattern": "x", "path": self.app})]
        self.calls[:] = []
        for i in range(50):
            tool, ti = kinds[i % len(kinds)]
            self.assertEqual(self.run_hook(self.inp(tool, **ti)), (0, "", ""), f"run {i}")
        self.assertEqual(self.calls, [], "a hook run made an http call")
        self.assertEqual(self.sent, [], "a hook run called api_json or mcp_tool")
        self.assertEqual(len(self.spawns), 1, "50 runs inside 60 s spawn the worker once")
        with open(self.journal_path()) as f:
            self.assertEqual(len(f.read().splitlines()), 50, "every run was journalled")


class WorkerLock(HostBase):
    """T3: the worker never waits on a held repo lock."""

    def test_t3_a_held_repo_lock_makes_the_worker_skip_at_once_and_keep_the_journal(self):
        self.memo(**{self.root: "acme/proj"})
        self.plant(self.unit, [self.app, self.app])
        before = self.journal_bytes()
        fd = self.held_lock(self.cache)
        t0 = time.time()
        r = self.work(self.unit, timeout=3)  # a blocking LOCK_EX would sit here for the whole timeout
        self.assertLess(time.time() - t0, 1.0)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual(self.journal_bytes(), before, "a skipped unit's journal must be left as it was")
        self.assertEqual(stat("busy"), 1)
        self.assertFalse(os.path.exists(self.cache), "nothing was folded under someone else's lock")
        fcntl.flock(fd, fcntl.LOCK_UN)  # the control: with the lock free the same worker folds the journal
        r = self.work(self.unit)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual(count(load(self.cache)["paths"]["src/app.py"]), 2)
        self.assertEqual(stat("busy"), 1, "no busy count when the lock was free")

    def test_a_worktree_and_its_main_checkout_share_one_lock(self):
        tree = self.repo("proj-wt", "acme/proj", worktree=True, main=self.root)
        t = self.mk(tree, "src/app.py")
        self.memo(**{self.root: "acme/proj", tree: "acme/proj"})
        self.plant(unit_repo(tree), [t])
        self.held_lock(self.cache)  # the main checkout's work holds the repo's lock: the worktree's unit waits for the next run
        r = self.work(unit_repo(tree), timeout=3)
        self.assertEqual((r.returncode, stat("busy")), (0, 1))
        self.assertTrue(os.path.exists(self.journal_path(unit_repo(tree))))


class WorkerBudget(HostBase):
    """T4: past the budget the worker is killed; the lock and the cache survive."""

    def test_t4_a_fold_that_sleeps_past_a_one_second_budget_is_killed_with_124(self):
        self.memo(**{self.root: "acme/proj"})
        self.plant_cache(self.cache, "acme/proj", self.root, {"src/app.py": [0, 1, time.time(), None]})
        planted = load(self.cache)
        self.plant(self.unit, [self.app])
        env = mock.patch.dict(os.environ, {"DATASTASH_FILEMAP_BUDGET_S": "1"})
        env.start()
        self.addCleanup(env.stop)
        for n in ("FILEMAP_BUDGET_S",):  # a module constant, when the builder reads it at load: same value
            p = mock.patch.object(ds, n, 1, create=True)
            p.start()
            self.addCleanup(p.stop)
        slow = mock.patch.object(ds, "filemap_fold", lambda U, cache: time.sleep(10))
        slow.start()
        self.addCleanup(slow.stop)
        code, secs, out = self.fork_run(self.worker_fn(self.unit), timeout=3)
        self.assertEqual(code, 124, f"the worker was not stopped by its budget (killed after {secs:.1f} s; output: {out!r})")
        self.assertLess(secs, 3)
        self.assertEqual(out, "", "the killed worker printed something")
        self.assert_lock_free(self.cache)
        self.assertEqual(load(self.cache), planted, "the cache is still the last whole one")
        self.assertEqual(stat("killed"), 1)


class Silence(HostBase):
    """T5: failures are silent, counted, and never change a hook's answer."""

    def hook_answer(self, **kw):
        return self.run_hook(self.inp("Read", file_path=self.app, **kw))

    def test_t5_a_recorder_that_raises_is_counted_and_the_answer_is_unchanged(self):
        with mock.patch.object(ds, "filemap_note", lambda inp: None):
            plain = self.hook_answer()
        self.assertEqual(plain, (0, "", ""))
        for n, exc in enumerate((RuntimeError("boom"), OSError("disk"), SystemExit(3)), 1):
            def boom(inp, exc=exc):
                raise exc
            with mock.patch.object(ds, "filemap_note", boom):
                self.assertEqual(self.hook_answer(), plain, type(exc).__name__)
            self.assertEqual(stat("hook_fail"), n, f"after {type(exc).__name__}")

    def test_t5_a_kick_that_raises_is_counted_and_the_answer_is_unchanged(self):
        with mock.patch.object(ds, "filemap_kick", side_effect=RuntimeError("kick")):
            self.assertEqual(self.hook_answer(), (0, "", ""))
        self.assertEqual(stat("hook_fail"), 1)

    def test_t5_a_spawn_that_raises_oserror_is_counted_and_the_answer_is_unchanged(self):
        def refuse(argv, cwd, env=None):
            raise OSError("no processes")
        ds.spawn_detached = refuse
        self.assertEqual(self.hook_answer(), (0, "", ""))
        self.assertEqual(stat("hook_fail"), 1)
        self.assertTrue(os.path.exists(self.journal_path()), "the line was journalled before the kick failed")

    def test_t5_a_journal_that_cannot_be_written_leaves_the_hook_silent(self):
        os.mkdir(self.journal_path())  # a folder where the journal file should be: the append fails
        self.assertEqual(self.hook_answer(), (0, "", ""))
        self.assertEqual(self.hook_answer(), (0, "", ""))
        self.assertEqual(self.spawns, [], "nothing was appended, so nothing is kicked")

    def test_the_counter_function_never_raises_and_prints_nothing(self):
        out, err = io.StringIO(), io.StringIO()
        path = os.path.join(ds.STATE, "filemap-stats.json")
        with redirect_stdout(out), redirect_stderr(err):
            ds._filemap_stat("hook_fail")  # makes the file
            self.assertEqual(stat("hook_fail"), 1)
            ds.write_private(path, "{ not json")
            ds._filemap_stat("hook_fail")
            os.unlink(path)
            os.mkdir(path)  # a folder where the file should be
            ds._filemap_stat("hook_fail")
            ds._filemap_stat("failed", "fold")
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))

    def test_the_stats_file_is_private_and_holds_the_documented_keys(self):
        ds._filemap_stat("busy")
        ds._filemap_stat("failed", "fold")
        ds._filemap_stat("failed", "fold")
        path = os.path.join(ds.STATE, "filemap-stats.json")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual((stat("busy"), stat(None, "fold")), (1, 2))

    def test_t5_a_fold_that_raises_is_counted_per_unit_and_the_worker_still_exits_0_silently(self):
        root2 = self.repo("proj2", "acme/other")
        app2 = self.mk(root2, "lib/two.py")
        self.memo(**{self.root: "acme/proj", root2: "acme/other"})
        self.plant(self.unit, [self.app])
        self.plant(unit_repo(root2), [app2])

        def boom(U, cache):
            raise RuntimeError("fold")
        with mock.patch.object(ds, "filemap_fold", boom):
            code, _secs, out = self.fork_run(self.worker_fn(self.unit, unit_repo(root2)), timeout=10)
        self.assertEqual((code, out), (0, ""))
        self.assertEqual(stat(None, "fold"), 2, "each unit's failed fold is counted and the next unit still runs")
        self.assertEqual(stat("killed"), 0)

    def test_t5_a_prune_that_raises_is_counted_and_the_fold_still_happened(self):
        self.memo(**{self.root: "acme/proj"})
        self.plant_cache(self.cache, "acme/proj", self.root, {"src/app.py": [0, 1, time.time(), None]},
                         pruned_at=time.time() - 2 * DAY)
        self.plant(self.unit, [self.app])

        def boom(cache):
            raise RuntimeError("prune")
        with mock.patch.object(ds, "filemap_prune", boom):
            code, _secs, out = self.fork_run(self.worker_fn(self.unit), timeout=10)
        self.assertEqual((code, out), (0, ""))
        self.assertEqual(stat(None, "prune"), 1)
        self.assertEqual(stat(None, "fold"), 0)
        self.assertEqual(count(load(self.cache)["paths"]["src/app.py"]), 2)


class WorkerDoesTheCacheWork(HostBase):
    """The worker folds and prunes with b2's functions, prunes only when pruned_at is over 24 h old, and prints nothing."""

    def old_cache(self, pruned_at):
        t = time.time() - 10 * DAY
        self.plant_cache(self.cache, "acme/proj", self.root,
                         {"src/app.py": [0, 1, t, None], "gone.py": [0, 5, t, None]}, pruned_at=pruned_at)
        self.mk(self.root, "src/other.py")  # (a live file, so the cache has more than the one key)
        self.memo(**{self.root: "acme/proj"})
        self.plant(self.unit, [self.app])

    def test_a_planted_journal_is_folded_into_the_repo_cache(self):
        self.memo(**{self.root: "acme/proj"})
        self.plant(self.unit, [self.app, self.app, self.mk(self.root, "README.md")])
        r = self.work(self.unit)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        data = load(self.cache)
        self.assertEqual({k: count(v) for k, v in data["paths"].items()}, {"src/app.py": 2, "README.md": 1})
        self.assertEqual(data["repo"], "acme/proj")
        self.assertEqual(self.journals_left(), [], "no journal and no .folding file is left")
        self.assertEqual(os.stat(self.cache).st_mode & 0o777, 0o600)

    def test_a_cache_pruned_over_24_h_ago_is_pruned_by_the_worker(self):
        self.old_cache(time.time() - 2 * DAY)
        r = self.work(self.unit)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        data = load(self.cache)
        self.assertIsNotNone(data["paths"]["gone.py"][3], "the vanished key was not marked gone")
        self.assertIsNone(data["paths"]["src/app.py"][3])
        self.assertGreater(data["pruned_at"], time.time() - 120)
        self.assertEqual(count(data["paths"]["src/app.py"]), 2, "the fold ran too")

    def test_a_cache_pruned_an_hour_ago_is_folded_but_not_pruned(self):
        planted = time.time() - 3600
        self.old_cache(planted)
        r = self.work(self.unit)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        data = load(self.cache)
        self.assertIsNone(data["paths"]["gone.py"][3], "pruned again within 24 h")
        self.assertAlmostEqual(data["pruned_at"], planted, places=3)
        self.assertEqual(count(data["paths"]["src/app.py"]), 2, "the fold ran")

    def test_the_worker_calls_b2s_functions(self):
        self.old_cache(time.time() - 2 * DAY)
        log = os.path.join(ds.STATE, "host-test-calls.jsonl")  # the forked child writes here; the parent reads it back
        real_fold, real_prune = ds.filemap_fold, ds.filemap_prune

        def note(*entry):
            with open(log, "a") as f:
                f.write(json.dumps(entry) + "\n")

        def fold(U, cache):
            note("fold", U, cache)
            return real_fold(U, cache)

        def prune(cache):
            note("prune", cache)
            return real_prune(cache)
        with mock.patch.object(ds, "filemap_fold", fold), mock.patch.object(ds, "filemap_prune", prune):
            code, _secs, out = self.fork_run(self.worker_fn(self.unit), timeout=10)
        self.assertEqual((code, out), (0, ""))
        with open(log) as f:
            calls = [json.loads(x) for x in f.read().splitlines()]
        self.assertEqual(calls, [["fold", self.unit, self.cache], ["prune", self.cache]])

    def test_a_private_unit_is_folded_into_the_private_cache_with_the_key_as_named(self):
        real = os.path.join(self.world, "realdir")
        write(os.path.join(real, "notes.txt"), "plain\n")
        link = os.path.join(self.world, "plainlink")
        os.symlink(real, link)
        named = os.path.join(link, "notes.txt")
        unit = unit_plain(self.folder)
        self.plant(unit, [named])
        r = self.work(unit)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        cache = private_cache(ds.agent_for(self.folder)["slug"])
        data = load(cache)
        self.assertEqual(list(data["paths"]), [named])
        with open(cache) as f:
            self.assertNotIn("realdir", f.read())
        self.assertEqual(self.caches("repo"), [])


class Latency(HostBase):
    """T7 (D6.7): the hook-side code adds under 20 ms at p95, with 100 real spawns inside the 1,000 timed calls."""

    def test_t7_filemap_note_and_kick_p95_is_under_20_ms(self):
        files = {"Read": self.app, "Edit": self.mk(self.root, "src/edit.py"), "Grep": self.mk(self.root, "src/grep.py"),
                 "Bash": self.mk(self.root, "src/bash.py")}
        fixtures = {"Read": {"file_path": files["Read"]},
                    "Edit": {"file_path": files["Edit"], "old_string": "x", "new_string": "y"},
                    "Grep": {"pattern": "x", "path": files["Grep"]},
                    "Bash": {"command": f"cat {files['Bash']} # " + "x" * (64 * 1024)}}  # a 64 KB command
        order = ["Read"] * 4 + ["Edit"] * 2 + ["Grep"] * 2 + ["Bash"] * 2  # 40 / 20 / 20 / 20 %
        self.plant(self.unit, [self.app] * 2000)  # a 2,000-line journal already there
        real = self.saved["spawn_detached"]
        spawned = []

        def sleeper(argv, cwd, env=None):  # one real detached process per spawn, in place of the worker
            spawned.append(argv)
            real([sys.executable, "-c", "import time; time.sleep(1)"], cwd)
        ds.spawn_detached = sleeper
        inputs = {k: self.inp(k, **v) for k, v in fixtures.items()}
        times = []
        scope = warnings.catch_warnings()  # the dropped Popen of a running sleeper is a ResourceWarning, not a failure
        scope.__enter__()
        self.addCleanup(scope.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        for i in range(1000):
            if i % 10 == 0 and os.path.exists(self.stamp()):
                self.age_stamp()  # every 10th call is due
            inp = inputs[order[i % len(order)]]
            t0 = time.perf_counter()
            ds.filemap_note(inp)
            times.append((time.perf_counter() - t0) * 1000)
        times.sort()
        p50, p95, mx = times[499], times[949], times[-1]
        print(f"\nT7 filemap_note+kick over 1,000 calls ({len(spawned)} spawns): p50 {p50:.3f} ms, p95 {p95:.3f} ms, max {mx:.3f} ms",
              file=sys.__stdout__, flush=True)
        self.assertEqual(len(spawned), 100, "every 10th call is due: 100 real spawns")
        self.assertLess(p95, 20.0, f"p95 {p95:.2f} ms")
        time.sleep(1.2)  # the 100 sleepers end before the test does


class Wiring(HostBase):
    def test_the_worker_is_a_hook_command_in_the_command_table(self):
        self.assertTrue(callable(ds.command_table()["filemap-work"]))
        self.assertIn("filemap-work", ds.HOOK_COMMANDS)

    def test_the_readme_what_is_stored_where_names_the_filemap_state_files(self):
        with open(README, encoding="utf-8") as f:
            text = f.read()
        head = "## What is stored where"
        self.assertIn(head, text)
        section = text.split(head, 1)[1]
        section = section.split("\n## ", 1)[0]
        self.assertIn("filemap-", section, 'README "What is stored where" does not name the filemap- STATE files')


class PrivacyPins(F.FoldBase):
    """A b2 privacy rule, pinned here (XPM 12-12). Built on b2's own base, so it is GREEN at base (b2 already does it right):
    the private cache's key is the path as named; the realpath of a symlinked folder never reaches the cache."""

    def test_private_cache_key_is_the_path_as_named_never_the_realpath(self):
        real = os.path.join(self.world, "realdir")
        realfile = write(os.path.join(real, "notes.txt"), "plain\n")
        link = os.path.join(self.world, "plainlink")
        os.symlink(real, link)
        named = os.path.join(link, "notes.txt")
        unit = unit_plain(self.folder)  # not in a repo: the private cache
        self.plant(unit, [named])
        cache = private_cache(ds.agent_for(self.folder)["slug"])
        data = self.fold(unit, cache)
        self.assertEqual(list(data["paths"]), [named], "the key is the path as named")
        with open(cache) as f:
            text = f.read()
        self.assertIn(named, text)
        self.assertNotIn(realfile, text, "the realpath reached the private cache")
        self.assertNotIn(os.path.join(self.world, "realdir"), text)
        self.assertEqual(self.caches("repo"), [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
