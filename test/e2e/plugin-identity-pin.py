#!/usr/bin/env python3
"""plugin-identity-pin.py (XLI-1059, XLI-963 slice D): the identity-pin probe. Test only, outside the unit sets (pytest
collects no file of this name); run by hand after a release, its result goes on the card.

On a RELEASED plugin (a release tag, like e2e-real.sh's E2E_TAG) in a fresh throwaway HOME, signed in as the fixed e2e
test account through datastash's selftest door (E2E_ACCOUNT, address selftest-oauth-<account>@example.invalid; the
secret only from the file E2E_SELFTEST_SECRET_FILE names; no email inbox is read; no code, key or token is printed):
  1. one simulated Claude Code session in folder A (a process whose name holds "claude", one session id; the real
     claude never runs): the SessionStart hook, a `datastash api GET` call, an outbox write (status-set, typed from
     another cwd B) and the listener start (the SessionStart listen hook, cwd B), stopped after a short while;
     later, detached and from another cwd C, the kept status write is replayed (status-send) and the outbox flushed
  2. detached cron-like calls from cwd C: `datastash api --folder A GET ...` and `DATASTASH_FOLDER=A datastash api GET ...`
  4. a detached `datastash api GET ...` with no flag, no env, from a cwd D no session ran in: refused here, exit 1,
     the "Nothing was sent" line
  3. the account's agents list, read once (after 4): exactly ONE agent for folder A; no agent named A-<digits>; none for
     B, C or D; when the release carries XLI-1057 (it sends DDS-Host), A's agent has reported_host and reported_os_user
     set (printed as set / not set only, never the values)
Every plugin call runs through test/e2e_fresh.py (no Claude Code process above it, as in the other e2e scripts), with a
clean env (env -i) whose HOME is the throwaway one; the machine's own sign-in is never read. The keychain tools are
masked in that env (stubs that fail), so the throwaway sign-in is kept in the throwaway HOME, never in the OS keychain.

Run (from the plugin repo):
  E2E_ACCOUNT=<label> E2E_SELFTEST_SECRET_FILE=<file> python3 -I test/e2e/plugin-identity-pin.py --tag vX.Y.Z
  (or E2E_TAG=vX.Y.Z). Optional: --home DIR or E2E_PIN_HOME (the throwaway HOME to use: a new or empty folder),
  E2E_PIN_LISTEN_SECONDS (how long the listener runs, default 20).
Refuses to run (exit 2, one line): the throwaway HOME would be the real home (or holds it), the selftest variables are
missing, the tag can't be found, a Claude Code process can't be left behind, or the signed-in account is not the e2e
test account. Prints PASS/FAIL per step, then "RESULT: PASS" (exit 0) or "RESULT: FAIL" (exit 1).
Cleanup: this run's own processes stop (matched by its throwaway folder), the throwaway computer signs out, and the
throwaway folder itself is moved to ~/trash; nothing outside it is moved. This run's one folder agent stays on the test
account (a typed `dds remove` is the only remove)."""
import json
import os
import pwd
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
TEST = os.path.dirname(HERE)
REPO = os.path.dirname(TEST)
FRESH = os.path.join(TEST, "e2e_fresh.py")
ORIGIN = "https://getdatastash.com"
SYS_PATH = "/usr/local/bin:/usr/bin:/bin"
LABEL_RE = r"[A-Za-z0-9._-]{1,64}"
NOTHING_SENT = "Nothing was sent."


# ------------------------------------------------------------------ the helper: runs INSIDE the throwaway HOME
def _load(script):
    """The plugin's main script as a module (as e2e-real.sh's ds_py loads it); its HOME is this process's env HOME."""
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("dsm", script)
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("dsm", loader))
    loader.exec_module(m)
    return m


