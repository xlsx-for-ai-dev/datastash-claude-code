#!/usr/bin/env python3
"""setup_matrix.py: the parts of test/setup-matrix.sh (XLI-529, the setup test list) that decide something, kept here so
test/test_setup_matrix.py can test them without a live run.

  rows                         the rows, one per line: name<TAB>lane<TAB>needs<TAB>title
  state ROW                    the row's own research section 4 state (a FAIL names it when nothing clearer shows)
  classify DEFAULT             stdin: what the row saw; prints a research section 4 state number
  mask                         stdin to stdout, every line masked (emails, codes, keys, tokens)
  snap ROOT                    "path<TAB>lines" for every session transcript (*.jsonl) under ROOT (a HOME's
                               .claude/projects): the point a typed line is judged from
  judge ROOT                   env SM_SNAP (a snap), SM_LINE (the typed line), SM_ANSWER (a regex, may be empty):
                               how the session took the line, from its transcript only (see judge_lines); prints
                               "verdict=plugin|model|pending", "done=0|1", "answered=0|1". No transcript text is printed.
  woke ROOT                    env SM_SNAP: how many session transcripts under ROOT show a new turn since the snap
  scan PATH...                 exit 1 when a secret or a secret-shaped text is in any file under PATH; stdin: exact
                               values (one per line, by pipe only, never a file). Prints "<file>:<line>: <kind>" only.
  leftovers SINCE PATH...      every file under PATH changed at or after epoch SINCE, one per line (what a run left)
  new-home ROOT RUN NAME       make a throwaway HOME ROOT/NAME carrying this run's marker; prints its path
  remove-home ROOT RUN PATH    remove a throwaway HOME, only when it lies inside ROOT and carries RUN's marker
  label STAMP LANE N           a lane account's selftest label "sm-<STAMP>-<LANE><N>"
  owned LEDGER made|deleted LABEL / mine LABEL / left
                               the ledger of accounts this runner made (it deletes only those)
  report RESULTS OUT STAMP SECONDS [ROW...]
                               the table (stdout and OUT)
Run with python3 -I. Never prints a secret, a code, an email or transcript text.
"""
import fcntl
import io
import json
import os
import re
import shutil
import sys
import time

