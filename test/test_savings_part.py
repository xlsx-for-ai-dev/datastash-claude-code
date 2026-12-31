#!/usr/bin/env python3
"""Offline tests for XLI-1432 (part A of XLI-1430; plan ops/plans/XLI-1432-plan.md section i, tests 14-17 and the plugin
half of 13): `dds savings` / `datastash savings`, the free savings report.
The plugin reads the person's own Claude Code transcripts on this computer (a trimmed study-ship reader), keeps the last
full ISO week (Monday 00:00 to Sunday 24:00, local time; one `week` value, never a rolling 7 days), collapses the lines by
(week, event, tool, program, model) into total rows of exactly
  week, event, tool, program, model, count, errors, retries, hook_blocks, tokens_in, tokens_out, minutes
and sends them in one POST /api/v1/agent/savings. No raw line, path, URL, host or user name leaves the computer.
The parts under test (the build writes them):
  ds.savings_last_week(now) -> (monday "YYYY-MM-DD", start epoch, end epoch) of the last full local ISO week before now
  ds.savings_body(lines, now) -> {"totals": [row, ...]} from study-ship-shaped lines, the last full week only
  ds.cmd_savings(args) -> the command: read, collapse, send, show the reply as given; "savings" in ds.command_table()
Every value is made up. No network, no key; under test/harness.py.
Run: python3 -m pytest -q test/test_savings_part.py"""
import io
import json
import os
import random
import sys
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401  (a throwaway HOME, datastash folder and Claude Code folder; no network)
from test_status import Base, ds  # noqa: E402

# Local time is what makes the week: a zone that is not UTC, so a UTC-only week is caught.
os.environ["TZ"] = "America/Chicago"
time.tzset()

SAVINGS_PATH = "/api/v1/savings/study"  # XLI-1457 X1: the public route, no sign-in
ROW_KEYS = sorted(["week", "event", "tool", "program", "model", "count", "errors", "retries", "hook_blocks", "tokens_in",
                   "tokens_out", "minutes"])
EVENTS = {"msg", "tool", "prompt", "hook", "dds", "unknown"}
TOOLS = {"Bash", "Read", "Edit", "Write", "Grep", "Glob", "Agent", "Task", "WebFetch", "WebSearch", "NotebookEdit",
         "TodoWrite", "SendMessage", "Skill", "ToolSearch", "mcp", "other"}
PROGRAMS = {"git", "gh", "npm", "node", "python3", "bash", "datastash", "dds", "docker", "pip", "cargo", "claude",
            "linear-card", "card-step", "systemctl", "crontab", "apt", "other"}
INTS = ("count", "errors", "retries", "hook_blocks", "tokens_in", "tokens_out")
BODY_LIMIT = 10 * 1024 * 1024  # x-live REQUEST_BODY_LIMIT_BYTES
PERSONAL = ["jane", "Jane", "smith", "box-1", "example.com", "/Users", "/home/", "notes.txt", "https://", "x.co",
            "0b7d3c1e", "acme", ".jsonl", "XLI-9999", "builder-x1432"]
CT = datetime.now().astimezone().tzinfo


def local(y, m, d, hh=12, mm=0):
    """An epoch for a local (America/Chicago) wall time."""
    return time.mktime((y, m, d, hh, mm, 0, 0, 0, -1))


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


NOW = local(2026, 12, 23, 12)  # a Wednesday; the last full week is Mon 2026-12-14 .. Sun 2026-12-20
LAST_MONDAY = "2026-12-14"


def line(event, t0, minutes=1.0, **kw):
    """One study-ship v1 line, with every field the plugin must never send (target, agent, box, session, src, label...)."""
    base = dict(v=1, agent="jane_smith", box="box-1.example.com", session="0b7d3c1e-1111-4222-8333-444455556666",
                layer="main", sub=None, parent=None, depth=0, label="look at jane.smith notes", role="builder-x1432",
                dds_step=None, card="XLI-9999", pt_step=None, event=event, t_start=iso(t0), t_end=iso(t0 + minutes * 60),
                end_known=True, model="claude-opus-5-5", tokens_in=None, tokens_cache_write=None, tokens_cache_read=None,
                tokens_out=None, src=["-Users-jane-smith-work/0b7d3c1e.jsonl", 42], reader_version=3)
    base.update(kw)
    return base