def helper(argv):
    """python3 -I plugin-identity-pin.py _helper SCRIPT ACTION [ARGS]: one step done with the plugin's own functions, in
    the throwaway HOME (the env this is started with). Prints one JSON line; never a code, key or token."""
    script, action, args = argv[0], argv[1], argv[2:]
    real = pwd.getpwuid(os.getuid()).pw_dir
    if os.path.realpath(os.environ.get("HOME", "")) == os.path.realpath(real):
        print(json.dumps({"error": "real home"}))
        return 2
    m = _load(script)
    out = {}
    if action == "hold-self-update":  # this hour's self-update check counts as done: the copy under test stays
        m.ensure_dirs()
        m.write_private(os.path.join(m.STATE, "self-update.json"),
                        json.dumps({"checked_at": int(time.time()), "result": "current"}))
        out = {"ok": True}
    elif action == "signin-start":  # SID EMAIL HERE: the typed `dds sync EMAIL`, by the plugin's own function
        lines = m.email_sign_in_start(args[0], args[1], args[2])
        out = {"asked": any("Check your email" in str(x) for x in lines or [])}
    elif action == "signin-code":  # SID HERE, the code on stdin: the typed `dds sync CODE`
        code = sys.stdin.readline().strip()
        lines = m.email_sign_in_code(args[0], code, None, args[1])
        code = ""
        out = {"computer": bool(m.computer_cred()), "signed_head": any("Signed in" in str(x) for x in lines or [])}
    elif action == "account":  # EMAIL: is this sign-in the e2e test account's (the plugin's own salted digest check)
        out = {"computer": bool(m.computer_cred()), "same": m._login_email_matches(args[0]) is True}
    elif action == "workbook":  # the folder agent's workbook, as folder_workbook looks it up (in a session: its pin)
        out = {"wb": m.computer_workbook(m.ComputerCall(m.session_here(), m.this_session()["sid"]))}
    elif action == "outbox":  # FOLDER: folder A's agent slug and its kept status write's seq (local files only)
        slug = m.computer_agent(os.path.realpath(args[0]))["slug"]
        rec = m.read_json(m._outbox_path(slug), None)
        out = {"slug": slug, "seq": rec.get("seq") if isinstance(rec, dict) else None,
               "here": rec.get("here") if isinstance(rec, dict) else None}
    elif action == "agents":  # RUN: the account's agents list, read once; only this run's names, facts as yes/no
        body = m.api_json("GET", m.AGENTS_LIST_PATH, m.login_token(), timeout=30)
        rows = body.get("agents") if isinstance(body, dict) else None
        if not isinstance(rows, list):
            out = {"error": "no agents list"}
        else:
            out = {"agents": [{"name": a.get("name"), "id": str(a.get("agent_id") or ""),
                               "host": bool(a.get("reported_host")), "user": bool(a.get("reported_os_user"))}
                              for a in rows if isinstance(a, dict) and args[0] in str(a.get("name") or "")],
                   "total": len(rows)}
    elif action == "signout":  # cleanup: the throwaway computer's sign-in revoked at datastash
        m.logout_lines()
        out = {"signed_out": not m.login_present()}
    else:
        out = {"error": f"unknown action {action}"}
    print(json.dumps(out))
    return 0


