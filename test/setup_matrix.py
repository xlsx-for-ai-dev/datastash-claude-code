#!/usr/bin/env python3
"""setup_matrix.py: the pure parts of test/setup-matrix.sh (XLI-529, the setup test list for the new install model), kept
here so they have unit tests (test/test_setup_matrix.py): the row list and targets, the mask every printed line passes,
the broken-state classifier (research section 4 numbers, the same as review A's), the result table with what the run
removed, and the secret scan the run ends with ("no secret in any output").

  mask                      stdin to stdout, every line masked (codes, test emails, keys, tokens)
  classify ROWDEFAULT       stdin is what the row saw (screen, doctor, refusals); prints a research s.4 state number
  state ROW                 the row's own default state
  rows                      the rows, one per line: name<TAB>lane<TAB>needs<TAB>title
  report RESULTS_DIR OUT_MD STAMP SECONDS [ROW ...]
                            the plain table (stdout) and the proof file OUT_MD; rows with no result are FAIL
                            "did not finish"; the Mac rows are NOT RUN unless they ran; then what the run removed
                            (RESULTS_DIR/removed-<lane>.txt)
  scan SECRETS_FILE PATH... exit 1 when any secret or secret-shaped text is in any PATH (file or folder); prints only
                            "<file>:<line>: <kind>", never the text. SECRETS_FILE (mode 600, may be missing) holds
                            exact values, one per line, gathered by the run from its own throwaway HOMEs.
  label STAMP LANE N        the selftest label of a lane account this run makes: "sm-<STAMP>-<LANE><N>" (new per run,
                            so it can only be an account this runner made)
  owned LEDGER made LABEL   note that this runner made LABEL's account (the selftest sign-in that made it answered ok)
  owned LEDGER deleted LABEL  note that LABEL's account was deleted (the typed uninstall said so)
  owned LEDGER mine LABEL   exit 0 when LABEL is an account this runner made and has not deleted, else 1
  owned LEDGER left         the labels this runner made and has not deleted, one per line (a killed run's leftovers)
  turn LINE                 stdin is a Claude Code session transcript (jsonl); for the LAST person's line equal to LINE:
                            "users=N" (how many such lines), "assistant=0|1" (a model message was recorded after it:
                            evidence a hook can never give), then "hook: TEXT" for each hook message shown after it
The runner deletes only labels "owned ... mine" accepts: never an account it did not make.
Run with python3 -I. Never prints a secret.
"""
import fcntl
import json
import os
import re
import sys
import time

