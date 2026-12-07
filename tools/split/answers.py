#!/usr/bin/env python3
"""answers.py replay|compare (XLI-751, split tools; stdlib only): the T0 sweep replay with inert.py's mask. Exit codes:
0 ok, 1 a check failed, 3 refused, 4 cannot check.

answers.py replay --cases ANSWERS.json --base ROOT_B --head ROOT_H --work DIR [--only REGEX]
- ROOT = a plugin folder holding scripts/datastash; DIR must not exist. Cases = the records of a T0 sweep answers file
  (name, argv, launcher, stdin used; case i = the record's 0-based place in the file, kept under --only). Every
  non-empty stdin's "cwd" must be <H>/h/NNN/proj or <H>/chain/flow/proj with one recorded home base H.
- Runs base, noise (base again) and head, each the same way: ROOT copied to DIR/plugin, homes under DIR/home (flow-*
  cases share DIR/home/chain/flow, in file order; any other case DIR/home/h/<i %03d>), stdin's H (and its proj_key
  form) rewritten to DIR/home, a UserPromptSubmit's typed transcript line appended with one fixed NOW per replay.
  Env, command, timeout, snapshot, settle and the record are sweep.py's (ops trace/driver/sweep.py). Afterwards
  DIR/plugin -> DIR/<label>-plugin, DIR/home -> DIR/<label>-home, records -> DIR/answers-<label>.json. So all three
  runs see the same paths byte for byte. Then compare(base, head, noise). ROOT_B and ROOT_H are never written.
answers.py compare BASE.json HEAD.json [NOISE.json]
- inert.py's rule (ops trace/driver/inert.py): per case and field (rc, stdout, stderr, files, gone, left_behind):
  equal -> byte-identical; else when NOISE differs from BASE and the masked BASE equals the masked HEAD -> clock-only;
  also clock-only (XPM ruling 5) when BASE and HEAD are equal once relative times ("<N> <unit word> ago") are masked;
  else a real difference (printed as "answers: DIFF <case> <field>: base=<json[:400]> head=<json[:400]>"). rc 1 when
  any real difference.
Leftover processes are stopped only by PID, only those whose environ holds HOME=<a home of this run>. Nothing is
deleted."""
import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

FIELDS = ("rc", "stdout", "stderr", "files", "gone", "left_behind")
TIMEOUT = 25
HOME_RE = re.compile(r"(.*)/(?:h/\d{3}|chain/flow)/proj")
LABELS = ("base", "noise", "head")


class CannotCheck(Exception):
    """rc 4."""


class Refused(Exception):
    """rc 3."""


class Parser(argparse.ArgumentParser):
    """argparse whose usage error exits 3 (refused), never 2."""
    def error(self, message):
        print(f"answers: refused: {message}")
        sys.exit(3)


# ---- sweep.py's rules (proj_key 68, typed_line 80-86, env_for 172-177, snapshot 180-199, settle 202-233) ----
def proj_key(path):
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def typed_line(path, text, pid, now):
    """Appends sweep's typed transcript line for prompt text / prompt id pid to the transcript at path."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps({"type": "user", "promptId": pid, "message": {"role": "user", "content": text},
                            "promptSource": "typed", "origin": {"kind": "human"}, "timestamp": now}) + "\n")


def env_for(home, root):
    return {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": home, "USER": "sam", "LOGNAME": "sam", "LANG": "C.UTF-8",
            "TERM": "dumb", "TZ": "UTC", "DATASTASH_NO_NETWORK": "1", "CLAUDE_PLUGIN_ROOT": root,
            "CLAUDE_PROJECT_DIR": os.path.join(home, "proj"), "PYTHONHASHSEED": "0",
            "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
            "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9", "TMPDIR": os.path.join(home, "tmp")}


def snapshot(home):
    out = {}
    for dp, dns, fns in os.walk(home):
        for n in dns + fns:
            p = os.path.join(dp, n)
            rel = os.path.relpath(p, home)
            try:
                if os.path.islink(p):
                    out[rel] = "link:" + os.readlink(p)
                elif os.path.isdir(p):
                    out[rel] = "dir:%o" % (os.stat(p).st_mode & 0o777)
                else:
                    with open(p, "rb") as f:
                        b = f.read()
                    m = re.sub(rb"[0-9a-f]{8,}|[0-9]+", b"#", b)
                    out[rel] = ("file:%o:" % (os.stat(p).st_mode & 0o777) + hashlib.sha256(b).hexdigest()
                                + ":masked:" + hashlib.sha256(m).hexdigest()[:16])
            except OSError as e:
                out[rel] = "err:" + e.__class__.__name__
    return out


def procs_of(home):
    """PIDs (not this process) whose environ holds HOME=home exactly."""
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


def settle(home):
    """0 when no process of home is left within 3 s; else stops them by PID (SIGTERM, then SIGKILL) and returns 1."""
    for _ in range(30):
        if not procs_of(home):
            return 0
        time.sleep(0.1)
    left = procs_of(home)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for p in left:
            try:
                os.kill(p, sig)
            except OSError:
                pass
        time.sleep(1)
        left = procs_of(home)
        if not left:
            break
    return 1


# ---- cases ----
def load_records(path):
    """The records of a sweep answers file (a JSON list of objects with a str name), else CannotCheck."""
    try:
        with open(path, "rb") as f:
            recs = json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError):
        recs = None
    if not isinstance(recs, list) or not all(isinstance(r, dict) and isinstance(r.get("name"), str) for r in recs):
        raise CannotCheck(f"{path}: not a sweep answers file")
    return recs


def home_base(cases):
    """The one recorded home base H of the cases' stdins (None when no case has a stdin)."""
    found = []
    for _i, c in cases:
        if not c.get("stdin"):
            continue
        try:
            cwd = json.loads(c["stdin"]).get("cwd")
        except (ValueError, AttributeError):
            cwd = None
        m = HOME_RE.fullmatch(cwd) if isinstance(cwd, str) else None
        if not m:
            raise CannotCheck(f"cases: case {c['name']}: cwd is not <home>/h/NNN/proj or <home>/chain/flow/proj")
        if m.group(1) not in found:
            found.append(m.group(1))
    if len(found) > 1:
        raise CannotCheck(f"cases: recorded homes differ ({found[0]}, {found[1]})")
    return found[0] if found else None