# ------------------------------------------------------------------ the session driver: runs as the "claude" process
def driver(argv):
    """<work>/bin/claude-sim -I plugin-identity-pin.py _driver SPEC: one simulated Claude Code session. This process's
    name holds "claude", so every plugin call below is a call of this session (its process and the session id). Prints
    one JSON line with each call's exit code and a short tail of its output."""
    with open(argv[0]) as f:
        spec = json.load(f)
    env = dict(spec["env"])
    sid, a, b, script, py = spec["sid"], spec["a"], spec["b"], spec["script"], spec["python"]
    res = {}

    def run(name, args, cwd, extra=None, stdin=None, timeout=180):
        e = dict(env, **(extra or {}))
        try:
            p = subprocess.run([py, script] + args, cwd=cwd, env=e, input=stdin, capture_output=True, text=True,
                               timeout=timeout)
            res[name] = {"rc": p.returncode, "out": (p.stdout + p.stderr)[-600:]}
        except subprocess.TimeoutExpired:
            res[name] = {"rc": None, "out": "timed out"}

    hook = {"session_id": sid, "hook_event_name": "SessionStart", "source": "startup", "cwd": a}
    run("start", ["check"], a, {"CLAUDE_PROJECT_DIR": a}, json.dumps(hook))
    try:
        p = subprocess.run([py, "-I", spec["probe"], "_helper", script, "workbook"], cwd=a, capture_output=True,
                           text=True, timeout=120, env=dict(env, CLAUDE_PROJECT_DIR=a, CLAUDE_CODE_SESSION_ID=sid))
        wb = json.loads(p.stdout.strip().splitlines()[-1]).get("wb")
    except (subprocess.TimeoutExpired, ValueError, IndexError):
        wb = None
    res["wb"] = wb
    if wb:
        run("api", ["api", "GET", f"/api/v1/agent/timers?workbook_id={wb}"], a,
            {"CLAUDE_PROJECT_DIR": a, "CLAUDE_CODE_SESSION_ID": sid})
    status = {"doing": "identity-pin probe", "details": "one folder, one agent", "asks": []}
    run("status_set", ["status-set", "-"], b, {"CLAUDE_PROJECT_DIR": b, "CLAUDE_CODE_SESSION_ID": sid},
        json.dumps(status))
    # the listener as the SessionStart hook starts it, from a hook whose cwd and CLAUDE_PROJECT_DIR are B
    lhook = {"session_id": sid, "hook_event_name": "SessionStart", "source": "startup", "cwd": b}
    lp = subprocess.Popen([py, script, "listen"], cwd=b, env=dict(env, CLAUDE_PROJECT_DIR=b), stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    try:
        lp.stdin.write(json.dumps(lhook))
        lp.stdin.close()
    except OSError:
        pass
    try:
        rc = lp.wait(timeout=spec["listen_seconds"])
        res["listen"] = {"rc": rc, "running": False, "out": (lp.stdout.read() or "")[-600:]}
    except subprocess.TimeoutExpired:
        res["listen"] = {"rc": None, "running": True, "out": ""}
        try:
            os.killpg(lp.pid, signal.SIGTERM)
            lp.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            try:
                os.killpg(lp.pid, signal.SIGKILL)
            except OSError:
                pass
    print(json.dumps(res))
    return 0


# ------------------------------------------------------------------ the probe
class Run:
    def __init__(self):
        self.fails = 0
        self.work = None
        self.signed = False

    def say(self, text):
        print(f"[{time.strftime('%H:%M:%SZ', time.gmtime())}] {text}", flush=True)

    def check(self, ok, text):
        self.say(("PASS " if ok else "FAIL ") + text)
        if not ok:
            self.fails += 1
        return ok


def refuse(text):
    print(f"CAN'T RUN: {text}", flush=True)
    sys.exit(2)


def mask(text, email=""):
    text = re.sub(r"(?<![0-9])[0-9]{6}(?![0-9])", "<code>", text or "")
    text = re.sub(r"selftest-oauth-[A-Za-z0-9._-]*@example\.invalid", "<test email>", text)
    return text.replace(email, "<test email>") if email else text


def tail(text, n=6):
    return "\n".join("    | " + x for x in mask(text).strip().splitlines()[-n:])


def args_of(argv):
    tag, home = os.environ.get("E2E_TAG") or None, os.environ.get("E2E_PIN_HOME") or None
    it = iter(argv)
    for a in it:
        if a == "--tag":
            tag = next(it, None)
        elif a == "--home":
            home = next(it, None)
        else:
            refuse(f"unknown argument {a!r} (usage: plugin-identity-pin.py --tag vX.Y.Z [--home DIR])")
    return tag, home


def home_refusal(home):
    """Why HOME can't be the throwaway one, or None. The real home (the passwd entry's, or this run's $HOME), a folder
    that holds it, or a folder with something in it is never used."""
    reals = {os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)}
    if os.environ.get("HOME"):
        reals.add(os.path.realpath(os.environ["HOME"]))
    h = os.path.realpath(home)
    for r in reals:
        if h == r or r.startswith(h.rstrip("/") + "/"):
            return "the throwaway HOME is the real home (or a folder that holds it); this probe never runs there"
    if os.path.exists(h) and (not os.path.isdir(h) or os.listdir(h)):
        return "the throwaway HOME given is not a new or empty folder"
    return None


def selftest_code(secret_file, account):
    """The newest sign-in code of the e2e test account, from datastash's selftest door; never printed."""
    with open(secret_file) as f:
        sec = f.read().strip()
    for _ in range(40):
        r = urllib.request.Request(ORIGIN + "/api/v1/selftest/email-code", data=b"{}", method="POST", headers={
            "content-type": "application/json", "x-datastash-selftest-secret": sec,
            "x-datastash-selftest-account": account})
        try:
            with urllib.request.urlopen(r, timeout=20) as f:
                code = json.loads(f.read()).get("code")
        except Exception:  # noqa: BLE001  the door said no or did not answer: try again shortly
            code = None
        if isinstance(code, str) and code.isdigit():
            return code
        time.sleep(0.5)
    return None


