#!/usr/bin/env bash
# hooktime.sh (XLI-751, split tools; stdlib python inside): the 5% line of module map v7 (owner item 8).
#   bash tools/split/hooktime.sh --base MAIN_B --head MAIN_H [--runs N] [--warm W] [--hooks LIST]
#   bash tools/split/hooktime.sh --stats    (one number per line on stdin: "median <m> p90 <p> mad <d>")
# Times the plugin's hooks on two copies of the script with sweep.py's fixed hook inputs (no network, no live account):
# per hook W warm-up pairs then N timed pairs, base then head on even pairs and head then base on odd ones, each side
# and hook in its own fresh HOME. The gate hook `prompt` is OVER when median head > 1.05 x median base (strict, unrounded);
# the others are report only. Defaults: N 20, W 3, LIST prompt,check,agent-tool,token.
# Exit codes: 0 within the line, 1 SLOW, 3 refused, 4 cannot check (an exit-code mismatch or change, a 30 s timeout, or
# prompt's MAD over 5% of its median on either side). A child's stdout/stderr is never printed. Leftover processes in
# this run's homes are stopped by PID only (SIGTERM, then SIGKILL). Temp homes stay in the system temp folder.
set -u
HOOKTIME_PY=$(cat <<'PYEOF'
import json, math, os, signal, statistics, subprocess, sys, tempfile, time

HOOKS = ("prompt", "check", "agent-tool", "token")
SID = "0b0e0f00-0000-4000-8000-000000000001"
PROMPT_ID = "00000000-0000-4000-8000-0000000000b1"
TIMEOUT = 30
NOW = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())


class Stop(Exception):
    def __init__(self, rc, msg):
        super().__init__(msg)
        self.rc = rc