# ---------------------------------------------------------------- the rows
# name, lane, needs, title, target, state (research s.4). Lanes run side by side, each on its own throwaway account;
# the rows of a lane run in this order. The titles of b and k and the target of q are the card's own words (its
# dod-check reads them here), and so is SCAN_TITLE.
ROWS = [
    ("new-computer", "a", "linux", "a. New computer (fresh Linux user)", "2 typed lines; a working agent <= 30 s", "16"),
    ("home-folder", "a", "linux", "c. Home folder",
     "0 extra lines on a signed-in computer; a working agent labelled with the OS user name <= 30 s", "4"),
    ("main-view", "a", "linux", "d. Main-view folder",
     "the session that typed dds main is main; any other session in that folder is the folder's working agent; "
     "0 extra lines", "6"),
    ("many-sessions", "a", "linux", "e. Many sessions in one folder",
     "one agent; a message wakes exactly one session; no session reads another agent's inbox", "23"),
    ("subfolders-worktrees", "a", "linux", "f. Subfolders and worktrees",
     "a git subfolder and a worktree are the repo root's agent; a non-git subfolder is its own agent; 0 lines", "23"),
    ("private-agent", "a", "linux", "m. Private agents",
     "the typed private line sets the flag; the agent works; another agent cannot see it", "27"),
    ("rename", "a", "linux", "n. A rename",
     "a folder rename gives a new agent and the old one shows idle; dds name NEW changes only the label", "26"),
    ("second-computer-same-folder", "b", "linux",
     "b. second computer, same folder name: two agents labelled by computer, no -2",
     "2 lines each; two agents labelled by computer (\"work · A\", \"work · B\"); no -2; neither stranded", "3"),
    ("second-signin", "b", "linux", "g. Second sign-in on a signed-in computer (the 12-01 three sign-ins)",
     "no change, \"already signed in\", no new code; one credential, one agent; no other inbox read", "2"),
    ("restart-mid-signin", "b", "linux", "j. Restart mid sign-in",
     "the code from before the restart finishes it in the new session; 2 lines total; <= 30 s", "16"),
    ("connector-and-command", "b", "linux", "o. Connector and command on the same credential",
     "both act as the same folder agent; the connector never reads another agent's inbox", "8"),
    ("reinstall", "b", "linux", "h. Reinstall (plugin removed and added)",
     "0 lines; the same credential, the same agents, the inbox intact", "5"),
    ("update-mid-session", "c", "linux",
     "k. update mid-session: the dds command still resolves in the running session",
     "identity unaffected across versions; the plugin's command still runs (as dds and as datastash) in the session "
     "that was open when the update landed", "9"),
    ("fleet-key", "c", "linux", "l. Headless with a fleet key",
     "0 lines; a working agent <= 30 s in a project folder, in the home folder, and over a stale or refused credential",
     "30"),
    ("migration", "c", "linux", "q. Migration (adopt dry run on a fleet-shaped copy)",
     "migration dry run maps every agent and changes nothing; then the switch keeps every inbox", "2"),
    ("expired-credential", "c", "linux", "p. Expired or revoked credential",
     "2 lines; the same agents, their inboxes intact", "30"),
    ("x530-first-start", "d", "linux", "530.1 First start asks; the two-line sign-in",
     "the first session start shows the not-signed-in line; the bare email, then the code: 2 typed lines; a row "
     "written and read back", "28"),
    ("x530-not-now", "d", "linux", "530.3 \"not now\" ends the ask for that session",
     "the plugin answers \"OK, not now\"; a bare email typed after it is not a sign-in", "14"),
    ("x530-signin-again", "d", "linux", "530.2 The same sign-in again changes nothing",
     "\"Already signed in ... Nothing changed.\"; no new code; the agent still works", "2"),
    ("both-forms", "d", "linux", "s. Every typed command as dds X and as datastash X",
     "each typed command gives the same result typed as dds ... and as datastash ... (sync EMAIL, sync CODE, install, "
     "status, main, name, remove, uninstall; and the command in the session's shell)", "10"),
    ("uninstall", "d", "linux", "i1. Uninstall (dds uninstall)",
     "dds uninstall + yes: everything gone as ruled; no sign-in left", "12"),
    ("reinstall-new-account", "d", "linux", "i2. After the uninstall: reinstall is 2 lines and a new account works",
     "2 typed lines make a new account and a working agent (open owner decision: should the emailed code create an "
     "account)", "12"),
    ("x530-uninstall-clean", "d", "linux", "530.4 The uninstall leaves nothing",
     "the plugin's own word (its login check and doctor, in the row's temp HOME) says no sign-in is left on this computer; the uninstall says everything is deleted", "12"),
    ("fresh-mac", "m", "mac", "r1. Fresh Mac user", "2 lines, a working agent <= 30 s", "28"),
    ("laptop-sleep", "m", "mac", "r2. Laptop sleep / network change", "0 lines; the agent works on wake <= 60 s", "30"),
]
ROW_NAMES = [r[0] for r in ROWS]
ROW_STATE = {r[0]: r[5] for r in ROWS}
RESULTS = ("PASS", "FAIL", "NOT RUN", "BLOCKED-ON-OWNER")
SCAN_TITLE = "no secret in any output"  # the run's last check: every file the run leaves is scanned

# ---------------------------------------------------------------- the mask and the secret shapes
SECRET_SHAPES = [
    ("plugin token", re.compile(r"\bds(?:at|rt|ak|fk|mk|pk)_[A-Za-z0-9_\-]{8,}")),
    ("agent key", re.compile(r"\bldgr_[a-z]{1,8}_[A-Za-z0-9_\-]{8,}")),
    ("claude token", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{8,}")),
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}\b")),
    ("code", re.compile(r"(?<![\w.:/#,\-])\d{6}(?![\w:/\-]|[.,]\d)")),
]
_MASK_AS = {"plugin token": "<secret>", "agent key": "<secret>", "claude token": "<secret>", "bearer": "Bearer <secret>",
            "email": "<email>", "code": "<code>"}
# addresses that belong to nobody: the plugin's own example lines and the commit trailer
_EMAIL_OK = re.compile(r"(?i)^(you@email\.com|you@example\.com|[a-z0-9._\-]+@example\.(?:com|org)|noreply@anthropic\.com)$")


def mask_line(line):
    for kind, rx in SECRET_SHAPES:
        if kind == "email":
            line = rx.sub(lambda m: m.group(0) if _EMAIL_OK.match(m.group(0)) else "<email>", line)
        else:
            line = rx.sub(_MASK_AS[kind], line)
    return line