def tool(name, t0, minutes=0.5, target=None, ok=True, **kw):
    return line("tool", t0, minutes, tool=name, tool_use_id="toolu_x", message_id="msg_x", target=target,
                input_sha="abc123abc123", background=False, retry_of=None, ok=ok,
                error_class=None if ok else "exit", exit_code=0 if ok else 1, **kw)


def msg(t0, minutes=0.2, tin=1000, tout=300, model="claude-opus-5-5"):
    return line("msg", t0, minutes, model=model, tokens_in=tin, tokens_out=tout, stop_reason="tool_use",
                message_id="msg_x")


def a_day(t0):
    """A few minutes of ordinary work starting at t0, every line carrying personal values the plugin must drop."""
    return [
        msg(t0),
        tool("Bash", t0 + 60, 2.0, target="git commit XLI-9999"),
        tool("Bash", t0 + 200, 1.5, target="rsync /Users/jane smith/notes.txt box-1.example.com:/tmp", ok=False),
        tool("Read", t0 + 300, 0.1, target="/Users/jane smith/notes.txt"),
        tool("Edit", t0 + 400, 0.3, target="/home/jane/src/a.ts"),
        tool("WebFetch", t0 + 500, 0.4, target=None, url="https://x.co/a"),
        tool("mcp__acme__x", t0 + 600, 0.2),
        tool("mcp__plugin_datastash_datastash__ledger_inbox_read", t0 + 700, 0.1),
        line("prompt", t0 + 800, 0.0, by="owner", length=120),
        line("hook", t0 + 900, 0.05, hook="PreToolUse:Bash", hook_event="PreToolUse", result="hook_blocking_error",
             blocked=True, duration_ms=3000, tool_use_id="toolu_x", uuid="u-1"),
        msg(t0 + 1000, model="jane.smith"),  # a model id that is not claude-*: sent as other
    ]


class Needs(unittest.TestCase):
    def part(self, name):
        fn = getattr(ds, name, None)
        self.assertTrue(callable(fn), f"ds.{name} (the savings part) is not built")
        return fn

    def body(self, lines, now=NOW):
        b = self.part("savings_body")(lines, now=now)
        self.assertIsInstance(b, dict)
        self.assertIn(sorted(b), (["totals"], ["totals", "v"]))  # XLI-1457 X1: the body is {"v": 1, "totals"}
        self.assertEqual(b.get("v"), 2)  # XLI-1457b plan part 1: the body is v 2
        self.assertIsInstance(b["totals"], list)
        return b

    def assert_allowed(self, totals):
        """Every row is exactly the allow-listed keys and every value is in its set or pattern."""
        for r in totals:
            runs = r.get("runs")  # XLI-1457b: v 2 adds `runs`, a whole number >= 1; the other keys are the old twelve
            if runs is not None:
                self.assertIsInstance(runs, int, r)
                self.assertGreaterEqual(runs, 1, r)
            r = {k: v for k, v in r.items() if k != "runs"}
            self.assertEqual(sorted(r), ROW_KEYS, r)
            self.assertRegex(r["week"], r"^\d{4}-\d{2}-\d{2}$")
            self.assertEqual(datetime.strptime(r["week"], "%Y-%m-%d").weekday(), 0, r)
            self.assertIn(r["event"], EVENTS, r)
            self.assertTrue(r["tool"] is None or r["tool"] in TOOLS or (isinstance(r["tool"], str) and
                            r["tool"].startswith("ledger_") and r["tool"] in ds_tool_names()), r)
            self.assertTrue(r["program"] is None or r["program"] in PROGRAMS, r)
            if r["program"] is not None:
                self.assertEqual(r["tool"], "Bash", r)
            self.assertRegex(r["model"], r"^(claude-[a-z0-9-]{1,40}|other)$")
            for k in INTS:
                self.assertIsInstance(r[k], int, (k, r))
                self.assertNotIsInstance(r[k], bool, (k, r))
                self.assertGreaterEqual(r[k], 0, (k, r))
            self.assertIsInstance(r["minutes"], (int, float), r)
            self.assertGreaterEqual(r["minutes"], 0, r)


def ds_tool_names():
    """datastash's own tool names as the plugin knows them (the ones it may send by name)."""
    names = getattr(ds, "SAVINGS_DDS_TOOLS", None)
    return set(names) if names else {"ledger_inbox_read", "ledger_inbox_send", "ledger_rows_get", "ledger_rows_upsert"}