def stats(xs):
    """(median, p90 by nearest rank, MAD = median of |x - median|)."""
    m = statistics.median(xs)
    s = sorted(xs)
    return m, s[-(-9 * len(s) // 10) - 1], statistics.median([abs(x - m) for x in xs])


def proj_key(path):
    return "".join(c if c.isascii() and c.isalnum() else "-" for c in path)


def hook_input(home, ev, **kw):
    proj = os.path.join(home, "proj")
    d = {"session_id": SID, "transcript_path": os.path.join(home, ".claude", "projects", proj_key(proj), SID + ".jsonl"),
         "cwd": proj, "hook_event_name": ev}
    d.update(kw)
    return d


def make_home(hook):
    """A fresh home with proj/ and tmp/; returns (home, argv, stdin bytes)."""
    home = os.path.abspath(tempfile.mkdtemp(prefix="hooktime-"))
    os.makedirs(os.path.join(home, "proj"))
    os.makedirs(os.path.join(home, "tmp"))
    if hook == "prompt":
        d = hook_input(home, "UserPromptSubmit", prompt="hello", prompt_id=PROMPT_ID)
        os.makedirs(os.path.dirname(d["transcript_path"]), exist_ok=True)
        with open(d["transcript_path"], "a") as f:
            f.write(json.dumps({"type": "user", "promptId": PROMPT_ID, "message": {"role": "user", "content": "hello"},
                                "promptSource": "typed", "origin": {"kind": "human"}, "timestamp": NOW}) + "\n")
        return home, ["prompt"], json.dumps(d).encode()
    if hook == "check":
        return home, ["check"], json.dumps(hook_input(home, "SessionStart", source="startup")).encode()
    if hook == "agent-tool":
        d = hook_input(home, "PreToolUse", tool_name="Bash", tool_input={"command": "ls"}, tool_use_id="t1")
        return home, ["agent-tool"], json.dumps(d).encode()
    return home, ["token", "--header"], b""


def env_for(home, main):
    px = "http://127.0.0.1:9"
    return {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": home, "USER": "sam", "LOGNAME": "sam", "LANG": "C.UTF-8",
            "TERM": "dumb", "TZ": "UTC", "DATASTASH_NO_NETWORK": "1",
            "CLAUDE_PLUGIN_ROOT": os.path.dirname(os.path.dirname(main)),
            "CLAUDE_PROJECT_DIR": os.path.join(home, "proj"), "PYTHONHASHSEED": "0", "http_proxy": px,
            "https_proxy": px, "HTTP_PROXY": px, "HTTPS_PROXY": px, "TMPDIR": os.path.join(home, "tmp"),
            "PYTHONPYCACHEPREFIX": os.path.join(home, "pycache")}


def procs_of(home):
    mine, me = [], os.getpid()
    key = ("HOME=" + home).encode()
    for d in os.listdir("/proc"):
        if not d.isdigit() or int(d) == me:
            continue
        try:
            with open(f"/proc/{d}/environ", "rb") as f:
                if key in f.read().split(b"\0"):
                    mine.append(int(d))
        except OSError:
            pass
    return mine


def stop_left(homes):
    """Stops the processes left in this run's homes, by PID (SIGTERM, then SIGKILL); returns how many there were."""
    left = [p for h in homes for p in procs_of(h)]
    k = len(left)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for p in left:
            try:
                os.kill(p, sig)
            except OSError:
                pass
        if not left:
            break
        time.sleep(0.5)
        left = [p for h in homes for p in procs_of(h)]
    return k


def run_one(side, main, hook, home, argv, stdin):
    """(exit code, ms) of one hook run."""
    t0 = time.perf_counter_ns()
    try:
        p = subprocess.run(["python3", main] + argv, input=stdin, capture_output=True, env=env_for(home, main),
                           cwd=os.path.join(home, "proj"), timeout=TIMEOUT, start_new_session=True)
    except subprocess.TimeoutExpired:
        raise Stop(4, f"{hook} timed out on {side} ({TIMEOUT} s)")
    return p.returncode, (time.perf_counter_ns() - t0) / 1e6


def time_hook(hook, mains, runs, warm, homes):
    """{side: [ms of each timed run]} for one hook."""
    setup = {side: make_home(hook) for side in ("base", "head")}
    homes.extend(setup[s][0] for s in ("base", "head"))
    first, got = {}, {"base": [], "head": []}
    for i in range(warm + runs):
        order = ("base", "head") if i % 2 == 0 else ("head", "base")
        rcs = {}
        for side in order:
            home, argv, stdin = setup[side]
            rcs[side], ms = run_one(side, mains[side], hook, home, argv, stdin)
            if i >= warm:
                got[side].append(ms)
        if i == 0:
            if rcs["base"] != rcs["head"]:
                raise Stop(4, f"{hook} exits {rcs['base']} on base, {rcs['head']} on head")
            first = dict(rcs)
        for side in ("base", "head"):
            if rcs[side] != first[side]:
                raise Stop(4, f"{hook} exit changed on {side}: {first[side]} then {rcs[side]}")
    return got


def parse(argv):
    opts = {"--base": None, "--head": None, "--runs": "20", "--warm": "3", "--hooks": ",".join(HOOKS)}
    if argv == ["--stats"]:
        return None
    if len(argv) % 2:
        raise Stop(3, "usage: --base MAIN_B --head MAIN_H [--runs N] [--warm W] [--hooks LIST] | --stats")
    for k, v in zip(argv[::2], argv[1::2]):
        if k not in opts:
            raise Stop(3, f"unknown option {k}")
        opts[k] = v
    if opts["--base"] is None or opts["--head"] is None:
        raise Stop(3, "--base and --head are required")
    try:
        runs, warm = int(opts["--runs"]), int(opts["--warm"])
    except ValueError:
        raise Stop(3, "--runs and --warm must be whole numbers")
    if runs < 5:
        raise Stop(3, "--runs must be at least 5")
    if warm < 0:
        raise Stop(3, "--warm must be 0 or more")
    hooks = opts["--hooks"].split(",")
    if not all(h in HOOKS for h in hooks) or len(set(hooks)) != len(hooks):
        raise Stop(3, "--hooks must be a comma list from " + ",".join(HOOKS))
    if "prompt" not in hooks:
        raise Stop(3, "--hooks must include prompt (the gate hook)")
    mains = {}
    for side in ("base", "head"):
        p = os.path.abspath(opts["--" + side])
        if not os.path.isfile(p):
            raise Stop(3, f"no such file: {p}")
        mains[side] = p
    return mains, runs, warm, hooks


def main(argv):
    try:
        got = parse(argv)
    except Stop as e:
        print(f"hooktime: refused: {e}")
        return e.rc
    if got is None:
        try:
            xs = [float(x) for x in sys.stdin.read().splitlines() if x.strip()]
            if not xs or not all(math.isfinite(x) for x in xs):
                raise ValueError
        except ValueError:
            print("hooktime: refused: --stats needs numbers, one per line")
            return 3
        print("median %.1f p90 %.1f mad %.1f" % stats(xs))
        return 0
    mains, runs, warm, hooks = got
    homes, times = [], {}
    try:
        try:
            for hook in hooks:
                times[hook] = time_hook(hook, mains, runs, warm, homes)
        finally:
            k = stop_left(homes)
        res = {h: {s: stats(times[h][s]) for s in ("base", "head")} for h in hooks}
        for side in ("base", "head"):
            m, _p, d = res["prompt"][side]
            if d > 0.05 * m:
                raise Stop(4, "prompt too noisy: MAD %.1f ms is over 5%% of the median %.1f ms on %s; rerun on an idle "
                           "box" % (d, m, side))
    except Stop as e:
        print(f"hooktime: cannot check: {e}")
        if k:
            print(f"hooktime: note: {k} leftover processes stopped")
        return e.rc
    over = False
    for h in hooks:
        (bm, bp, bd), (hm, hp, hd) = res[h]["base"], res[h]["head"]
        slow = hm > 1.05 * bm
        pct = 100 * (hm - bm) / bm
        line = ("hooktime: %s: base median %.1f ms (p90 %.1f, MAD %.1f), head median %.1f ms (p90 %.1f, MAD %.1f), "
                "%+.1f%% %s" % (h, bm, bp, bd, hm, hp, hd, pct, "over the 5% line" if slow else "within the 5% line"))
        if h == "prompt":
            over, gate = slow, pct
        else:
            line += " (report only)"
        print(line)
    if k:
        print(f"hooktime: note: {k} leftover processes stopped")
    if over:
        print("hooktime: SLOW: prompt median %+.1f%% over the 5%% line" % gate)
        return 1
    print(f"hooktime: ok: prompt within the 5% line ({runs} runs each side)")
    return 0


sys.exit(main(sys.argv[1:]))
PYEOF
)
exec python3 -I -c "$HOOKTIME_PY" "$@"