def find_secrets(text, exact=()):
    """[(line number, kind)]: every line holding a secret shape or one of the exact values (never returned)."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for kind, rx in SECRET_SHAPES:
            hit = [m for m in rx.finditer(line) if not (kind == "email" and _EMAIL_OK.match(m.group(0)))]
            if hit:
                out.append((n, kind))
                break
        else:
            if any(v and v in line for v in exact):
                out.append((n, "exact value"))
    return out


def _files(paths):
    for p in paths:
        if os.path.isdir(p) and not os.path.islink(p):
            for root, _dirs, names in os.walk(p):
                for x in names:
                    yield os.path.join(root, x)
        elif os.path.isfile(p):
            yield p


def scan(paths, exact):
    """[(file, line, kind)] for every secret found in every file under paths."""
    exact = [v for v in exact if len(v) >= 12]
    found = []
    for fp in _files(paths):
        try:
            with open(fp, "rb") as f:
                text = f.read().decode("utf-8", "replace")
        except OSError:
            continue
        found += [(fp, n, kind) for n, kind in find_secrets(text, exact)]
    return found


def leftovers(since, paths):
    out = []
    for fp in _files(paths):
        try:
            if os.lstat(fp).st_mtime >= since:
                out.append(fp)
        except OSError:
            pass
    return sorted(out)


# ---------------------------------------------------------------- broken states (research section 4)
_STATE_SIGNS = [
    (r"agent_bound|tied to another session|bound to another", "18"),
    (r"this session can't become|is the person's .?datastash main|main session", "6"),
    (r"another sign-in made that agent", "7"),
    (r"agent_not_found|not found on this login", "2"),
    (r"has_key|key is live on another computer", "21"),
    (r"sync_needed", "30"),
    (r"setup lock", "25"),
    (r"person_approval_needed|/confirm|page is gone", "29"),
    (r"no agent is linked to this folder", "4"),
]


def classify(text, default):
    for rx, state in _STATE_SIGNS:
        if re.search(rx, text or "", re.I):
            if state == "4" and default not in ("4", "5"):
                continue
            return state
    return default or "?"


# ---------------------------------------------------------------- how a session took a typed line (transcript only)
# The plugin's own handling of a typed line shows in the session's transcript as one of: its prompt hook's own message
# to the person (hook_system_message from UserPromptSubmit), the line answered by the hook itself ("UserPromptSubmit
# operation blocked by hook"), or the hook's own-steps note added before the model reads the line. Everything that comes
# after that note in the same turn (the model's one-line reply, its calls to the plugin's tools, the plugin's later
# hooks) is the plugin's handling too. A line went to the model only when the model answered it and none of those came.
PLUGIN_NOTE = re.compile(r"datastash note \((?:[^)]*the plugin's own[^)]*|datastash main;[^)]*|a person-only step[^)]*)\)")
BLOCKED = "operation blocked by hook"


def _text(c):
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(_text(x.get("text", x.get("content", ""))) if isinstance(x, dict) else _text(x) for x in c)
    return ""


def _entries(lines):
    for raw in lines:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if isinstance(d, dict):
            yield d


def _prompt(d):
    """The text of a person's prompt entry (a typed line or an injected one), else None."""
    if d.get("type") != "user" or d.get("isMeta"):
        return None
    c = (d.get("message") or {}).get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list) and c and all(isinstance(x, dict) and x.get("type") == "text" for x in c):
        t = _text(c)
        return None if t.startswith("[Request interrupted") else t
    return None