# --- the rows: the XLI-529 test list for the new install model (~/x/ops/install-simpler-research-20261201.md section 3;
# card XLI-529 rewritten 12-01, rows a to r, plus row s for the owner's 12-02 ruling "dds and datastash are
# interchangeable"). lane: which throwaway account and process runs the row; rows of one lane run one after another (in
# this order), lanes run side by side. needs: linux (this box) or mac (a Mac test user, SM_MAC_SSH). state: the research
# section 4 state number a FAIL names when the screen shows nothing clearer. The titles of b and k, the target of q and
# the secret scan's line below are the card's own words (its dod-check reads them here).
ROWS = [
    # name, lane, needs, title, target, state
    ("new-computer", "a", "linux", "a. New computer (fresh Linux user)",
     "2 typed lines; a working agent <= 30 s", "16"),
    ("home-folder", "a", "linux", "c. Home folder",
     "0 extra lines on a signed-in computer; a working agent labelled with the OS user name <= 30 s", "4"),
    ("main-view", "a", "linux", "d. Main-view folder",
     "the session that typed dds main is main; any other session in that folder is the folder's working agent; 0 extra lines", "6"),
    ("many-sessions", "a", "linux", "e. Many sessions in one folder",
     "one agent; a message wakes exactly one session; no session reads another agent's inbox", "23"),
    ("subfolders-worktrees", "a", "linux", "f. Subfolders and worktrees",
     "a git subfolder and a worktree are the repo root's agent; a non-git subfolder is its own agent; 0 lines", "23"),
    ("private-agent", "a", "linux", "m. Private agents",
     "the typed private line sets the flag; the agent works; another agent cannot see it", "27"),
    ("rename", "a", "linux", "n. A rename",
     "a folder rename gives a new agent and the old one shows idle; dds name NEW changes only the label", "26"),
    ("connector-and-command", "a", "linux", "o. Connector and command on the same credential",
     "both act as the same folder agent; the connector never reads another agent's inbox", "8"),
    ("reinstall", "a", "linux", "h. Reinstall (plugin removed and added)",
     "0 lines; the same credential, the same agents, the inbox intact", "5"),
    ("second-computer-same-folder", "b", "linux",
     "b. second computer, same folder name: two agents labelled by computer, no -2",
     "2 lines each; two agents labelled by computer (\"work · A\", \"work · B\"); no -2; neither stranded", "3"),
    ("second-signin", "b", "linux", "g. Second sign-in on a signed-in computer (the 12-01 three sign-ins)",
     "no change, \"already signed in\", no new code; one credential, one agent; no other inbox read", "2"),
    ("restart-mid-signin", "b", "linux", "j. Restart mid sign-in",
     "the code from before the restart finishes it in the new session; 2 lines total; <= 30 s", "16"),
    ("update-mid-session", "c", "linux",
     "k. update mid-session: the dds command still resolves in the running session",
     "identity unaffected across versions; the plugin's command still runs in the session that was open when the update landed", "9"),
    ("fleet-key", "c", "linux", "l. Headless with a fleet key",
     "0 lines; a working agent <= 30 s in a project folder, in the home folder, and over a stale or refused credential", "30"),
    ("migration", "c", "linux", "q. Migration (adopt dry run on a fleet-shaped copy)",
     "migration dry run maps every agent and changes nothing; then the switch keeps every inbox", "2"),
    # the four XLI-530 card checks on the released plugin (coordinator 12-02: the release's own check script could not
    # make its throwaway account); 530.4 reads row i's uninstall, so it runs after it in the same lane
    ("x530-first-start", "d", "linux", "530.1 Brand-new home: the first-start line, bare email + code",
     "the first session start shows the not-signed-in line; the bare email, then the code sign in; 2 typed lines; a row written and read back", "28"),
    ("x530-not-now", "d", "linux", "530.3 \"not now\" ends the ask for that session",
     "\"OK, not now\"; a bare email typed after it is not a sign-in", "14"),
    ("x530-signin-again", "d", "linux", "530.2 The same sign-in typed again",
     "\"Already signed in ... Nothing changed.\"; no new code; the agent still works", "2"),
    ("both-forms", "d", "linux", "s. dds and datastash forms (owner 12-02)",
     "every typed command gives the same result typed as dds ... and as datastash ... (sync EMAIL, sync CODE, install, "
     "status, main, remove, uninstall; and the command in the session's shell)", "10"),
    ("expired-credential", "d", "linux", "p. Expired or revoked credential",
     "2 lines; the same agents, their inboxes intact", "30"),
    ("uninstall", "d", "linux", "i. Uninstall (dds uninstall)",
     "everything gone as ruled; reinstall is 2 lines and a new account works (BLOCKED-ON-OWNER: the owner's open "
     "decision \"should the emailed code create an account\"; today the code door only finds an account)", "12"),
    ("x530-uninstall-clean", "d", "linux", "530.4 After the uninstall no sign-in material remains",
     "no sign-in record and the plugin's login check says no", "12"),
    ("fresh-mac", "m", "mac", "r1. Fresh Mac user", "2 lines, a working agent <= 30 s", "28"),
    ("laptop-sleep", "m", "mac", "r2. Laptop sleep / network change", "0 lines; the agent works on wake <= 60 s", "30"),
]
ROW_NAMES = [r[0] for r in ROWS]
ROW_STATE = {r[0]: r[5] for r in ROWS}
SECRET_SCAN_LINE = "no secret in any output"  # the run's last check (cmd_scan): any finding FAILs the run