class WholeWeeks(Needs):  # test 17
    def test_the_last_full_week_is_monday_to_sunday_local_time(self):
        week, start, end = self.part("savings_last_week")(NOW)
        self.assertEqual(week, LAST_MONDAY)
        self.assertEqual(start, local(2026, 12, 14, 0))
        self.assertEqual(end, local(2026, 12, 21, 0))
        # on the Monday itself, the week just ended is the last full one; never a rolling 7 days
        self.assertEqual(self.part("savings_last_week")(local(2026, 12, 21, 0, 30))[0], LAST_MONDAY)
        self.assertEqual(self.part("savings_last_week")(local(2026, 12, 20, 23, 30))[0], "2026-12-07")
        self.assertEqual(self.part("savings_last_week")(local(2026, 12, 27, 23, 59))[0], LAST_MONDAY)

    def test_lines_from_wednesday_to_tuesday_give_one_week_with_the_same_hours_as_that_week_alone(self):
        lines, inside = [], []
        for d in range(7):  # Wed 12-16 .. Tue 12-22: crosses Monday 12-21
            t0 = local(2026, 12, 16, 10) + d * 86400
            day = a_day(t0)
            lines += day
            if t0 < local(2026, 12, 21, 0):
                inside += day
        crossing = self.body(lines)
        self.assertEqual({r["week"] for r in crossing["totals"]}, {LAST_MONDAY})
        alone = self.body(inside)
        key = lambda r: (r["week"], r["event"], str(r["tool"]), str(r["program"]), r["model"])  # noqa: E731
        self.assertEqual(sorted(crossing["totals"], key=key), sorted(alone["totals"], key=key))
        self.assertEqual(sum(r["count"] for r in crossing["totals"]), len(inside))
        want = sum((datetime.fromisoformat(x["t_end"].replace("Z", "+00:00")) -
                    datetime.fromisoformat(x["t_start"].replace("Z", "+00:00"))).total_seconds() / 60 for x in inside)
        self.assertAlmostEqual(sum(r["minutes"] for r in crossing["totals"]), want, places=2)

    def test_a_line_late_sunday_local_time_is_in_the_week_though_it_is_monday_in_utc(self):
        late = local(2026, 12, 20, 21)  # Sun 21:00 CT = Mon 03:00 UTC
        early = local(2026, 12, 21, 0, 30)  # Mon 00:30 CT: the next week
        b = self.body([tool("Read", late, 0.1), tool("Read", early, 0.1)])
        self.assertEqual(sum(r["count"] for r in b["totals"]), 1)
        self.assertEqual({r["week"] for r in b["totals"]}, {LAST_MONDAY})

    def test_the_counts_are_summed(self):
        t0 = local(2026, 12, 15, 9)
        lines = a_day(t0) + a_day(t0 + 3600)
        b = self.body(lines)
        totals = b["totals"]
        self.assertEqual(sum(r["count"] for r in totals), len(lines))
        self.assertEqual(sum(r["errors"] for r in totals), sum(1 for x in lines if x.get("ok") is False))
        self.assertEqual(sum(r["hook_blocks"] for r in totals), sum(1 for x in lines if x.get("blocked") is True))
        self.assertEqual(sum(r["tokens_out"] for r in totals), sum(x.get("tokens_out") or 0 for x in lines))
        keys = [(r["week"], r["event"], r["tool"], r["program"], r["model"]) for r in totals]
        self.assertEqual(len(keys), len(set(keys)), "one row per (week, event, tool, program, model)")


class OnlyTheAllowList(Needs):  # test 14
    def test_the_body_holds_only_allow_listed_keys_and_values_and_none_of_the_line_values(self):
        lines = []
        for d in range(5):
            lines += a_day(local(2026, 12, 14, 9) + d * 86400)
        b = self.body(lines)
        self.assertTrue(b["totals"])
        self.assert_allowed(b["totals"])
        text = json.dumps(b)
        for s in PERSONAL:
            self.assertNotIn(s, text)
        for k in ("target", "agent", "box", "session", "src", "label", "role", "card", "sub", "parent", "url"):
            self.assertNotIn(f'"{k}"', text)
        got = {(r["tool"], r["program"]) for r in b["totals"] if r["event"] == "tool"}
        self.assertIn(("Bash", "git"), got)
        self.assertIn(("Bash", "other"), got)  # rsync is not on the program list
        self.assertIn(("Read", None), got)
        models = {r["model"] for r in b["totals"]}
        self.assertIn("claude-opus-5-5", models)
        self.assertIn("other", models)
        self.assertNotIn("jane.smith", models)

    def test_a_secret_shaped_model_id_is_never_sent(self):
        b = self.body([msg(local(2026, 12, 15, 9), model="claude-sk-abcd1234efgh5678")])
        self.assertNotIn("sk-abcd1234efgh5678", json.dumps(b))
        self.assert_allowed(b["totals"])


