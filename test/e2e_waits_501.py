#!/usr/bin/env python3
"""e2e_waits_501.py: XLI-501 live check, against https://getdatastash.com, with one agent key of this computer.
A real notice wait, end to end:
  1. a throwaway datastash folder (DATASTASH_CONFIG_DIR) and HOME; the agent's record is copied there under a test name
     (E2E_NAME, default "<agent> e2e 501", so its tabs are "Waits: <test name>") with its key (mode 600, never printed);
  2. the plugin's own listener runs there (`datastash watch` in a throwaway folder linked to the agent) and catches up;
     one PreToolUse hook ends any wait the catch-up opened;
  3. a real notice: a datastash timer for the agent (ledger_timer_set, 12 s ahead, marked as a test), which datastash
     posts to the agent's inbox;
  4. PASS needs: the listener opens a notice wait when it sees the message; the real PreToolUse hook (the plugin's own
     `agent-tool` command, hook JSON on stdin, E2E_GAP seconds later) ends it as one row (label notice, about E2E_GAP
     seconds); the plugin's own background send (never a send by hand) puts that row in the agent's "Waits: <test name>" tab and its day in "Waits per day:
     <test name>"; both rows are read back from datastash and hold only labels and times;
  5. the A/B day (the switch the checker sets after the person's typed "datastash dds off for a day"): a second real
     notice opens a wait but wakes nobody (no wake line, the held-wake log line), and is recorded and sent as DDS off.
Env: E2E_AGENT_SLUG (default xpm), E2E_NAME, E2E_GAP (default 8). Run with python3 -I. Never prints a key.
The throwaway folder goes to ~/trash at the end (never removed)."""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.realpath(os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash"))
REAL_HOME = os.path.expanduser("~")
REAL_CONF = os.path.join(REAL_HOME, ".config", "datastash")
SLUG = os.environ.get("E2E_AGENT_SLUG", "xpm")
GAP = float(os.environ.get("E2E_GAP", "8"))
SID = "e2e50100-0000-4000-8000-%012d" % (int(time.time()) % 10 ** 12)


def fail(why):
    print(f"FAIL: {why}")
    sys.exit(1)


def wait_rows(ds, key, wb, tab, k, ok=lambda c: True, within=120):
    """The tab's row with key k, read back from datastash, once the plugin's background send has put it there."""
    end = time.time() + within
    while time.time() < end:
        err, got = ds.mcp_tool(key, "ledger_rows_get", {"workbook_id": wb, "tab": tab, "keys": [k]})  # the tab is keyed
        cells = [x.get("cells", x) for x in (got.get("rows") or [])] if not err and isinstance(got, dict) else []
        cells = [c for c in cells if isinstance(c, dict) and c.get("key") == k and ok(c)]
        if cells:
            return cells
        time.sleep(3)
    return []


def main():
    rec = json.load(open(os.path.join(REAL_CONF, f"agent-{SLUG}.json")))
    name = os.environ.get("E2E_NAME") or f"{rec['name']} e2e 501"
    tslug = "e2e-501-" + SLUG
    root = tempfile.mkdtemp(prefix="e2e-501-")
    conf, home, proj = (os.path.join(root, x) for x in ("conf", "home", "proj"))
    for d in (conf, home, proj):
        os.makedirs(d, mode=0o700)
    env = dict(os.environ, DATASTASH_CONFIG_DIR=conf, HOME=home, CLAUDE_CONFIG_DIR=os.path.join(home, ".claude"))
    env.pop("CLAUDE_PROJECT_DIR", None)
    os.environ.update(DATASTASH_CONFIG_DIR=conf, HOME=home)
    loader = importlib.machinery.SourceFileLoader("ds501", SCRIPT)
    spec = importlib.util.spec_from_loader("ds501", loader)
    ds = importlib.util.module_from_spec(spec)
    loader.exec_module(ds)
    ds.ensure_dirs()
    ds.write_private(ds.conf_path(tslug), json.dumps({"name": name, "workbook_id": rec["workbook_id"],
                                                      "agent_id": rec.get("agent_id"), "projects": [proj]}))
    with open(os.path.join(REAL_CONF, f"agent-{SLUG}.key")) as f:
        ds.write_private(ds.key_path(tslug), f.read())
    key = ds.read_key(tslug)
    if not key:
        fail("the agent key could not be read")
    wb = rec["workbook_id"]
    watch = subprocess.Popen([sys.executable, "-I", SCRIPT, "watch"], cwd=proj, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True)
    ok = False
    try:
        # the listener's start and catch-up (any backlog it sees opens a wait, which one hook ends)
        logp = ds.log_path(tslug)
        end = time.time() + 60
        while time.time() < end and not (os.path.exists(logp) and "listen: start" in open(logp).read()):
            time.sleep(0.5)
        time.sleep(8)
        hook = {"hook_event_name": "PreToolUse", "session_id": SID, "cwd": proj, "tool_name": "Bash",
                "tool_use_id": "e2e-pre-0", "tool_input": {"command": "true"}}
        subprocess.run([sys.executable, "-I", SCRIPT, "agent-tool"], input=json.dumps(hook), cwd=proj, env=env,
                       text=True, capture_output=True, timeout=60)
        before = len(ds.waits_rows(tslug)[0])
        if ds._waits_read(tslug)["open"].get("notice"):
            fail("a notice wait was still open before the test message")
        # the real notice
        sent_at = time.time()
        # a datastash timer: datastash itself posts it to the agent's inbox (a message the agent sends itself is not
        # a notice for it)
        err, body = ds.mcp_tool(key, "ledger_timer_set", {"workbook_id": wb, "in_minutes": 0.2,
                                                          "note": "XLI-501 e2e test notice (plugin measured waits). "
                                                                  "No action needed."})
        if err:
            fail(f"the test timer was not set ({body.get('code') if isinstance(body, dict) else body})")
        end = time.time() + 240
        opened = None
        while time.time() < end and opened is None:
            opened = ds._waits_read(tslug)["open"].get("notice")
            time.sleep(0.5)
        if not opened:
            fail("the listener did not open a notice wait within 240 s of the timer")
        print(f"notice wait opened {opened - sent_at:.1f} s after the timer was set")
        time.sleep(GAP)
        hook["tool_use_id"] = "e2e-pre-1"
        acted = time.time()
        subprocess.run([sys.executable, "-I", SCRIPT, "agent-tool"], input=json.dumps(hook), cwd=proj, env=env,
                       text=True, capture_output=True, timeout=60)
        rows = ds.waits_rows(tslug)[0][before:]
        if len(rows) != 1 or rows[0]["label"] != "notice":
            fail(f"expected one notice row, got {[r.get('label') for r in rows]}")
        r = rows[0]
        if abs(r["start"] - opened) > 0.01 or not (acted - 1 <= r["end"] <= acted + 30):
            fail("the row's times are not the notice's arrival and the next step")
        print(f"recorded: {json.dumps({k: r[k] for k in ('key', 'label', 'seconds', 'dds')})}")
        # no send by hand: the plugin's own background send (started by the hook when the wait closed, or the
        # listener's) puts the row in the tab
        cells = wait_rows(ds, key, wb, ds.WAITS_TAB.format(name=name), r["key"])
        if not cells:
            fail("the background send did not put the row in the tab within 120 s")
        print(f"row in the tab {time.time() - acted:.1f} s after the wait closed (background send)")
        if "(soon after they closed)" not in open(logp).read():
            fail("the row did not go by the background send the closed wait started")
        c = {k: v for k, v in cells[0].items() if not k.startswith("_")}
        if not {"key", "label", "start", "end", "seconds", "dds"} <= set(c) or c["label"] != "notice to next step":
            fail(f"the tab row is not the wait: {sorted(c)}")
        print(f"tab row read back: {json.dumps({k: c[k] for k in ('label', 'start', 'end', 'seconds', 'dds')})}")
        day = ds._waits_day(r["start"])
        drows = wait_rows(ds, key, wb, ds.WAITS_DAY_TAB.format(name=name), day)
        if not drows:
            fail("the day row is not in the per-day tab")
        print(f"day row read back: {json.dumps({k: drows[0].get(k) for k in ('day', 'waited_seconds', 'dds_on_seconds', 'dds_off_seconds')})}")
        # the A/B day: the switch as the checker sets it after the person's typed phrase (the typed check itself is in
        # test_xli501.py); the next real notice wakes nobody and is still measured, as DDS off
        ds._ab_set(tslug, False)
        wakes = open(logp).read().count("listen: wake")
        before = len(ds.waits_rows(tslug)[0])
        sent_at = time.time()
        err, body = ds.mcp_tool(key, "ledger_timer_set", {"workbook_id": wb, "in_minutes": 0.2,
                                                          "note": "XLI-501 e2e test notice, DDS off (plugin measured "
                                                                  "waits). No action needed."})
        if err:
            fail("the second test timer was not set")
        end, opened = time.time() + 240, None
        while time.time() < end and opened is None:
            opened = ds._waits_read(tslug)["open"].get("notice")
            time.sleep(0.5)
        if not opened:
            fail("off day: the listener did not open a notice wait within 240 s of the timer")
        end = time.time() + 90  # past the listener's wake pacing (a wake at least 30 s after the last)
        while time.time() < end and "no wake (DDS off for the A/B day)" not in open(logp).read():
            time.sleep(0.5)
        log_now = open(logp).read()
        if log_now.count("listen: wake") != wakes or "no wake (DDS off for the A/B day)" not in log_now:
            fail("off day: the listener woke the session, or did not log the held wake")
        hook["tool_use_id"] = "e2e-pre-2"
        subprocess.run([sys.executable, "-I", SCRIPT, "agent-tool"], input=json.dumps(hook), cwd=proj, env=env,
                       text=True, capture_output=True, timeout=60)
        rows = ds.waits_rows(tslug)[0][before:]
        if [(x["label"], x["dds"]) for x in rows] != [("notice", "off")]:
            fail(f"off day: expected one notice row with DDS off, got {[(x.get('label'), x.get('dds')) for x in rows]}")
        print(f"off day: no wake; recorded {json.dumps({k: rows[0][k] for k in ('label', 'seconds', 'dds')})}")
        drows = wait_rows(ds, key, wb, ds.WAITS_DAY_TAB.format(name=name), day,
                          ok=lambda d: bool(d.get("dds_off_seconds")))  # the background send again, no send by hand
        if not drows or not drows[0].get("dds_off_seconds"):
            fail("off day: the day row has no DDS-off seconds")
        print(f"day row read back: {json.dumps({k: drows[0].get(k) for k in ('day', 'waited_seconds', 'dds_on_seconds', 'dds_off_seconds')})}")
        print(ds.dds_stats_text())
        ok = True
    finally:
        watch.terminate()
        try:
            watch.wait(timeout=10)
        except subprocess.TimeoutExpired:
            watch.kill()
        trash = os.path.join(REAL_HOME, "trash")
        os.makedirs(trash, exist_ok=True)
        shutil.move(root, os.path.join(trash, os.path.basename(root)))
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