def rewrite(stdin, recorded, home):
    """stdin with every recorded home base made home, then every proj_key form of it made proj_key(home)."""
    if not stdin or recorded is None:
        return stdin
    return stdin.replace(recorded, home).replace(proj_key(recorded), proj_key(home))


def home_of(top, i, c):
    if c["name"].startswith("flow-"):
        return os.path.join(top, "chain", "flow")
    return os.path.join(top, "h", "%03d" % i)


def run_case(i, c, plugin, top, recorded, now):
    """sweep.py run_case (236-276) for case c (file place i) with the plugin copy and the home base top."""
    home = home_of(top, i, c)
    proj = os.path.join(home, "proj")
    os.makedirs(proj, exist_ok=True)
    os.makedirs(os.path.join(home, "tmp"), exist_ok=True)
    stdin = rewrite(c.get("stdin"), recorded, top)
    if stdin:
        d = json.loads(stdin)
        if (isinstance(d, dict) and d.get("hook_event_name") == "UserPromptSubmit" and "prompt_id" in d
                and d.get("transcript_path")):
            typed_line(d["transcript_path"], d.get("prompt"), d["prompt_id"], now)
    before = snapshot(home)
    env = env_for(home, plugin)
    argv = list(c.get("argv") or [])
    launcher = c.get("launcher", "script")
    rec = {"name": c["name"], "argv": argv, "launcher": launcher, "stdin": stdin}
    if launcher == "cli":
        cmd = ["python3", os.path.join(plugin, "scripts", "cli", "datastash")] + argv
    elif launcher == "fixed":
        fixed = [os.path.join(dp, "datastash") for dp, _, fns in os.walk(home) if "datastash" in fns
                 and "plugins" not in dp and os.access(os.path.join(dp, "datastash"), os.X_OK)]
        if not fixed:
            rec.update(rc="no fixed launcher written", stdout="", stderr="", files={}, gone=[], left_behind=0)
            return rec
        env["DATASTASH_RUN_ROOT"] = plugin
        cmd = [sorted(fixed)[0]] + argv
    else:
        cmd = ["python3", os.path.join(plugin, "scripts", "datastash")] + argv
    try:
        p = subprocess.run(cmd, input=(stdin or "").encode(), capture_output=True, env=env, cwd=proj,
                           timeout=TIMEOUT, start_new_session=True)
        rc, so, se = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        rc, so, se = "timeout", e.stdout or b"", e.stderr or b""
    killed = settle(home)
    after = snapshot(home)
    rec.update(rc=rc, stdout=so.decode("utf-8", "replace"), stderr=se.decode("utf-8", "replace"),
               files={k: v for k, v in after.items() if before.get(k) != v},
               gone=sorted(k for k in before if k not in after), left_behind=killed)
    return rec


def run_side(label, root, cases, work, recorded, now):
    plugin, top = os.path.join(work, "plugin"), os.path.join(work, "home")
    shutil.copytree(root, plugin, symlinks=True)
    os.makedirs(top)
    recs = [run_case(i, c, plugin, top, recorded, now) for i, c in cases]
    os.rename(plugin, os.path.join(work, f"{label}-plugin"))
    os.rename(top, os.path.join(work, f"{label}-home"))
    with open(os.path.join(work, f"answers-{label}.json"), "w") as f:
        json.dump(recs, f, indent=1, sort_keys=True)
    return recs