class ForeignAndOldNames(Needs):  # test 16
    def test_an_unknown_mcp_server_is_mcp_and_a_ledger_name_not_in_the_registry_is_other(self):
        t0 = local(2026, 12, 16, 9)
        b = self.body([
            tool("mcp__acme__x", t0),
            tool("mcp__claude_ai_Acme_Corp__lookup", t0 + 10),
            tool("mcp__plugin_datastash_datastash__ledger_inbox_read", t0 + 20),
            tool("mcp__claude_ai_datastash__ledger_rows_get", t0 + 30),
            tool("mcp__plugin_datastash_datastash__ledger_gone_x1432", t0 + 40),
            tool("ledger_old_name_x1432", t0 + 50),
            tool("jane_smith", t0 + 60),
        ])
        by = {}
        for r in b["totals"]:
            by[r["tool"]] = by.get(r["tool"], 0) + r["count"]
        self.assertEqual(by.get("mcp"), 2)
        self.assertEqual(by.get("ledger_inbox_read"), 1)
        self.assertEqual(by.get("ledger_rows_get"), 1)
        self.assertEqual(by.get("other"), 3)
        text = json.dumps(b)
        for s in ("acme", "Acme", "gone_x1432", "old_name_x1432", "jane"):
            self.assertNotIn(s, text)
        self.assert_allowed(b["totals"])


class WeekSize(Needs):  # test 15
    def test_a_100k_line_week_collapses_far_under_the_body_limit(self):
        rnd = random.Random(1432)
        start = local(2026, 12, 14, 0)
        names = ["Bash", "Read", "Edit", "Write", "Grep", "Glob", "Agent", "TodoWrite", "mcp__acme__x",
                 "mcp__plugin_datastash_datastash__ledger_inbox_read", "mcp__plugin_datastash_datastash__ledger_rows_get"]
        progs = ["git status", "gh pr view", "npm test", "node x.js", "python3 a.py", "datastash api", "docker ps",
                 "rsync /Users/jane smith/a box-1.example.com:", "ssh box-1.example.com", "card-step XLI-9999 tests"]
        models = ["claude-opus-5-5", "claude-sonnet-4-5", "claude-haiku-4-5"]
        lines = []
        for i in range(100_000):
            t0 = start + rnd.random() * 7 * 86400 * 0.999
            if rnd.random() < 0.35:
                lines.append(msg(t0, rnd.random(), rnd.randint(1, 4000), rnd.randint(1, 2000), rnd.choice(models)))
            else:
                n = rnd.choice(names)
                lines.append(tool(n, t0, rnd.random(), target=rnd.choice(progs) if n == "Bash" else "/Users/jane smith/f",
                                  model=rnd.choice(models), ok=rnd.random() > 0.03))
        b = self.body(lines)
        size = len(json.dumps(b).encode())
        self.assertLess(size, BODY_LIMIT)
        self.assertLess(len(b["totals"]), 5000)
        self.assertEqual(sum(r["count"] for r in b["totals"]), len(lines))
        self.assert_allowed(b["totals"])


REPLY = {"title": "savings report", "top3": [{"kind": "event to act", "hours_per_week": 6.5},
                                            {"kind": "check state", "hours_per_week": 3.0}],
         "dds_hours": 4.2, "pt_hours": "not measured yet", "compare_line": "Our own agents got back 27.2 h a week with dds.",
         "next_step": "Type dds sync so your agents answer events as they come."}