# --- the mask: every line the run prints passes it (the shell's own sed does the same first; this is the second net)
_SECRET_RES = [
    ("token", re.compile(r"\bds(?:at|rt|ak|fk|mk)_[A-Za-z0-9_\-]{8,}")),
    ("agent key", re.compile(r"\bldgr_[a-z]{1,8}_[A-Za-z0-9_\-]{8,}")),
    ("claude token", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{8,}")),
    ("test email", re.compile(r"selftest-oauth-[A-Za-z0-9._\-]*@example\.invalid")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}\b")),
    ("code", re.compile(r"(?i)\b(sync|code)(\s*[:=]?\s+)\d{6}(?!\d)")),
    # 1.0.94: the code is typed alone ("Then type just the code here"), so a bare 6-digit run is masked too
    ("bare code", re.compile(r"(?<![\w.:/,-])\d{6}(?![\w:/,-]|\.\w)")),
]
_MASKS = {"token": "<token>", "agent key": "<agent key>", "claude token": "<token>", "test email": "<test email>",
          "email": "<email>", "bare code": "<code>"}
# addresses that are not a person's: the product's own example address and the plugin's fixed lines
_EMAIL_OK = re.compile(r"(?i)^(you@email\.com|[a-z0-9._-]+@example\.(com|org)|noreply@anthropic\.com)$")


def mask_line(line):
    for kind, rx in _SECRET_RES:
        if kind == "code":
            line = rx.sub(lambda m: m.group(1) + m.group(2) + "<code>", line)
        elif kind == "email":
            line = rx.sub(lambda m: m.group(0) if _EMAIL_OK.match(m.group(0)) else "<email>", line)
        else:
            line = rx.sub(_MASKS[kind], line)
    return line


def find_secrets(text, exact=()):
    """[(line number, kind)] for each secret or secret-shaped text in text; exact: known values (never returned)."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for kind, rx in _SECRET_RES:
            for m in rx.finditer(line):
                if kind == "email" and _EMAIL_OK.match(m.group(0)):
                    continue
                out.append((n, kind))
                break
        for v in exact:
            if v and v in line:
                out.append((n, "exact secret"))
                break
    return out


# --- review A broken states (install-review-a-20261201.md section 3), from what a row saw. The row passes its own
# default (the state its scenario is about) for a FAIL with no clearer sign.
_STATE_SIGNS = [
    (r"blocked by hook", "1"),
    (r"agent_bound|tied to another session|bound to another", "18"),
    (r"is the person's .?datastash main|this is your datastash main|never acts as an agent|main session", "6"),
    (r"another sign-in made that agent", "7"),
    (r"agent_not_found|not found on this login", "2"),
    (r"has_key|key is live on another computer", "21"),
    (r"sync_needed|type datastash sync", "30"),
    (r"setup lock|type /datastash:install again", "25"),
    (r"not signed in.*key|key refused.*not signed in", "28"),
    (r"person_approval_needed|/confirm|page is gone", "29"),
]


def classify(text, default):
    """The research section 4 (= review A) state number for a FAIL; the row's own default when the screen shows nothing
    clearer."""
    t = text or ""
    for rx, state in _STATE_SIGNS:
        if re.search(rx, t, re.I):
            if state == "18" and default in ("4", "5"):
                return default  # a home-folder agent bound elsewhere is review A's row 4 (Linux) or 5 (Mac)
            if state == "1" and default not in ("", "?"):
                continue  # "blocked by hook" is added by the row itself, next to its own state
            return state
    return default or "?"


# --- the table
def read_results(d):
    got = {}
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if not f.endswith(".tsv"):
            continue
        with open(os.path.join(d, f), errors="replace") as fh:
            for line in fh:
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 6 and parts[0] in ROW_NAMES:
                    got[parts[0]] = parts[:6]
    return got


def table(results, wanted=None):
    rows = []
    for name, _lane, needs, title, target, state in ROWS:
        if wanted and name not in wanted:
            continue
        r = results.get(name)
        if r is None:
            r = [name, "NOT RUN", "-", "-", "-", "needs a Mac test user (SM_MAC_SSH); see the runner's Mac notes"] \
                if needs == "mac" else [name, "FAIL", "-", "-", state, "the row did not finish (see its lane log)"]
        st = r[4] if r[1] == "FAIL" else ""
        if r[1] == "FAIL" and st in ("", "?", "-"):
            st = state  # a FAIL always names a research section 4 state
        rows.append((title, r[1], r[2], r[3], st, r[5], target))
    return rows


def render(rows):
    head = ("Row", "Result", "Typed lines", "Seconds", "State (research s.4)", "What happened", "Target (new model)")
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        lines.append("| " + " | ".join(mask_line(str(c)).replace("|", "/") for c in r) + " |")
    return "\n".join(lines)


def read_removed(d):
    """What the run removed, one line each, from the lanes' removed-<lane>.txt (masked)."""
    out = []
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if f.startswith("removed-") and f.endswith(".txt"):
            with open(os.path.join(d, f), errors="replace") as fh:
                out += [mask_line(l.rstrip("\n")) for l in fh if l.strip()]
    return out


def cmd_report(results_dir, out_md, stamp, seconds, wanted):
    rows = table(read_results(results_dir), wanted or None)
    t = render(rows)
    counts = {k: sum(1 for r in rows if r[1] == k) for k in ("PASS", "FAIL", "NOT RUN", "BLOCKED-ON-OWNER")}
    summary = (f"setup list {stamp}: {counts['PASS']} PASS, {counts['FAIL']} FAIL, {counts['NOT RUN']} NOT RUN, "
               f"{counts['BLOCKED-ON-OWNER']} BLOCKED-ON-OWNER; "
               f"{int(seconds) // 60} min {int(seconds) % 60} s")
    removed = read_removed(results_dir)
    rem = "Removed by this run (only what it made, by the product's own commands):\n" + (
        "\n".join("- " + x for x in removed) if removed else "- nothing")
    print(t)
    print(summary)
    print(rem)
    if out_md:
        with open(out_md, "w") as f:
            f.write(f"# Setup test list {stamp} (XLI-529)\n\n")
            f.write("Written by test/setup-matrix.sh in the datastash plugin repo, against the live server, on throwaway "
                    "selftest accounts and throwaway HOMEs. Targets: the new install model "
                    "(~/x/ops/install-simpler-research-20261201.md section 3). Typed lines: every line a person typed "
                    "in the measured part of the row, repair lines included (permission answers are named in the note). "
                    "Seconds: from the first typed line (or the session start, for a 0-line row) to a working agent: it "
                    "reads a message sent to its own inbox, answers it and sets its status with the plugin's own command "
                    "in that folder. A FAIL names its research section 4 state.\n\n")
            f.write(t + "\n\n" + summary + "\n\n" + rem + "\n")
    return 0


def cmd_scan(secrets_file, paths):
    exact = []
    try:
        with open(secrets_file, errors="replace") as f:
            exact = [l.strip() for l in f if len(l.strip()) >= 12]
    except OSError:
        pass
    found = 0
    files = []
    for p in paths:
        if os.path.isdir(p):
            for root, _d, fs in os.walk(p):
                files += [os.path.join(root, x) for x in fs]
        elif os.path.isfile(p):
            files.append(p)
    for fp in files:
        try:
            with open(fp, errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        for n, kind in find_secrets(text, exact):
            print(f"{fp}:{n}: {kind}")
            found += 1
    print(f"secret scan: {len(files)} files, {found} findings")
    return 1 if found else 0


# --- a person's line in a session: did the plugin's hook answer it, did a model turn run on it (from the transcript)
def _text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(_text_of(c.get("text", c.get("content", ""))) if isinstance(c, dict) else _text_of(c)
                         for c in content)
    return ""


def turn(lines, typed):
    """For the last person's line equal to TYPED: (users, assistant, hook texts). assistant is True only when a model
    message was recorded after it (a hook running shows the same "esc to interrupt" line, but never writes one)."""
    users, assistant, hooks = 0, False, []
    for raw in lines:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        t = d.get("type")
        msg = d.get("message") if isinstance(d.get("message"), dict) else {}
        if t == "user" and isinstance(msg.get("content"), str) and msg["content"].strip() == typed.strip():
            users, assistant, hooks = users + 1, False, []
            continue
        if not users:
            continue
        if t == "assistant" and msg.get("role") == "assistant":
            assistant = True
        elif t == "attachment" and isinstance(d.get("attachment"), dict):
            a = d["attachment"]
            if str(a.get("type", "")).startswith("hook") and a.get("type") != "hook_additional_context":
                txt = _text_of(a.get("content", ""))
                if txt:
                    hooks.append(txt)
    return users, assistant, hooks


def cmd_turn(typed):
    users, assistant, hooks = turn(sys.stdin, typed)
    print(f"users={users}")
    print(f"assistant={int(assistant)}")
    for h in hooks:
        for l in h.splitlines():
            print("hook: " + l)
    return 0


# --- the accounts this runner made (a local ledger: the selftest door has no list). Lines "<epoch>\t<made|deleted>\t<label>".
LABEL_RE = re.compile(r"^sm-[0-9]{12}-[a-z][0-9]{1,3}$")


def make_label(stamp, lane, n):
    label = f"sm-{stamp}-{lane}{int(n)}"
    if not LABEL_RE.match(label) or len(label) > 32:
        raise ValueError("not a setup-matrix label")
    return label


def _ledger_lines(path):
    try:
        with open(path, errors="replace") as f:
            return [l.rstrip("\n").split("\t") for l in f if l.count("\t") == 2]
    except OSError:
        return []


def owned_left(path):
    state = {}
    for _t, what, label in _ledger_lines(path):
        if LABEL_RE.match(label) and what in ("made", "deleted"):
            state[label] = what
    return [l for l, w in state.items() if w == "made"]


def owned_note(path, what, label):
    if what not in ("made", "deleted") or not LABEL_RE.match(label):
        raise ValueError("bad ledger entry")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(f"{int(time.time())}\t{what}\t{label}\n")


def cmd_owned(path, what, label=None):
    if what in ("made", "deleted"):
        if not label:
            return 2
        try:
            owned_note(path, what, label)
        except ValueError:
            print("not a setup-matrix label: nothing noted")
            return 2
        return 0
    if what == "mine":
        return 0 if label and label in owned_left(path) else 1
    if what == "left":
        for l in owned_left(path):
            print(l)
        return 0
    return 2


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    cmd, args = argv[0], argv[1:]
    if cmd == "mask":
        for line in sys.stdin:
            sys.stdout.write(mask_line(line))
            sys.stdout.flush()
        return 0
    if cmd == "classify":
        print(classify(sys.stdin.read(), args[0] if args else "?"))
        return 0
    if cmd == "state":  # state ROW: the row's own research section 4 state
        print(ROW_STATE.get(args[0] if args else "", "?"))
        return 0
    if cmd == "rows":
        for name, lane, needs, title, _t, _s in ROWS:
            print(f"{name}\t{lane}\t{needs}\t{title}")
        return 0
    if cmd == "report":
        return cmd_report(args[0], args[1], args[2], float(args[3]), args[4:])
    if cmd == "scan":
        return cmd_scan(args[0], args[1:])
    if cmd == "label":
        try:
            print(make_label(args[0], args[1], args[2]))
        except (ValueError, IndexError):
            return 2
        return 0
    if cmd == "turn" and args:
        return cmd_turn(args[0])
    if cmd == "owned" and len(args) >= 2:
        return cmd_owned(args[0], args[1], args[2] if len(args) > 2 else None)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
