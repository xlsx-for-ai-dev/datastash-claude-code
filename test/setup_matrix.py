#!/usr/bin/env python3
"""setup_matrix.py: the pure parts of test/setup-matrix.sh (XLI-529, setup plan stage 0), kept here so they have unit
tests (test/test_setup_matrix.py): the row list and targets, the mask every printed line passes, the broken-state
classifier (review A numbers), the result table, and the secret scan the run ends with.

  mask                      stdin to stdout, every line masked (codes, test emails, keys, tokens)
  classify ROWDEFAULT       stdin is what the row saw (screen, doctor, refusals); prints a review A state number
  rows                      the rows, one per line: name<TAB>lane<TAB>needs<TAB>title
  report RESULTS_DIR OUT_MD STAMP SECONDS [ROW ...]
                            the plain table (stdout) and the proof file OUT_MD; rows with no result are FAIL
                            "did not finish"; the Mac rows are NOT RUN unless they ran
  scan SECRETS_FILE PATH... exit 1 when any secret or secret-shaped text is in any PATH (file or folder); prints only
                            "<file>:<line>: <kind>", never the text. SECRETS_FILE (mode 600, may be missing) holds
                            exact values, one per line, gathered by the run from its own throwaway HOMEs.
  label STAMP LANE N        the selftest label of a lane account this run makes: "sm-<STAMP>-<LANE><N>" (new per run,
                            so it can only be an account this runner made)
  owned LEDGER made LABEL   note that this runner made LABEL's account (the selftest sign-in that made it answered ok)
  owned LEDGER deleted LABEL  note that LABEL's account was deleted (the typed uninstall said so)
  owned LEDGER mine LABEL   exit 0 when LABEL is an account this runner made and has not deleted, else 1
  owned LEDGER left         the labels this runner made and has not deleted, one per line (a killed run's leftovers)
The runner deletes only labels "owned ... mine" accepts: never an account it did not make.
Run with python3 -I. Never prints a secret.
"""
import fcntl
import json
import os
import re
import sys
import time

# --- the rows (the plan's matrix, review B section 3). lane: which throwaway account and process runs the row; rows of
# one lane run one after another, lanes run side by side. needs: linux (this box) or mac (a Mac test user, SM_MAC_SSH).
ROWS = [
    # name, lane, needs, title, target (review B section 3)
    ("fresh-linux", "a", "linux", "Fresh Linux user", "2 lines, working agent <= 30 s"),
    ("two-agents", "a", "linux", "Two agents on one computer", "0 extra lines; the second ready at its first start <= 30 s; no agent reads another's inbox"),
    ("main-view", "a", "linux", "The person's main-view folder", "0 extra lines; the folder is a working agent at a new session <= 30 s"),
    ("home-folder", "c", "linux", "Home folder (server login)", "2 lines; the agent is named after the user <= 30 s; and 0 extra on a signed-in computer"),
    ("same-folder-two-computers", "c", "linux", "Same folder name on two computers", "2 lines each; distinct names that are not -2; neither stranded"),
    ("second-signin", "b", "linux", "Second sign-in (the 12-01 three sign-ins)", "0 changes, \"already signed in\" <= 5 s; one agent; no extra sign-in record; no other inbox read"),
    ("restart-mid-signin", "b", "linux", "Restart in the middle of a sign-in", "a new session finishes it with no new code <= 30 s"),
    ("update-mid-session", "d", "linux", "Update in the middle of a session", "the next start runs the new version on the first try"),
    ("signed-out-then-in", "e", "linux", "Signed out, then in", "2 lines; the same agent, its inbox intact"),
    ("fleet-key", "d", "linux", "Fleet-key machine (fresh; home folder; stale sign-in)", "0 lines; agent <= 30 s, also in the home folder and over a stale sign-in"),
    ("uninstall-reinstall", "e", "linux", "Uninstall, then reinstall", "2 lines; the account is gone and a new one works"),
    ("fresh-mac", "m", "mac", "Fresh Mac user", "2 lines, working agent <= 30 s"),
    ("laptop-sleep", "m", "mac", "Laptop sleep / network change", "0 lines; the agent works on wake <= 60 s"),
]
ROW_NAMES = [r[0] for r in ROWS]

# --- the mask: every line the run prints passes it (the shell's own sed does the same first; this is the second net)
_SECRET_RES = [
    ("token", re.compile(r"\bds(?:at|rt|ak|fk|mk)_[A-Za-z0-9_\-]{8,}")),
    ("agent key", re.compile(r"\bldgr_[a-z]{1,8}_[A-Za-z0-9_\-]{8,}")),
    ("claude token", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{8,}")),
    ("test email", re.compile(r"selftest-oauth-[A-Za-z0-9._\-]*@example\.invalid")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}\b")),
    ("code", re.compile(r"(?i)\b(sync|code)(\s*[:=]?\s+)\d{6}(?!\d)")),
]
_MASKS = {"token": "<token>", "agent key": "<agent key>", "claude token": "<token>", "test email": "<test email>",
          "email": "<email>"}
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
    """The review A state number for a FAIL: the row's own default first when the screen shows nothing clearer."""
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
    for name, _lane, needs, title, target in ROWS:
        if wanted and name not in wanted:
            continue
        r = results.get(name)
        if r is None:
            r = [name, "NOT RUN", "-", "-", "-", "needs a Mac test user (SM_MAC_SSH); see the runner's Mac notes"] \
                if needs == "mac" else [name, "FAIL", "-", "-", "?", "the row did not finish (see its lane log)"]
        rows.append((title, r[1], r[2], r[3], r[4] if r[1] == "FAIL" else "", r[5], target))
    return rows


def render(rows):
    head = ("Row", "Result", "Typed lines", "Seconds", "Broken state (review A)", "What happened", "Target (review B)")
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        lines.append("| " + " | ".join(mask_line(str(c)).replace("|", "/") for c in r) + " |")
    return "\n".join(lines)


def cmd_report(results_dir, out_md, stamp, seconds, wanted):
    rows = table(read_results(results_dir), wanted or None)
    t = render(rows)
    counts = {k: sum(1 for r in rows if r[1] == k) for k in ("PASS", "FAIL", "NOT RUN")}
    summary = (f"setup matrix {stamp}: {counts['PASS']} PASS, {counts['FAIL']} FAIL, {counts['NOT RUN']} NOT RUN; "
               f"{int(seconds) // 60} min {int(seconds) % 60} s")
    print(t)
    print(summary)
    if out_md:
        with open(out_md, "w") as f:
            f.write(f"# Setup matrix {stamp} (XLI-529, setup plan stage 0)\n\n")
            f.write("Written by test/setup-matrix.sh in the datastash plugin repo. Typed lines: every line a person "
                    "had to type in the measured part of the row, repair lines included (permission answers are named "
                    "in the note). Seconds: from the first typed line (or the session start, for a 0-line row) to a "
                    "working agent: it reads a message sent to its own inbox and answers it, and sets its status, "
                    "with its OWN agent key (the plugin's datastash command in that folder), never the person's "
                    "connection. A FAIL names the broken state from ~/x/ops/install-review-a-20261201.md; B1 is "
                    "review B section 1 (the fleet key).\n\n")
            f.write(t + "\n\n" + summary + "\n")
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
    if cmd == "rows":
        for name, lane, needs, title, _t in ROWS:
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
    if cmd == "owned" and len(args) >= 2:
        return cmd_owned(args[0], args[1], args[2] if len(args) > 2 else None)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