class TheCommand(Base, Needs):  # tests 13 (plugin output) and 14 (the outgoing call)
    def setUp(self):
        super().setUp()
        self.sent = []
        reply = self.reply = dict(REPLY)

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
            self.sent.append((method, path, key, body))
            return 200, "application/json", json.dumps(reply)
        ds.http = fake_http
        # One Claude Code session of last full week, in a folder whose name holds a made-up person's name.
        proj = os.path.join(ds.CLAUDE_DIR, "projects", "-Users-jane-smith-work")
        os.makedirs(proj, exist_ok=True)
        now = time.time()
        today = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
        monday = today - timedelta(days=today.weekday() + 7)
        self.week = monday.strftime("%Y-%m-%d")
        t = (monday + timedelta(days=2, hours=10)).timestamp()
        sid = "0b7d3c1e-1111-4222-8333-444455556666"
        rows = [
            {"type": "user", "timestamp": iso(t), "sessionId": sid, "cwd": "/Users/jane smith/work", "uuid": "u-0",
             "origin": {"kind": "human"}, "message": {"role": "user", "content": "look at /Users/jane smith/notes.txt"}},
            {"type": "assistant", "timestamp": iso(t + 30), "sessionId": sid, "cwd": "/Users/jane smith/work",
             "message": {"id": "msg_1", "model": "claude-opus-5-5", "usage": {"input_tokens": 100, "output_tokens": 50},
                         "content": [{"type": "tool_use", "id": "toolu_1", "name": "Bash",
                                      "input": {"command": "git status /Users/jane smith/work"}}]}},
            {"type": "user", "timestamp": iso(t + 40), "sessionId": sid, "message": {"content": [
                {"type": "tool_result", "tool_use_id": "toolu_1", "content": "On branch main, box-1.example.com"}]}},
            {"type": "assistant", "timestamp": iso(t + 60), "sessionId": sid,
             "message": {"id": "msg_2", "model": "claude-opus-5-5", "usage": {"input_tokens": 80, "output_tokens": 20},
                         "content": [{"type": "tool_use", "id": "toolu_2", "name": "Read",
                                      "input": {"file_path": "/Users/jane smith/notes.txt"}},
                                     {"type": "tool_use", "id": "toolu_3", "name": "mcp__acme__x",
                                      "input": {"who": "jane.smith@example.com"}}]}},
            {"type": "user", "timestamp": iso(t + 70), "sessionId": sid, "message": {"content": [
                {"type": "tool_result", "tool_use_id": "toolu_2", "content": "jane smith's notes"},
                {"type": "tool_result", "tool_use_id": "toolu_3", "content": "ok", "is_error": True}]}},
        ]
        os.makedirs(os.path.join(proj, sid, "subagents"), exist_ok=True)  # XLI-1457b: a subagent transcript is the run
        path = os.path.join(proj, sid, "subagents", "agent-zqrun1.jsonl")
        with open(path, "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        os.utime(path, (t + 80, t + 80))

    def test_savings_is_a_command(self):
        self.assertIn("savings", ds.command_table())

    def test_dds_savings_sends_one_call_of_allow_listed_totals_and_shows_the_report(self):
        cmd = self.part("cmd_savings")
        rc, out, err = self.run_cmd(cmd, ["--yes"])  # XLI-1457 X1: a run with no terminal sends only with --yes
        self.assertEqual(rc, 0, out + err)
        calls = [c for c in self.sent if c[1] == SAVINGS_PATH]
        self.assertEqual(len(calls), 1, self.sent)
        method, _path, _key, body = calls[0]
        self.assertEqual(method, "POST")
        if isinstance(body, (bytes, str)):
            body = json.loads(body)
        self.assertEqual(sorted(body), ["totals", "v"])
        self.assertEqual(body["v"], 2)
        self.assertTrue(body["totals"])
        self.assert_allowed(body["totals"])
        self.assertEqual({r["week"] for r in body["totals"]}, {self.week})
        text = json.dumps(body)
        for s in PERSONAL:
            self.assertNotIn(s, text)
        # XLI-1457b: the one subagent file is one run, so one row of its dominant (tool, program) pair
        self.assertEqual(sum(r["runs"] for r in body["totals"]), 1)
        got = {(r["event"], r["tool"], r["program"]) for r in body["totals"]}
        self.assertTrue(got <= {("tool", "Bash", "git"), ("tool", "Read", None), ("tool", "mcp", None)}, got)
        # the report as given: its title, never the word "estimate"
        self.assertIn("savings report", out)
        self.assertIn("not measured yet", out)
        self.assertNotRegex(out + err, r"(?i)estimat")

    def test_no_savings_text_in_the_plugin_says_estimate(self):
        self.part("cmd_savings")
        texts = {k: v for k, v in vars(ds).items() if k.upper().startswith("SAVINGS") and isinstance(v, str)}
        self.assertTrue(texts, "the savings part's own lines (SAVINGS_* constants)")
        for k, v in texts.items():
            self.assertNotRegex(v, r"(?i)estimat", k)
        help_text = io.StringIO()
        with redirect_stdout(help_text), redirect_stderr(io.StringIO()):
            try:
                self.part("cmd_savings")(["--help"])
            except SystemExit:
                pass
        self.assertNotRegex(help_text.getvalue(), r"(?i)estimat")


if __name__ == "__main__":
    unittest.main()