def main(argv):
    tag, home_arg = args_of(argv)
    real_home = pwd.getpwuid(os.getuid()).pw_dir
    if home_arg is not None:
        why = home_refusal(home_arg)
        if why:
            refuse(why)
    account = os.environ.get("E2E_ACCOUNT", "").strip()
    secret_file = os.environ.get("E2E_SELFTEST_SECRET_FILE", "").strip()
    if not account or not secret_file:
        refuse("the selftest variables are missing (set E2E_ACCOUNT and E2E_SELFTEST_SECRET_FILE)")
    if not re.fullmatch(LABEL_RE, account):
        refuse("E2E_ACCOUNT is not a selftest label")
    if not os.access(secret_file, os.R_OK):
        refuse("the selftest secret file is not readable")
    email = f"selftest-oauth-{account}@example.invalid"
    if not tag:
        refuse("no release tag (--tag vX.Y.Z or E2E_TAG)")
    if subprocess.run([sys.executable, "-I", FRESH, "true"]).returncode != 0:
        refuse("the plugin calls can't be run without a Claude Code process above them")
    if shutil.which("git") is None or shutil.which("tar") is None:
        refuse("git or tar missing")
    commit = ["git", "-C", REPO, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}"]
    if subprocess.run(commit, capture_output=True).returncode != 0:
        remote = (subprocess.run(["git", "-C", REPO, "remote"], capture_output=True, text=True).stdout.split()
                  or [""])[0]
        if remote:
            subprocess.run(["git", "-C", REPO, "fetch", "-q", "--tags", remote], capture_output=True)
        if subprocess.run(commit, capture_output=True).returncode != 0:
            refuse(f"no release tag {tag}")

    r = Run()
    if home_arg is not None:
        os.makedirs(home_arg, exist_ok=True)
        r.work = os.path.realpath(home_arg)
    else:
        r.work = tempfile.mkdtemp(prefix="ds-pin-")
    why = home_refusal(r.work) if home_arg is None else None
    if why:
        refuse(why)
    try:
        return probe(r, tag, account, secret_file, email, real_home)
    finally:
        cleanup(r, real_home)