def judge_lines(lines, typed, answer=""):
    """How a session took TYPED, from the transcript entries written after the line was typed.
    verdict: "plugin" (the plugin's own handling, above), "model" (the model answered it and the plugin did not take it),
    "pending" (neither yet: a hook still running is never the model). done: the turn is over. answered: one of the
    plugin's own messages in that turn matches ANSWER."""
    rx = re.compile(answer) if answer else None
    typed = typed.strip()
    started = False  # the typed line's own entry was seen (a line the hook answered itself has none)
    plugin = model = done = answered = False
    for d in _entries(lines):
        t, sub = d.get("type"), d.get("subtype")
        if t == "system" and BLOCKED in str(d.get("content", "")):
            if started:
                done = True
                break  # a later line the hook answered itself: not this line's turn
            # a line the prompt hook answers itself is never recorded as a prompt: this is the typed line's answer
            plugin = done = started = True
            answered = bool(rx and rx.search(str(d.get("content", ""))))
            break
        p = _prompt(d)
        if p is not None:
            if not started:
                started = p.strip() == typed
                continue
            if not p.startswith(("<command-", "<local-command", "<bash-")):
                done = True
                break  # the next prompt (typed, or injected such as a wake): its turn is not this line's
            continue
        if not started:
            continue
        if t == "attachment":
            a = d.get("attachment") or {}
            kind, hook = a.get("type"), str(a.get("hookName") or "")
            if kind == "hook_system_message":
                if hook.startswith("UserPromptSubmit") and not model:
                    plugin = True
                if rx and plugin and rx.search(_text(a.get("content"))):
                    answered = True
            elif kind == "hook_additional_context" and not model and PLUGIN_NOTE.search(_text(a.get("content"))):
                plugin = True
        elif t == "assistant":
            if not plugin:
                model = True
        elif t == "user":
            if "[Request interrupted" in _text((d.get("message") or {}).get("content")):
                done = True
        elif t == "system" and sub == "turn_duration":
            done = True
    verdict = "plugin" if plugin else "model" if model else "pending"
    return {"verdict": verdict, "done": done, "answered": answered}


def snap(root):
    out = {}
    for fp in sorted(_files([root])):
        if fp.endswith(".jsonl"):
            try:
                with open(fp, "rb") as f:
                    out[fp] = sum(1 for _ in f)
            except OSError:
                pass
    return out


def _parse_snap(text):
    s = {}
    for line in (text or "").splitlines():
        p, _, n = line.rpartition("\t")
        if p and n.isdigit():
            s[p] = int(n)
    return s


def _new_lines(root, before):
    for fp in sorted(_files([root])):
        if not fp.endswith(".jsonl"):
            continue
        try:
            with open(fp, "rb") as f:
                lines = [l.decode("utf-8", "replace") for l in f]
        except OSError:
            continue
        yield fp, lines[before.get(fp, 0):]


def judge_root(root, before, typed, answer=""):
    """judge_lines over every session transcript under ROOT that changed since the snap; the one that holds the line."""
    best = {"verdict": "pending", "done": False, "answered": False}
    for _fp, lines in _new_lines(root, before):
        r = judge_lines(lines, typed, answer)
        if r["verdict"] != "pending" or r["done"]:
            if best["verdict"] == "pending" or r["verdict"] == "plugin":
                best = r
    return best


def woke(root, before):
    """How many session transcripts under ROOT show a new turn (a model message) since the snap."""
    n = 0
    for _fp, lines in _new_lines(root, before):
        if any(d.get("type") == "assistant" for d in _entries(lines)):
            n += 1
    return n


# ---------------------------------------------------------------- throwaway HOMEs
MARKER = ".setup-matrix-home"


def new_home(root, run, name):
    if not re.match(r"^[a-z][a-z0-9-]{0,30}(/[a-z][a-z0-9-]{0,30})?$", name):
        raise ValueError("bad home name")
    root = os.path.realpath(root)
    with open(os.path.join(root, MARKER)) as f:
        if f.read().strip() != run:
            raise ValueError("not this run's root")
    h = os.path.join(root, name)
    os.makedirs(h, mode=0o700)
    with open(os.path.join(h, MARKER), "w") as f:
        f.write(run + "\n")
    os.makedirs(os.path.join(h, "tmp"), mode=0o700)
    return h


def remove_home(root, run, path):
    """Remove a throwaway HOME this run made: it lies inside the run's root (itself marked with this run's id) and
    carries this run's marker. Anything else is refused (ValueError) and left alone."""
    root = os.path.realpath(root)
    p = os.path.realpath(path)
    if os.path.dirname(p) != root and not os.path.dirname(os.path.dirname(p)) == root:
        raise ValueError("not inside this run's root")
    for d in (root, p):
        try:
            with open(os.path.join(d, MARKER)) as f:
                if f.read().strip() != run:
                    raise ValueError("another run's marker")
        except OSError:
            raise ValueError("no marker of this run") from None
    if p == root:
        raise ValueError("the root itself")
    shutil.rmtree(p)
    return p


def remove_root(root, run):
    """The run's root, once it holds nothing but its marker (and empty lane folders)."""
    root = os.path.realpath(root)
    with open(os.path.join(root, MARKER)) as f:
        if f.read().strip() != run:
            raise ValueError("another run's root")
    for d, dirs, names in os.walk(root):
        if [n for n in names if not (d == root and n == MARKER)]:
            raise ValueError("the root still holds files")
    shutil.rmtree(root)