def replay(args):
    if not os.path.isfile(args.cases):
        raise Refused(f"no such file: {args.cases}")
    for root in (args.base, args.head):
        if not os.path.isfile(os.path.join(root, "scripts", "datastash")):
            raise Refused(f"no scripts/datastash under {root}")
    if os.path.lexists(args.work):
        raise Refused(f"--work {args.work} exists")
    try:
        only = re.compile(args.only) if args.only is not None else None
    except re.error as e:
        raise Refused(f"--only is not a regex: {e}")
    cases = [(i, c) for i, c in enumerate(load_records(args.cases)) if only is None or only.search(c["name"])]
    recorded = home_base(cases)
    os.makedirs(args.work)
    print(f"answers: replay of {len(cases)} cases: base, noise (base again), head in {args.work}", flush=True)
    now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    got = {}
    for label, root in (("base", args.base), ("noise", args.base), ("head", args.head)):
        got[label] = run_side(label, root, cases, args.work, recorded, now)
    return compare(got["base"], got["head"], got["noise"])


# ---- inert.py's rule (FIELDS 10, mask 17-22, main 25-48) ----
def mask(v):
    if isinstance(v, dict):
        v = {k: (x.split(":masked:")[1] if isinstance(x, str) and ":masked:" in x else x) for k, x in v.items()}
        return json.dumps(v, sort_keys=True)
    return re.sub(r"[0-9a-f]{8,}|\d+", "#", json.dumps(v, sort_keys=True))


# XPM ruling 5 (12-07): a relative time "<count> <unit word> ago" (9 s ago, 2 min ago, 1.5 hours ago) is clock noise.
RELTIME_RE = re.compile(r"(?<![\d.])\d+(?:\.\d+)? ?[A-Za-z]{1,12} ago\b")


def reltime_mask(v):
    """json.dumps(v, sort_keys) with only the relative-time phrases masked; other digits are kept."""
    return RELTIME_RE.sub("<N ago>", json.dumps(v, sort_keys=True))


def compare(base, head, noise=None):
    """Prints the comparison of three record lists (noise may be None); rc 0 when no real difference."""
    a = {r["name"]: r for r in base}
    b = {r["name"]: r for r in head}
    n = {r["name"]: r for r in noise} if noise is not None else {}
    exact = noisy = 0
    bad = []
    if set(a) != set(b):
        bad.append(f"case lists differ: only base {sorted(set(a) - set(b))}, only head {sorted(set(b) - set(a))}")
    for k in sorted(set(a) & set(b)):
        for f in FIELDS:
            va, vb = a[k].get(f), b[k].get(f)
            if va == vb:
                exact += 1
                continue
            vn = n.get(k, {}).get(f, va)
            if (vn != va and mask(va) == mask(vb)) or reltime_mask(va) == reltime_mask(vb):
                noisy += 1
                print(f"answers: noise-only {k} {f}")
                continue
            bad.append(f"{k} {f}: base={json.dumps(va)[:400]} head={json.dumps(vb)[:400]}")
    print(f"answers: {exact} fields byte-identical; {noisy} clock-only (also differ base vs noise, equal with digits "
          f"masked); {len(bad)} real differences")
    for x in bad:
        print("answers: DIFF " + x)
    return 1 if bad else 0


def main(argv=None):
    ap = Parser(prog="answers", description="T0 sweep replay on base, noise and head; inert.py's compare.")
    sub = ap.add_subparsers(dest="mode", required=True, parser_class=Parser)
    r = sub.add_parser("replay")
    r.add_argument("--cases", required=True)
    r.add_argument("--base", required=True)
    r.add_argument("--head", required=True)
    r.add_argument("--work", required=True)
    r.add_argument("--only")
    c = sub.add_parser("compare")
    c.add_argument("files", nargs="+")
    args = ap.parse_args(argv)
    try:
        if args.mode == "replay":
            for k in ("cases", "base", "head", "work"):
                setattr(args, k, os.path.abspath(getattr(args, k)))
            return replay(args)
        if len(args.files) not in (2, 3):
            raise Refused("compare needs BASE.json HEAD.json [NOISE.json]")
        paths = [os.path.abspath(p) for p in args.files]
        for p in paths:
            if not os.path.isfile(p):
                raise Refused(f"no such file: {p}")
        recs = [load_records(p) for p in paths]
        return compare(recs[0], recs[1], recs[2] if len(recs) > 2 else None)
    except Refused as e:
        print(f"answers: refused: {e}")
        return 3
    except CannotCheck as e:
        print(f"answers: cannot check: {e}")
        return 4
    except OSError as e:
        print(f"answers: cannot check: {e.__class__.__name__}: {e}")
        return 4


if __name__ == "__main__":
    sys.exit(main())