def probe(r, tag, account, secret_file, email, real_home):
    work = r.work
    home = os.path.join(work, "home")
    rel = os.path.join(work, "release")
    binp = os.path.join(work, "bin")
    for d in (home, rel, binp):
        os.makedirs(d, exist_ok=True)
    arch = subprocess.Popen(["git", "-C", REPO, "archive", tag, "plugins/datastash"], stdout=subprocess.PIPE)
    untar = subprocess.run(["tar", "-x", "-C", rel], stdin=arch.stdout)
    arch.stdout.close()
    if arch.wait() != 0 or untar.returncode != 0:
        refuse(f"the plugin of {tag} could not be unpacked")
    pdir = os.path.join(rel, "plugins", "datastash")
    script = os.path.join(pdir, "scripts", "datastash")
    try:
        with open(os.path.join(pdir, ".claude-plugin", "plugin.json")) as f:
            version = json.load(f).get("version")
    except (OSError, ValueError):
        version = "unknown"
    host_facts = False
    for root, _dirs, files in os.walk(os.path.join(pdir, "scripts")):
        for fn in files:
            try:
                with open(os.path.join(root, fn), errors="replace") as f:
                    if "DDS-Host" in f.read():
                        host_facts = True
            except OSError:
                pass
    # the keychain tools are masked: the throwaway sign-in stays in the throwaway HOME, never in the OS keychain
    for tool in ("security", "secret-tool"):
        p = os.path.join(binp, tool)
        with open(p, "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(p, 0o700)
    sim = os.path.join(binp, "claude-sim")
    os.symlink(sys.executable, sim)
    rid = time.strftime("%m%d%H%M%S", time.gmtime()) + str(os.getpid() % 1000)
    folders = {k: os.path.join(home, "code", f"ip{k.lower()}{rid}") for k in "ABCD"}
    base = {k: os.path.basename(v) for k, v in folders.items()}
    py = sys.executable
    env = {"PATH": binp + ":" + SYS_PATH, "HOME": home, "USER": "person", "LOGNAME": "person", "LANG": "C.UTF-8",
           "DATASTASH_DEVICE_NAME": f"pinprobe{rid}"}
    for d in folders.values():
        os.makedirs(d)
        subprocess.run(["git", "init", "-q", d], env=env, capture_output=True)
    for k, v in folders.items():
        folders[k] = os.path.realpath(v)
    a, b, c, d = folders["A"], folders["B"], folders["C"], folders["D"]
    r.say(f"plugin {version} ({tag}), host facts in this release (XLI-1057): {'yes' if host_facts else 'no'}")
    r.say(f"run {rid}: throwaway HOME under {work}; folder A {base['A']}, other cwds {base['B']}, {base['C']}, {base['D']}")
    r.env, r.script, r.py = env, script, py

    def fresh(args, cwd, extra=None, stdin=None, timeout=240):
        """A detached call: e2e_fresh.py (no Claude Code above), a clean env with the throwaway HOME."""
        e = dict(env, **(extra or {}))
        cmd = [py, "-I", FRESH, "env", "-i"] + [f"{k}={v}" for k, v in e.items()] + args
        try:
            p = subprocess.run(cmd, cwd=cwd, input=stdin, capture_output=True, text=True, timeout=timeout)
            return p.returncode, p.stdout + p.stderr
        except subprocess.TimeoutExpired:
            return None, "timed out"

    def helper_call(action, *hargs, cwd=None, extra=None, stdin=None):
        rc, out = fresh([py, "-I", os.path.abspath(__file__), "_helper", script, action] + list(hargs), cwd or work,
                        extra, stdin)
        try:
            return json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"error": f"helper {action} rc {rc}", "out": out[-400:]}

    r.helper_call = helper_call
    helper_call("hold-self-update")

    # sign in: the typed `dds sync EMAIL`, the code from the selftest door, the typed `dds sync CODE` (folder A)
    ssid = str(uuid.uuid4())
    got = helper_call("signin-start", ssid, email, a, cwd=a)
    if not got.get("asked"):
        r.check(False, "sign-in: datastash asked for no code" + ("\n" + tail(json.dumps(got)) if got else ""))
        r.say("RESULT: FAIL (not signed in)")
        return 1
    code = selftest_code(secret_file, account)
    if not code:
        r.check(False, "sign-in: the selftest door gave no code")
        r.say("RESULT: FAIL (not signed in)")
        return 1
    got = helper_call("signin-code", ssid, a, cwd=a, stdin=code + "\n")
    code = None
    r.signed = bool(got.get("computer"))
    if not r.signed:
        r.check(False, "sign-in: the code did not sign this throwaway computer in")
        r.say("RESULT: FAIL (not signed in)")
        return 1
    acct = helper_call("account", email)
    if not acct.get("same"):
        refuse("the signed-in account is not the e2e test account")
    r.check(True, "signed in as the e2e test account (the computer sign-in, throwaway HOME)")

    # 1. one session in folder A
    sid = str(uuid.uuid4())
    spec = {"sid": sid, "a": a, "b": b, "script": script, "python": py, "probe": os.path.abspath(__file__),
            "env": env, "listen_seconds": int(os.environ.get("E2E_PIN_LISTEN_SECONDS") or 20)}
    spec_path = os.path.join(work, "session.json")
    with open(spec_path, "w") as f:
        json.dump(spec, f)
    rc, out = fresh([sim, "-I", os.path.abspath(__file__), "_driver", spec_path], work, timeout=900)
    try:
        s = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        s = {}
        r.say("the session driver gave no answer:\n" + tail(out))
    st = s.get("start") or {}
    r.check(st.get("rc") == 0, f"1. session start hook in A (exit {st.get('rc')})") or r.say(tail(st.get("out", "")))
    wb = s.get("wb")
    r.check(bool(wb), "1. the folder agent's workbook, looked up in the session")
    ap = s.get("api") or {}
    r.check(ap.get("rc") == 0, f"1. datastash api GET in the session, cwd A (exit {ap.get('rc')})") \
        or r.say(tail(ap.get("out", "")))
    ss = s.get("status_set") or {}
    r.check(ss.get("rc") == 0 and "status saved" in ss.get("out", ""),
            f"1. outbox write (status-set) in the session, cwd B (exit {ss.get('rc')})") or r.say(tail(ss.get("out", "")))
    ls = s.get("listen") or {}
    r.check(ls.get("running") or ls.get("rc") == 2,
            "1. the listener started in the session, hook cwd B ("
            + ("still listening when stopped" if ls.get("running") else f"ended with exit {ls.get('rc')}") + ")") \
        or r.say(tail(ls.get("out", "")))
    ob = helper_call("outbox", a, cwd=c)
    r.check(bool(ob.get("slug")) and ob.get("here") == a,
            "1. the kept status write is folder A's agent's (its record's folder is A)")
    if ob.get("slug") and ob.get("seq") is not None:
        rc1, out1 = fresh([py, script, "status-send", ob["slug"], str(ob["seq"])], c)
        r.check(rc1 == 0, f"1. the kept status write replayed later, detached, cwd C (exit {rc1})") or r.say(tail(out1))
    else:
        r.check(False, "1. no kept status write to replay")
    if ob.get("slug"):
        rc1, out1 = fresh([py, script, "outbox-send", ob["slug"]], c)
        r.check(rc1 == 0, f"1. the outbox flushed later, detached, cwd C (exit {rc1})") or r.say(tail(out1))

    # 2. detached cron-like calls from cwd C
    path = f"/api/v1/agent/timers?workbook_id={wb}"
    if wb:
        rc2, out2 = fresh([py, script, "api", "--folder", a, "GET", path], c)
        r.check(rc2 == 0, f"2. detached api --folder A, cwd C (exit {rc2})") or r.say(tail(out2))
        rc2, out2 = fresh([py, script, "api", "GET", path], c, {"DATASTASH_FOLDER": a})
        r.check(rc2 == 0, f"2. detached api with DATASTASH_FOLDER=A, cwd C (exit {rc2})") or r.say(tail(out2))
    else:
        r.check(False, "2. no workbook to call with (step 1 found none)")

    # 4. detached, no flag, no env, a cwd no datastash session ran in: refused here, nothing sent
    rc4, out4 = fresh([py, script, "api", "GET", path if wb else "/api/v1/agent/timers"], d)
    r.check(rc4 == 1 and NOTHING_SENT in out4,
            f"4. detached api with no flag, no env, unknown cwd D: refused here (exit {rc4}), \"{NOTHING_SENT}\"") \
        or r.say(tail(out4))

    # 3. the account's agents list, read once
    lst = helper_call("agents", rid, cwd=c)
    rows = lst.get("agents")
    if not isinstance(rows, list):
        r.check(False, "3. the account's agents list could not be read")
    else:
        def names_for(k):
            bn = base[k].lower()
            return [x for x in rows if isinstance(x.get("name"), str)
                    and re.match(rf"^{re.escape(bn)}(\s|·|$)", x["name"].strip().lower())]
        mine = names_for("A")
        ids = sorted({x["id"] for x in mine})
        r.say(f"3. agents of this run on the account: {', '.join(sorted(str(x['name']) for x in rows)) or 'none'}")
        r.check(len(ids) == 1, f"3. exactly one agent_id for folder A ({len(ids)} found)")
        twins = [x["name"] for x in rows if isinstance(x.get("name"), str)
                 and re.match(rf"^{re.escape(base['A'].lower())}-[0-9]+(\s|·|$)", x["name"].strip().lower())]
        r.check(not twins, "3. no agent named A-<digits>" + (f" (found {', '.join(twins)})" if twins else ""))
        others = [x["name"] for k in "BCD" for x in names_for(k)]
        r.check(not others, "3. no agent for the other cwds B, C or D (step 4 sent nothing)"
                + (f" (found {', '.join(others)})" if others else ""))
        if host_facts:
            one = mine[0] if len(ids) == 1 else None
            hs = "set" if one and one.get("host") else "not set"
            us = "set" if one and one.get("user") else "not set"
            r.check(bool(one and one.get("host") and one.get("user")),
                    f"3. A's agent: reported_host {hs}, reported_os_user {us}")
        else:
            r.say(f"3. reported_host / reported_os_user not checked: {tag} does not carry XLI-1057")
    if r.fails:
        r.say(f"RESULT: FAIL ({r.fails})")
        return 1
    r.say("RESULT: PASS")
    return 0


def cleanup(r, real_home):
    """This run's own processes stop, the throwaway computer signs out, the throwaway folder goes to ~/trash."""
    if not r.work or not os.path.isdir(r.work):
        return
    if r.signed and getattr(r, "helper_call", None):
        got = r.helper_call("signout")
        r.say("cleanup: the throwaway computer " + ("signed out" if got.get("signed_out") else "did not say it signed out"))
    subprocess.run(["pkill", "-f", re.escape(r.work + "/")], capture_output=True)
    time.sleep(1)
    subprocess.run(["pkill", "-9", "-f", re.escape(r.work + "/")], capture_output=True)
    trash = os.path.join(real_home, "trash")
    try:
        os.makedirs(trash, exist_ok=True)
        shutil.move(r.work, os.path.join(trash, os.path.basename(r.work.rstrip("/"))))
    except OSError:
        r.say(f"cleanup: the throwaway folder stays at {r.work}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["_helper"]:
        sys.exit(helper(sys.argv[2:]))
    if sys.argv[1:2] == ["_driver"]:
        sys.exit(driver(sys.argv[2:]))
    sys.exit(main(sys.argv[1:]))