# ---------------------------------------------------------------- after the uninstall (530.4, i1): the product's own word
# No file is opened: what is left of the computer's sign-in is what the plugin's own login check and doctor say.
STILL_SIGNED_IN_RE = re.compile(r"^\s*(signed in: (yes|waiting)\b|ok: sign-in: this computer is signed in)", re.M)
NONE_LEFT_RE = re.compile(r"no sign-in (material )?(is )?left on this computer", re.I)
GAP = "product gap (XLI-538): "


def after_uninstall(text, installed):
    """The reason the computer is not clean after the uninstall, or "" when the plugin's own word says nothing of its
    sign-in is left. TEXT: the installed plugin's "login --check" and "doctor" output; INSTALLED: whether the plugin was
    still there to ask. Never echoes TEXT."""
    m = STILL_SIGNED_IN_RE.search(text or "")
    if m:
        return "a sign-in is still present: the plugin's own " + ("login check says " + m.group(1) if m.group(2)
                                                                   else "doctor says this computer is signed in")
    if NONE_LEFT_RE.search(text or ""):
        return ""
    if not installed:
        return GAP + ("the uninstall removed the plugin, so no plugin command is left to say that no sign-in "
                      "material is left on this computer")
    return GAP + ("the plugin's own login check and doctor never say that no sign-in material is left on this "
                  "computer (only whether it is signed in)")


# ---------------------------------------------------------------- the accounts this runner made
LABEL_RE = re.compile(r"^sm-[0-9]{12}-[a-z][0-9]{1,3}$")


def make_label(stamp, lane, n):
    label = f"sm-{stamp}-{lane}{int(n)}"
    if not LABEL_RE.match(label):
        raise ValueError("not a setup-matrix label")
    return label


def owned_left(path):
    state = {}
    try:
        with open(path, errors="replace") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) == 3 and parts[1] in ("made", "deleted") and LABEL_RE.match(parts[2]):
                    state[parts[2]] = parts[1]
    except OSError:
        pass
    return [k for k, v in state.items() if v == "made"]


def owned_note(path, what, label):
    if what not in ("made", "deleted") or not LABEL_RE.match(label or ""):
        raise ValueError("bad ledger entry")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(f"{int(time.time())}\t{what}\t{label}\n")


# ---------------------------------------------------------------- the table
def read_results(d):
    got = {}
    for fp in sorted(_files([d])):
        if fp.endswith(".tsv"):
            with open(fp, errors="replace") as f:
                for line in f:
                    p = line.rstrip("\n").split("\t")
                    if len(p) >= 6 and p[0] in ROW_NAMES and p[1] in RESULTS:
                        got[p[0]] = p[:6]
    return got


def table(results, wanted=None):
    rows = []
    for name, _lane, needs, title, target, state in ROWS:
        if wanted and name not in wanted:
            continue
        r = results.get(name)
        if r is None:
            r = ([name, "NOT RUN", "-", "-", "", "needs the Mac test user (SM_MAC_SSH); never run on Linux"]
                 if needs == "mac" else [name, "FAIL", "-", "-", state, "the row did not finish (see its lane log)"])
        st = r[4] if r[1] == "FAIL" else ""
        if r[1] == "FAIL" and st in ("", "?", "-"):
            st = state
        rows.append((title, r[1], r[2], r[3], st, r[5], target))
    return rows


def render(rows):
    head = ("Row", "Result", "Typed lines", "Seconds", "State (s.4)", "What happened", "Target")
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        out.append("| " + " | ".join(mask_line(str(c)).replace("|", "/") for c in r) + " |")
    return "\n".join(out)


def report(results_dir, out_md, stamp, seconds, wanted):
    rows = table(read_results(results_dir), wanted or None)
    counts = {k: sum(1 for r in rows if r[1] == k) for k in RESULTS}
    summary = (f"setup list {stamp}: " + ", ".join(f"{counts[k]} {k}" for k in RESULTS)
               + f"; run time {int(seconds) // 60} min {int(seconds) % 60} s")
    removed = []
    for fp in sorted(_files([results_dir])):
        if os.path.basename(fp).startswith("removed-"):
            with open(fp, errors="replace") as f:
                removed += [mask_line(l.rstrip("\n")) for l in f if l.strip()]
    text = (render(rows) + "\n\n" + summary + "\n\nRemoved by this run (only what this runner made; accounts and agents "
            "by the product's own typed commands):\n" + ("\n".join("- " + x for x in removed) or "- nothing"))
    print(text)
    if out_md:
        with open(out_md, "w") as f:
            f.write(f"# Setup test list {stamp} (XLI-529)\n\n"
                    "Written by test/setup-matrix.sh (plugin repo) against https://getdatastash.com and the published "
                    "plugin, on throwaway selftest accounts in throwaway HOMEs. Typed lines: every line a person typed in "
                    "the measured part of the row, repair lines included. Seconds: from the first typed line (or the "
                    "session start, for a 0-line row) to a working agent (it reads a message in its own inbox, answers "
                    "it and sets its status). A line \"went to the model\" only when the session's transcript shows the "
                    "model answering it with none of the plugin's own handling. A FAIL names its research section 4 "
                    "state.\n\n" + text + "\n")
    return 0


# ---------------------------------------------------------------- command line
def main(argv):
    if not argv:
        print(__doc__)
        return 2
    cmd, a = argv[0], argv[1:]
    env = os.environ
    if cmd == "rows":
        for name, lane, needs, title, _t, _s in ROWS:
            print(f"{name}\t{lane}\t{needs}\t{title}")
        return 0
    if cmd == "state":
        print(ROW_STATE.get(a[0] if a else "", "?"))
        return 0
    if cmd == "classify":
        print(classify(sys.stdin.read(), a[0] if a else "?"))
        return 0
    if cmd == "mask":  # bytes that are not UTF-8 (a cut screen line) never stop the mask: they are replaced
        for line in io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace"):
            sys.stdout.write(mask_line(line))
            sys.stdout.flush()
        return 0
    if cmd == "snap" and a:
        for p, n in snap(a[0]).items():
            print(f"{p}\t{n}")
        return 0
    if cmd in ("judge", "woke") and a:
        env = dict(env)
        if not sys.stdin.isatty():
            try:
                env.update(json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}"))
            except ValueError:
                pass
    if cmd == "judge" and a:
        r = judge_root(a[0], _parse_snap(env.get("SM_SNAP", "")), env.get("SM_LINE", ""), env.get("SM_ANSWER", ""))
        print(f"verdict={r['verdict']}\ndone={int(r['done'])}\nanswered={int(r['answered'])}")
        return 0
    if cmd == "woke" and a:
        print(woke(a[0], _parse_snap(env.get("SM_SNAP", ""))))
        return 0
    if cmd == "scan":
        exact = [] if sys.stdin.isatty() else [l.strip() for l in sys.stdin.buffer.read().decode("utf-8", "replace").splitlines()]
        found = scan(a, exact)
        for fp, n, kind in found:
            print(f"{fp}:{n}: {kind}")
        print(f"secret scan ({SCAN_TITLE}): {len(list(_files(a)))} files, {len(found)} findings")
        return 1 if found else 0
    if cmd == "leftovers" and a:
        for fp in leftovers(float(a[0]), a[1:]):
            print(fp)
        return 0
    if cmd == "new-home" and len(a) == 3:
        try:
            print(new_home(*a))
        except (ValueError, OSError) as e:
            print(f"refused: {e}", file=sys.stderr)
            return 1
        return 0
    if cmd == "remove-home" and len(a) == 3:
        try:
            remove_home(*a)
        except (ValueError, OSError) as e:
            print(f"refused: {e}", file=sys.stderr)
            return 1
        return 0
    if cmd == "remove-root" and len(a) == 2:
        try:
            remove_root(*a)
        except (ValueError, OSError) as e:
            print(f"refused: {e}", file=sys.stderr)
            return 1
        return 0
    if cmd == "after-uninstall" and len(a) == 1:  # the plugin's own check and doctor output on stdin
        print(after_uninstall(sys.stdin.read(), a[0] == "1"))
        return 0
    if cmd == "label" and len(a) == 3:
        try:
            print(make_label(*a))
        except ValueError:
            return 2
        return 0
    if cmd == "owned" and len(a) >= 2:
        path, what = a[0], a[1]
        if what in ("made", "deleted") and len(a) == 3:
            try:
                owned_note(path, what, a[2])
            except ValueError:
                return 2
            return 0
        if what == "mine" and len(a) == 3:
            return 0 if a[2] in owned_left(path) else 1
        if what == "left":
            print("\n".join(owned_left(path)))
            return 0
        return 2
    if cmd == "report" and len(a) >= 4:
        return report(a[0], a[1], a[2], float(a[3]), a[4:])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
