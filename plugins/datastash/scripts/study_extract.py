#!/usr/bin/env python3
"""study-extract v2 + E1 (XLS-12881): numbers-only flattener of Claude Code session logs (XLS-12871, card A).

Reads Claude Code projects folders (jsonl transcripts: main sessions and subagents, plus the
subagents' meta.json) and writes ONE csv: one row per allowlisted record block. It only flattens:
no grouping, no de-duplication, no kinds. All of that is done later, on the receiving side.

Every cell is a number, an epoch-ms time, a 12-hex salted key (optionally prefixed "a", "x" or
"mcp:x") or a label from a fixed list. No text, path, file name, prompt, command argument, model
name, agent label or MCP string is ever written. Keys are HMAC-SHA256(salt, kind NUL raw)[:12]; the
salt is 32 random bytes in a 0600 file on this machine and is never printed or uploaded.

Python 3.8+, standard library only, no network: this program sends nothing.

Usage: study-extract.py [--logs DIR ...] [--agent LABEL] [--out FILE] [--plain-csv] [--since YYYY-MM-DD]
                        [--cards FILE] [DIR ...]
       study-extract.py --self-test
Environment: CLAUDE_CONFIG_DIR (logs root is $CLAUDE_CONFIG_DIR/projects, else ~/.claude/projects),
STUDY_EXTRACT_SALT_FILE (salt path), STUDY_EXTRACT_CAP_BYTES (size cap, default 60 MB),
STUDY_EXTRACT_STATUS_PATHS (optional file, one glob per line, ~ and $HOME expanded, relative entries relative to
home: a cat/head/tail of a matching path is class status_file).

E1 columns (class words and 0/1 flags only, never raw text): sub (fixed class list, see sub_class),
first_edit (first Edit/Write/MultiEdit/NotebookEdit tool_use of a transcript file), first_out (first
assistant text block of a file), rules_read (a dev-manual run, or a read of the One dev process tab
among the file's first 5 tool calls), arm (blank for now).
"""
import argparse
import fnmatch
import hashlib
import hmac
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import time

NOTICE = "This file holds numbers only, no text"
HEADER_VERSION = 1  # line 1 of the file; raise it whenever COLUMNS changes
DEFAULT_CAP = 60 * 1024 * 1024
KEY_LEN = 12

COLUMNS = """agent project_key session_key subagent_key record_key parent_key message_key tool_use_key
launch_key notif_tool_use_key parent_agent_key task_key notif_task_count record_type subtype block_type
block_index ts_ms model input output cache_read cache_creation cache_5m cache_1h duration_ms tool_name
bash_cmd role agent_type spawn_depth run_in_background bg_receipt is_error is_sidechain
is_compact_summary is_meta origin_kind turn_origin prompt_source notif_origin notif_status
sub first_edit first_out rules_read arm""".split()

# ---- fixed vocabularies: the only words that can reach the output ---------------------------
AGENTS = set("epm xpm ms spm spms tpm magpie ri zs shop builder fixer pair dev".split())
TOOLS = """Bash Read Edit Write MultiEdit NotebookEdit NotebookRead Glob Grep LS WebFetch WebSearch Agent
Task TodoWrite TaskCreate TaskUpdate TaskList TaskGet TaskOutput TaskStop GetTask Monitor Yield Sleep
ScheduleWakeup Skill ToolSearch AskUserQuestion EnterPlanMode ExitPlanMode EnterWorktree ExitWorktree
KillShell BashOutput SendMessage SendUserFile ListAgents ReadNotifications SendFeedback Artifact
CronCreate CronDelete CronList""".split()
TOOLS_BY_LOWER = dict((t.lower(), t) for t in TOOLS)
CMDS = set("""gh git curl psql npm npx node python3 python ssh scp rsync grep rg find ls cat jq
datastash sudo linear sleep until while for if echo bash sh cp mv mkdir head tail sed awk wc sort
uniq tee tmux timeout test kill which docker systemctl journalctl ps date env xargs tr
touch chmod ln diff tar gzip gunzip pgrep du df pwd printf pnpm yarn make tsc
vitest eslint prettier sqlite3 openssl base64 sha256sum md5sum stat file tree wget lq dev-manual
remote-test xlsx-deploy-box dod-run linear-card unzip zip less more cut paste comm nl column
mktemp realpath dirname basename nohup watch top htop free uname hostname whoami id rm trash cd
builder-step inbox-new inbox-take new-card owe merge-pr merge-box-pr ci-wait lane-lock close-card pkill
pytest pip pip3 uv poetry tox python2 cargo rustc rustup go gofmt mvn gradle gradlew ant bun deno
jest mocha ruby bundle rake rails rspec dotnet msbuild xcodebuild swift java javac kotlin php
composer mix elixir dart flutter cmake ninja bazel ctest meson terraform kubectl helm aws gcloud az
lsof""".split())
ROLES = ("planner", "test-writer", "trial-runner", "builder", "reviewer", "pm")
AGENT_TYPES = set("general-purpose Explore Plan web-fetch claude-code-guide statusline-setup fork claude".split())
RECORD_TYPES = ("user", "assistant", "system", "attachment", "queue-operation")
KNOWN_SKIPPED = ("summary", "file-history-snapshot", "last-prompt", "custom-title", "agent-name", "mode",
                 "permission-mode", "progress", "pr-link", "ai-title", "tag", "worktree-state")
SUB_SYSTEM = set("""stop_hook_summary turn_duration compact_boundary informational bridge_status
scheduled_task_fire local_command api_error""".split())
SUB_QUEUE = set("enqueue dequeue remove popAll".split())
SUB_ATTACH = set("""hook_success queued_command environment prompt_snapshot deferred_tools_record
deferred_tools_delta mcp_instructions_delta date instructions skill_listing credential_org
remote_session_change session_context model auto_mode agent_listing_delta silent_turn_reminder
edited_text_file total_tokens_reminder task_status hook_additional_context hook_blocking_error
compact_file_reference file hook_system_message thinking_drop critical_system_reminder invoked_skills
read_truncation_notice command_permissions hook_non_blocking_error nested_memory session_cron_carry
hook_cancelled async_hook_response""".split())
BLOCK_TYPES = set("text thinking redacted_thinking tool_use tool_result image".split())
ORIGIN_KINDS = set("human task-notification coordinator peer auto-continuation".split())
TURN_ORIGINS = set("human task_notification scheduled peer sdk auto_continuation".split())
PROMPT_SOURCES = set("typed queued system sdk prompt task-notification".split())
NOTIF_STATUS = set("completed failed killed stopped running".split())
SKIP_WORDS = set("cd export set source . true : [ pushd popd unset trap alias exec".split())
# wrapper -> options that take one argument
WRAPPERS = {"sudo": set("-u -g -h -p -C -r -t -U -D".split()), "timeout": set("-s -k".split()),
            "env": set("-u -C -S".split()), "nohup": set(), "time": set(), "nice": set(["-n"]),
            "command": set(), "builtin": set(), "ionice": set("-c -n -p".split()), "setsid": set(),
            "stdbuf": set("-i -o -e".split())}
SHELLS = ("bash", "sh", "zsh")

TS_RE = re.compile(r"^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d{1,9}))?Z$")
ROLE_RE = re.compile(r"(?m)^[ \t]*ROLE:[ \t]*([A-Za-z\-]+)[ \t]*$")
CARD_RE = re.compile(r"\bXL[SI]-\d{1,6}\b")
ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
TAG_TASK = re.compile(r"<task-id>\s*([^<\s]{1,300})\s*</task-id>")
TAG_TOOL = re.compile(r"<tool-use-id>\s*([^<\s]{1,300})\s*</tool-use-id>")
TAG_STATUS = re.compile(r"<status>\s*([A-Za-z_\-]{1,40})\s*</status>")
HEAD = 6000      # a notification's ids and status sit at its head; its body is never read


class Fail(Exception):
    """A plain failure message that is safe to print (never holds log content)."""


# ---- small helpers -------------------------------------------------------------------------
def ts_ms(ts):
    m = TS_RE.match(ts) if isinstance(ts, str) else None
    if not m:
        return None
    y, mo, d, h, mi, s, fr = m.groups()
    y, mo, d, h, mi, s = int(y), int(mo), int(d), int(h), int(mi), int(s)
    if not (1 <= mo <= 12 and 1 <= d <= 31 and h < 24 and mi < 60 and s < 61 and y >= 1970):
        return None
    yy = y - (mo <= 2)
    era = yy // 400
    yoe = yy - era * 400
    doy = (153 * (mo + (-3 if mo > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    days = era * 146097 + doe - 719468
    ms = int((fr or "0").ljust(3, "0")[:3])
    return ((days * 24 + h) * 60 + mi) * 60000 + s * 1000 + ms


def nonneg(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def b01(v):
    if v is True or v == "true":
        return "1"
    if v is False or v == "false":
        return "0"
    return ""


def one_of(v, allowed):
    """Fixed-list label: blank when absent, the label when listed, else "other"."""
    if v is None or v == "":
        return ""
    return v if isinstance(v, str) and v in allowed else "other"


def model_label(m):
    if not isinstance(m, str) or not m:
        return ""
    low = m.lower()
    if low == "<synthetic>":
        return "synthetic"
    for k in ("opus", "sonnet", "haiku", "fable"):
        if k in low:
            return k
    return "other"


def day_str(ms):
    return time.strftime("%Y-%m-%d", time.gmtime(ms // 1000))


def hour_str(ms):
    return time.strftime("%Y-%m-%d %H", time.gmtime(ms // 1000))


def cell(v):
    """Last guard on every output cell: no separators, no formula starters."""
    s = "" if v is None else str(v)
    if s[:1] in ("-", "=", "+", "@") or any(c in s for c in ',"\r\n\t'):
        return ""
    return s


# ---- salt ----------------------------------------------------------------------------------
def salt_path():
    return os.environ.get("STUDY_EXTRACT_SALT_FILE") or os.path.join(
        os.path.expanduser("~"), ".config", "study-extract", "salt")


def get_salt(out=None):
    """32 random bytes in a 0600 file. Created with O_EXCL (the race loser re-reads). A file that
    others can read is re-secured to 0600 and a line is printed."""
    path = salt_path()
    for attempt in range(40):
        try:
            st = os.stat(path)
        except OSError:
            st = None
        if st is None:
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                time.sleep(0.05)
                continue
            except OSError:
                raise Fail("The salt file could not be created.")
            b = os.urandom(32)
            with os.fdopen(fd, "wb") as f:
                f.write(b)
            return b
        mode = st.st_mode & 0o777
        if mode & 0o077:
            try:
                os.chmod(path, 0o600)
            except OSError:
                raise Fail("The salt file is readable by others and could not be re-secured.")
            if out:
                out("The salt file was readable by others: its mode is now 0600.")
        try:
            with open(path, "rb") as f:
                b = f.read()
        except OSError:
            raise Fail("The salt file could not be read.")
        if len(b) >= 16:
            return b
        time.sleep(0.05)       # a racing creator may not have written yet
    raise Fail("The salt file is too short; move it away and run again.")


# ---- bash first real command ---------------------------------------------------------------
def split_segments(cmd):
    """Split on ; && || | & newline, outside quotes."""
    segs, cur, q, i, n = [], [], None, 0, len(cmd)
    while i < n:
        c = cmd[i]
        if q:
            cur.append(c)
            if c == "\\" and q == '"' and i + 1 < n:
                i += 1
                cur.append(cmd[i])
            elif c == q:
                q = None
        elif c in "'\"":
            q = c
            cur.append(c)
        elif c == "\\" and i + 1 < n:
            cur.append(c)
            i += 1
            cur.append(cmd[i])
        elif c in ";|&\n":
            segs.append("".join(cur))
            cur = []
            if i + 1 < n and cmd[i + 1] == c and c in "&|":
                i += 1
        else:
            cur.append(c)
        i += 1
    segs.append("".join(cur))
    return segs


def tokens_of(seg):
    try:
        return shlex.split(seg, comments=False, posix=True)
    except ValueError:
        return seg.split()


def bash_parse(cmd, depth=0):
    """(first real command word, the tokens after it) or ("", []). Skips cd/export/VAR= prefixes
    and wrappers; looks inside bash/sh -c bodies."""
    if not isinstance(cmd, str) or depth > 3:
        return "", []
    for seg in split_segments(cmd[:20000]):
        toks = tokens_of(seg)
        i = 0
        while i < len(toks):
            t = toks[i].strip("(){}`")
            if not t or ASSIGN_RE.match(t) or t in ("!", "do", "then", "else", "{", "}"):
                i += 1
                continue
            w = t.rsplit("/", 1)[-1] if t[:1] in "/~." and len(t) > 1 else t
            if w in SKIP_WORDS:
                break                       # a prefix command: the next segment is the real one
            if w in WRAPPERS:
                takes = WRAPPERS[w]
                i += 1
                while i < len(toks):
                    a = toks[i]
                    if a in takes:
                        i += 2
                    elif a.startswith("-") and len(a) > 1:
                        i += 1
                    elif ASSIGN_RE.match(a):
                        i += 1
                    else:
                        break
                if w == "timeout" and i < len(toks) and re.match(r"^[\d.]+[smhd]?$", toks[i]):
                    i += 1
                continue
            if w in SHELLS:
                j = i + 1
                while j < len(toks) and toks[j].startswith("-") and "c" not in toks[j][1:]:
                    j += 1
                if j < len(toks) and toks[j].startswith("-") and j + 1 < len(toks):
                    return bash_parse(toks[j + 1], depth + 1)
                return w, toks[i + 1:]
            if w == "for":
                m = re.search(r"\bdo\s+(.*)", cmd, re.S)
                return bash_parse(m.group(1), depth + 1) if m else (w, toks[i + 1:])
            return w, toks[i + 1:]
    return "", []


def bash_word(cmd, depth=0):
    return bash_parse(cmd, depth)[0]


# ---- E1: activity classes (a fixed word list; the command text itself is never output) -------
SSH_ARG_OPTS = set("-b -c -D -E -e -F -I -i -J -L -l -m -O -o -p -Q -R -S -W -w".split())
CODE_EXT = set("py js jsx ts tsx mjs cjs sh rb go rs java c h cpp cs php".split())
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
RULES_TAB = re.compile(r"tab=One(?:%20|\+|\s)dev(?:%20|\+|\s)process")
STEPS_TAB = re.compile(r"Card(?:%20|\+|\s)steps")
RULES_CALLS = 5
SUB_CLASSES = set("""status deploy logs other ci pr_view api status_file code get comment api_get
api_post inbox estimate pt_step file box dds rules write bg_output git test search step""".split())


def load_status_paths():
    """The per-box list: one glob (fnmatch) per line; `~`, $HOME and ${HOME} expand to this process's
    HOME; a relative entry is relative to home. Blank lines and #-comment lines are ignored. The list
    is only ever compared against, never output."""
    p = os.environ.get("STUDY_EXTRACT_STATUS_PATHS")
    out = []
    if p:
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                for ln in f:
                    ln = ln.strip()
                    if ln and not ln.startswith("#"):
                        out.append(ln)
        except OSError:
            pass
    return tuple(out)


def _home():
    return os.path.expanduser("~").rstrip("/") or "/"


def expand_home(p):
    h = _home()
    for v in ("${HOME}", "$HOME"):
        if p == v or p.startswith(v + "/"):
            return h + p[len(v):]
    if p == "~" or p.startswith("~/"):
        return h + p[1:]
    return p


def norm_path(path, cwd=None):
    """Absolute normalised form when it can be made (cwd joins a relative path); else the relative one."""
    path = expand_home(path)
    if not path.startswith("/") and isinstance(cwd, str) and cwd.startswith("/"):
        path = cwd.rstrip("/") + "/" + path
    return os.path.normpath(path) if path else path


def in_status_list(path, cwd, status_paths):
    if not status_paths:
        return False
    np = norm_path(path, cwd)
    h = _home()
    for e in status_paths:
        e = expand_home(e)
        if e.startswith("/"):
            if fnmatch.fnmatchcase(np, e):
                return True
            continue
        e = os.path.normpath(e)
        if np.startswith("/"):
            if fnmatch.fnmatchcase(np, h + "/" + e):
                return True
        elif fnmatch.fnmatchcase(np, e):     # a relative path with no cwd: match on the suffix
            return True
    return False


BG_RE = re.compile(r"/tasks/[^/]+\.output$")


def is_bg_output(path, cwd=None):
    np = norm_path(path, cwd)
    return bool(BG_RE.search(np)) or np.startswith("/tmp/claude-")


DDS_OPT_VALUE = ("--agent", "--workbook", "--project")


def _plain(args):
    return [a for a in args if not a.startswith("-")]


def _dds_plain(args):
    out, i = [], 0
    while i < len(args):
        a = args[i]
        if a in DDS_OPT_VALUE:
            i += 2
            continue
        if not a.startswith("-"):
            out.append(a)
        i += 1
    return out


TEST_WORDS = set("pytest vitest jest mocha tox rspec ctest".split())
SEARCH_WORDS = set("grep rg find ag fd".split())
STATUS_WORDS = set("uptime df free ps uname hostname".split())


def ssh_class(args):
    i, rest = 0, None
    while i < len(args):
        a = args[i]
        if a in SSH_ARG_OPTS:
            i += 2
        elif a.startswith("-"):
            i += 1
        else:
            rest = args[i + 1:]             # args[i] is the host
            break
    if not rest:
        return "other"
    w, a = bash_parse(" ".join(rest))      # the first real REMOTE command (cd, sudo, VAR= skipped)
    if not w:
        return "other"
    w = w.rsplit("/", 1)[-1]
    p = _plain(a)
    if w == "xlsx-deploy-box" or (w == "systemctl" and p[:1] and p[0] in (
            "restart", "start", "stop", "reload", "daemon-reload")):
        return "deploy"
    if w == "journalctl" or (w == "docker" and p[:1] == ["logs"]):
        return "logs"
    if w in ("tail", "cat", "less", "more", "head"):
        paths = [x for x in a if not x.startswith("-") and not x.isdigit()]
        if w == "tail" and any(x in ("-f", "-F") for x in a):
            return "logs"
        if any(x.endswith(".log") or x.startswith("/var/log") for x in paths):
            return "logs"
        return "other"
    if w == "git":
        return "git"
    if (w in ("npm", "pnpm", "yarn", "bun") and p[:1] and p[0] in ("test", "t")) or (
            w in ("npm", "pnpm", "yarn") and p[:2] and p[0] == "run" and p[1].startswith("test")):
        return "test"
    if w in ("npx", "node", "python3", "python", "uv") and any(
            x.rsplit("/", 1)[-1] in TEST_WORDS for x in a[:3]):
        return "test"
    if w in ("cargo", "go", "make") and p[:1] == ["test"]:
        return "test"
    if w in TEST_WORDS or (w != "test" and "test" in w and w not in CMDS):
        return "test"
    if w in SEARCH_WORDS:
        return "search"
    if (w == "systemctl" and p[:1] and p[0] in ("status", "is-active")) or w in STATUS_WORDS:
        return "status"
    return "other"


def _first_path(args):
    """First path argument of cat/head/tail, or a redirect marker."""
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-n", "-c"):
            i += 2
            continue
        if a == "<" and i + 1 < len(args):
            return args[i + 1]
        if not a.startswith("-") or a.startswith(">"):
            return a
        i += 1
    return None


def sub_class(w, args, status_paths=(), cwd=None):
    """A class word from the fixed list for the families in the card, else ''."""
    if w == "dev-manual":
        return "rules"
    if w == "builder-step":
        return "step"
    if w == "ssh":
        return ssh_class(args)
    if w == "gh":
        p = _plain(args)
        a0, a1 = (p + ["", ""])[:2]
        if a0 == "api":
            return "api"
        if a0 == "run" or (a0 == "pr" and a1 == "checks"):
            return "ci"
        if a0 == "pr" and a1 == "view":
            return "pr_view"
        return "other"
    if w in ("cat", "head", "tail"):
        path = _first_path(args)
        if path is None:
            return "other"
        if w == "cat" and (path.startswith(">") or (
                path.startswith("<<") and any(a.startswith(">") for a in args))):
            return "write"                  # a heredoc or redirect write, never a read
        if path.startswith("<<") or path.startswith(">"):
            return "other"
        if is_bg_output(path, cwd):
            return "bg_output"
        if in_status_list(path, cwd, status_paths):
            return "status_file"
        ext = path.rsplit(".", 1)[-1] if "." in path.rsplit("/", 1)[-1] else ""
        return "code" if ext in CODE_EXT else "other"
    if w == "linear-card":
        p = _plain(args)
        return p[0] if p and p[0] in ("get", "comment") else "other"
    if w == "datastash":
        p = _dds_plain(args)
        sub = p[0] if p else ""
        text = " ".join(args)
        if sub == "api":
            if "/inbox" in text:
                return "inbox"
            if STEPS_TAB.search(text):
                return "pt_step"
            return "api_get" if (p[1:2] or [""])[0].upper() == "GET" else "api_post"
        if sub == "status-set":
            return "status"
        if sub == "estimate":
            return "estimate"
        if sub in ("heartbeat", "step"):
            return "pt_step"
        return "other"
    if w in ("until", "while"):
        p = [a for a in args if a != "!"]
        first = p[0].rsplit("/", 1)[-1] if p else ""
        if first in ("grep", "test", "[", "[[", "cat", "tail", "head", "ls", "stat") and any(
                is_bg_output(x, cwd) for x in p[1:] if x.startswith(("/", "~", "$HOME", "${HOME}"))):
            return "bg_output"
        if first == "ssh":
            return "box"
        if first == "datastash":
            return "dds"
        if first in ("gh", "ci-wait"):
            return "ci"
        if first in ("grep", "test", "[", "[[", "cat", "tail", "head", "ls", "stat"):
            return "file"
        return "other"
    return ""


# ---- the extractor -------------------------------------------------------------------------
class FileCtx(object):
    def __init__(self, proj_key, sess_fallback, is_sub, sub_stem, launch_key):
        self.proj_key = proj_key
        self.sess_fallback = sess_fallback
        self.is_sub = is_sub
        self.sub_stem = sub_stem
        self.launch_key = launch_key
        self.first_ts = None
        self.last_ts = None
        self.agent_id = None
        self.pending = []         # rows with no time of their own, written at the file's end
        self.ncalls = 0           # tool calls seen so far in this file
        self.edit_seen = False
        self.out_seen = False


class Extractor(object):
    def __init__(self, salt, agent, since_ms=None):
        self.h0 = hmac.new(salt, digestmod=hashlib.sha256)
        al = agent.strip().lower() if isinstance(agent, str) else ""
        self.agent_cell = al if al in AGENTS else "a" + self.key("a", agent or "")
        self.since = since_ms
        self.status_paths = load_status_paths()
        self.cards = {}
        self.skipped_lines = 0
        self.skipped_types = {}
        self.sink = None
        self.day_bytes = {}
        self.hour_bytes = {}
        self.always_bytes = 0
        self.total_bytes = 0
        self.rows = 0
        self.files = 0

    def key(self, kind, raw):
        h = self.h0.copy()
        h.update((kind + "\0" + raw).encode("utf-8", "replace"))
        return h.hexdigest()[:KEY_LEN]

    def k(self, kind, raw):
        return self.key(kind, raw) if isinstance(raw, str) and raw else ""

    def labeled(self, prefix, kind, raw):
        return prefix + self.key(kind, raw if isinstance(raw, str) else "")

    # -- output of one row (a dict of cells) with its time
    def put(self, row, eff, fc=None):
        if eff is None and fc is not None:
            fc.pending.append(row)
            return
        line = ",".join(cell(row.get(c)) for c in COLUMNS) + "\n"
        n = len(line.encode("utf-8"))
        if self.since is not None and (eff is None or eff < self.since):
            return
        self.sink.write((str(-1 if eff is None else eff) + "\t" + line))
        self.rows += 1
        self.total_bytes += n
        if eff is None:
            self.always_bytes += n
        else:
            d = eff // 86400000
            self.day_bytes[d] = self.day_bytes.get(d, 0) + n
            hh = eff // 3600000
            self.hour_bytes[hh] = self.hour_bytes.get(hh, 0) + n

    def end_file(self, fc):
        for row in fc.pending:
            self.put(row, fc.first_ts if row.get("record_type") == "meta" else fc.last_ts)
        fc.pending = []

    # -- a meta.json
    def meta_row(self, meta, fc):
        r = {"agent": self.agent_cell, "project_key": fc.proj_key,
             "session_key": self.k("s", fc.sess_fallback), "record_type": "meta",
             "subagent_key": self.k("task", fc.agent_id or fc.sub_stem), "launch_key": fc.launch_key}
        r["parent_agent_key"] = self.k("task", meta.get("parentAgentId"))
        at = meta.get("agentType")
        if isinstance(at, str) and at:
            r["agent_type"] = at if at in AGENT_TYPES else self.labeled("x", "at", at)
        sd = nonneg(meta.get("spawnDepth"))
        r["spawn_depth"] = "" if sd is None else sd
        r["model"] = model_label(meta.get("model"))
        return r

    # -- a notification text
    def notif(self, text, r):
        head = text[:HEAD]
        r["notif_task_count"] = len(TAG_TASK.findall(head))
        m = TAG_TOOL.search(head)
        r["notif_tool_use_key"] = self.k("tu", m.group(1)) if m else ""
        m = TAG_TASK.search(head)
        if m:
            r["task_key"] = self.k("task", m.group(1))
        if "<result>" in text:
            r["notif_origin"] = "subagent"
        elif "<event>" in text:
            r["notif_origin"] = "monitor"
        elif TAG_TOOL.search(head):
            r["notif_origin"] = "bash"
        elif TAG_TASK.search(head):
            r["notif_origin"] = "other"
        else:
            r["notif_origin"] = "hook"
        m = TAG_STATUS.search(head)
        r["notif_status"] = "" if not m else (m.group(1) if m.group(1) in NOTIF_STATUS else "other")

    def record(self, d, fc):
        typ = d.get("type")
        if typ not in RECORD_TYPES:
            lab = typ if typ in KNOWN_SKIPPED else "other"
            self.skipped_types[lab] = self.skipped_types.get(lab, 0) + 1
            return
        ts = ts_ms(d.get("timestamp"))
        if ts is not None:
            if fc.first_ts is None:
                fc.first_ts = ts
            fc.last_ts = ts
        aid = d.get("agentId")
        if fc.is_sub and isinstance(aid, str) and aid and fc.agent_id is None:
            fc.agent_id = aid
        sid = d.get("sessionId")
        base = {"agent": self.agent_cell, "project_key": fc.proj_key, "record_type": typ,
                "session_key": self.k("s", sid if isinstance(sid, str) and sid else fc.sess_fallback),
                "launch_key": fc.launch_key, "ts_ms": "" if ts is None else ts}
        if fc.is_sub:
            base["subagent_key"] = self.k("task", aid if isinstance(aid, str) and aid else fc.sub_stem)
        base["record_key"] = self.k("r", d.get("uuid"))
        pu = d.get("parentUuid")
        base["parent_key"] = self.k("r", pu if isinstance(pu, str) and pu else d.get("logicalParentUuid"))
        base["is_sidechain"] = b01(d.get("isSidechain"))
        base["is_compact_summary"] = b01(d.get("isCompactSummary"))
        base["is_meta"] = b01(d.get("isMeta"))
        base["turn_origin"] = one_of(d.get("turnOrigin"), TURN_ORIGINS)
        ps = d.get("promptSource")
        og = d.get("origin")
        att = d.get("attachment") if typ == "attachment" and isinstance(d.get("attachment"), dict) else None
        if att is not None:
            if att.get("isMeta") is not None:
                base["is_meta"] = b01(att.get("isMeta"))
            if ps is None:
                ps = att.get("commandMode")
            if att.get("origin") is not None:
                og = att.get("origin")
        base["prompt_source"] = one_of(ps, PROMPT_SOURCES)
        base["origin_kind"] = one_of(og.get("kind") if isinstance(og, dict) else None, ORIGIN_KINDS)
        # sub types
        if typ == "system":
            base["subtype"] = one_of(d.get("subtype"), SUB_SYSTEM)
            base["duration_ms"] = "" if nonneg(d.get("durationMs")) is None else d.get("durationMs")
        elif typ == "queue-operation":
            base["subtype"] = one_of(d.get("operation"), SUB_QUEUE)
        elif att is not None:
            base["subtype"] = one_of(att.get("type"), SUB_ATTACH)
        msg = d.get("message") if typ in ("user", "assistant") and isinstance(d.get("message"), dict) else {}
        if typ == "assistant":
            mid = msg.get("id")
            base["message_key"] = self.k("m", mid)
            base["model"] = model_label(msg.get("model"))
            u = msg.get("usage")
            if isinstance(u, dict):
                for col, f in (("input", "input_tokens"), ("output", "output_tokens"),
                               ("cache_read", "cache_read_input_tokens"),
                               ("cache_creation", "cache_creation_input_tokens")):
                    v = nonneg(u.get(f))
                    base[col] = "" if v is None else v
                cc = u.get("cache_creation")
                if isinstance(cc, dict):
                    for col, f in (("cache_5m", "ephemeral_5m_input_tokens"),
                                   ("cache_1h", "ephemeral_1h_input_tokens")):
                        v = nonneg(cc.get(f))
                        base[col] = "" if v is None else v
        # background receipt data of a tool result
        tur = d.get("toolUseResult") if isinstance(d.get("toolUseResult"), dict) else None
        rec_task, receipt = "", "0"
        if tur is not None:
            for f in ("backgroundTaskId", "taskId", "agentId"):
                if isinstance(tur.get(f), str) and tur.get(f):
                    rec_task = self.k("task", tur[f])
                    break
            if tur.get("isAsync") is True or tur.get("backgroundTaskId") or tur.get("taskId"):
                receipt = "1"
        # blocks
        content = msg.get("content") if msg else None
        if typ == "attachment":
            blocks = [None]
        elif isinstance(content, str):
            blocks = [content]
        elif isinstance(content, list) and content:
            blocks = content
        else:
            blocks = [None]
        for i, blk in enumerate(blocks):
            r = dict(base)
            r["block_index"] = i
            text = None
            if typ == "attachment":
                p = att.get("prompt") if att is not None and att.get("type") == "queued_command" else None
                text = p if isinstance(p, str) else None
            elif isinstance(blk, str):
                r["block_type"] = "string"
                text = blk if typ == "user" else None
            elif isinstance(blk, dict):
                bt = blk.get("type")
                r["block_type"] = bt if bt in BLOCK_TYPES else "other"
                if bt == "text" and typ == "assistant" and not fc.out_seen:
                    fc.out_seen = True
                    r["first_out"] = "1"
                if bt == "text" and typ == "user" and isinstance(blk.get("text"), str):
                    text = blk["text"]
                elif bt == "tool_use":
                    self.tool_use(blk, r, fc, d.get("cwd"))
                elif bt == "tool_result":
                    r["tool_use_key"] = self.k("tu", blk.get("tool_use_id"))
                    r["is_error"] = b01(blk.get("is_error"))
                    r["bg_receipt"] = receipt
                    if rec_task:
                        r["task_key"] = rec_task
            elif blk is not None:
                r["block_type"] = "other"
            if text is not None and text.lstrip()[:18] == "<task-notification":
                self.notif(text.lstrip(), r)
            self.put(r, ts, fc if ts is None else None)

    def tool_use(self, blk, r, fc, cwd=None):
        name = blk.get("name")
        r["tool_use_key"] = self.k("tu", blk.get("id"))
        inp = blk.get("input") if isinstance(blk.get("input"), dict) else {}
        r["run_in_background"] = b01(inp.get("run_in_background"))
        fc.ncalls += 1
        first_calls = fc.ncalls <= RULES_CALLS
        if not isinstance(name, str) or not name:
            return
        canon = TOOLS_BY_LOWER.get(name.lower())
        if canon:
            r["tool_name"] = canon
        elif name.lower().startswith("mcp__"):
            parts = name.split("__")
            server = parts[1].lower() if len(parts) > 1 else ""
            if "datastash" in server:
                r["tool_name"] = "mcp:datastash"
            elif server == "xfa" or "xlsx-for-ai" in server:
                r["tool_name"] = "mcp:xfa"
            else:
                r["tool_name"] = "mcp:" + self.labeled("x", "t", name)
        else:
            r["tool_name"] = self.labeled("x", "t", name)
        if canon == "Bash":
            w, args = bash_parse(inp.get("command"))
            r["bash_cmd"] = "" if not w else (w if w in CMDS else self.labeled("x", "w", w))
            if w in CMDS:
                r["sub"] = sub_class(w, args, self.status_paths, cwd)
                text = " ".join(args)
                if w == "dev-manual" or (first_calls and w == "datastash" and "api" in args and
                                         RULES_TAB.search(text)):
                    r["rules_read"] = "1"
        elif canon in EDIT_TOOLS and not fc.edit_seen:
            fc.edit_seen = True
            r["first_edit"] = "1"
        elif canon in ("Agent", "Task"):
            p = inp.get("prompt")
            m = ROLE_RE.search(p[:3000]) if isinstance(p, str) else None
            if m and m.group(1).lower() in ROLES:
                r["role"] = m.group(1).lower()
            tid = blk.get("id")
            if isinstance(tid, str) and tid:
                for src in (inp.get("description"), p[:3000] if isinstance(p, str) else None):
                    cm = CARD_RE.search(src) if isinstance(src, str) else None
                    if cm:
                        self.cards.setdefault(self.key("tu", tid), cm.group(0))
                        break

    def file(self, path, proj, is_sub, stem, sess_dir):
        self.files += 1
        launch, meta = "", None
        if is_sub:
            try:
                with open(path[:-6] + ".meta.json", "r", encoding="utf-8", errors="replace") as mf:
                    meta = json.load(mf)
            except (OSError, ValueError, RecursionError):
                meta = None
            if not isinstance(meta, dict):
                meta = None
            if meta is not None:
                tid = meta.get("toolUseId")
                launch = self.k("tu", tid)
                cm = CARD_RE.search(str(meta.get("description", ""))[:2000])
                if cm and launch:
                    self.cards.setdefault(launch, cm.group(0))
        fc = FileCtx(self.k("p", proj), sess_dir if is_sub else stem, is_sub,
                     stem[6:] if stem.startswith("agent-") else stem, launch)
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except (ValueError, RecursionError):
                    self.skipped_lines += 1
                    continue
                if not isinstance(d, dict):
                    self.skipped_lines += 1
                    continue
                try:
                    self.record(d, fc)
                except RecursionError:
                    self.skipped_lines += 1
        if meta is not None:
            self.put(self.meta_row(meta, fc), None, fc)
        self.end_file(fc)


def default_roots():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return [os.path.join(base, "projects")]


def find_files(roots):
    """(path, project folder, is_sub, stem, session dir). Main files first, sorted."""
    out = []
    for root in roots:
        root = os.path.abspath(root)
        for dp, dn, fn in os.walk(root):
            dn.sort()
            for f in sorted(fn):
                if not f.endswith(".jsonl"):
                    continue
                p = os.path.join(dp, f)
                rel = os.path.relpath(p, root).split(os.sep)
                proj = rel[0] if len(rel) > 1 else os.path.basename(root)
                is_sub = "subagents" in rel[:-1]
                sess_dir = rel[-3] if is_sub and len(rel) >= 3 else ""
                out.append((p, proj, is_sub, f[:-6], sess_dir))
    out.sort(key=lambda x: (x[2], x[0]))
    return out


def parse_since(s):
    if not s:
        return None
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)$", s)
    v = ts_ms(s + "T00:00:00Z") if m else None
    if v is None:
        raise Fail("--since needs a date like 2026-03-11.")
    return v


def remove(p):
    try:
        os.remove(p)
    except OSError:
        pass


def extract(roots, agent, out, salt, since_ms=None, cap=DEFAULT_CAP, cards_out=None):
    """One read pass to out.rows.part, then one pass that applies the size trim. Returns a dict."""
    files = find_files(roots)
    if not files:
        raise Fail("No Claude Code session files were found.")
    ex = Extractor(salt, agent, since_ms)
    p1, p2 = out + ".rows.part", out + ".part"
    t0 = time.time()
    header = "#header-version=%d\n" % HEADER_VERSION + ",".join(COLUMNS) + "\n"
    hb = len(header.encode("utf-8"))
    res = {}
    try:
        with open(p1, "w", encoding="utf-8", newline="") as sink:
            ex.sink = sink
            for path, proj, is_sub, stem, sd in files:
                try:
                    ex.file(path, proj, is_sub, stem, sd)
                except OSError:
                    pass                    # an unreadable file is left out
        # trim
        start = None
        unit = None
        if hb + ex.total_bytes > cap and (ex.day_bytes or ex.hour_bytes):
            acc = hb + ex.always_bytes
            days = sorted(ex.day_bytes, reverse=True)
            fit = None
            for d in days:
                if acc + ex.day_bytes[d] > cap:
                    break
                acc += ex.day_bytes[d]
                fit = d
            if fit is not None:
                start, unit = fit * 86400000, "day"
            else:
                acc = hb + ex.always_bytes
                fit = None
                for h in sorted(ex.hour_bytes, reverse=True):
                    if fit is not None and acc + ex.hour_bytes[h] > cap:
                        break
                    acc += ex.hour_bytes[h]
                    fit = h
                start, unit = fit * 3600000, "hour"
        rows, nbytes, first, last = 0, hb, None, None
        with open(p1, "r", encoding="utf-8", newline="") as src, \
                open(p2, "w", encoding="utf-8", newline="") as dst:
            dst.write(header)
            for ln in src:
                eff_s, line = ln.split("\t", 1)
                eff = int(eff_s)
                if start is not None and eff >= 0 and eff < start:
                    continue
                dst.write(line)
                rows += 1
                nbytes += len(line.encode("utf-8"))
                if eff >= 0:
                    first = eff if first is None or eff < first else first
                    last = eff if last is None or eff > last else last
        os.replace(p2, out)
        if cards_out:
            fd = os.open(cards_out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", newline="") as cf:     # HOME ONLY: never upload this file
                cf.write("launch_key,card\n")
                for k2, v in sorted(ex.cards.items()):
                    cf.write("%s,%s\n" % (k2, v))
        res = {"rows": rows, "bytes": nbytes, "first": first, "last": last, "start": start,
               "unit": unit, "skipped": ex.skipped_lines, "types": ex.skipped_types,
               "files": ex.files, "secs": time.time() - t0, "cap": cap}
    finally:
        remove(p1)
        remove(p2)
        if not res:
            remove(out + ".part")
    return res


# ---- self-test: plants in a synthetic tree; nothing real is read --------------------------
def _selftest_tree(root):
    secret, email, path = "sk-ant-PLANTSECRET99", "plant.person@example.com", "/home/zqplant/private/x.txt"
    prompt, brief, card = "PLANTPROMPT wire money", "PLANTBRIEF launch", "XLS-9998"
    sess = "99999999-aaaa-bbbb-cccc-000000000001"
    proj = os.path.join(root, "projects", "-Users-zqplant-acmeplant")
    os.makedirs(os.path.join(proj, sess, "subagents"))

    def rec(typ, uuid, ts, **kw):
        r = {"type": typ, "uuid": uuid, "timestamp": ts, "sessionId": sess, "cwd": path}
        r.update(kw)
        return json.dumps(r)

    t = lambda s: "2026-03-10T10:00:%02d.000Z" % s
    usage = {"input_tokens": 3, "output_tokens": 5, "cache_read_input_tokens": 7}
    lines = [
        rec("user", "pu1", "2026-03-09T10:00:00.000Z", message={"role": "user", "content": " ".join([prompt, secret, email, path])}),
        rec("assistant", "pa1", t(1), message={"role": "assistant", "id": "msg_p1", "model": "claude-opus-5-5",
            "usage": usage, "content": [
                {"type": "text", "text": secret},
                {"type": "tool_use", "id": "toolu_p1", "name": "Bash",
                 "input": {"command": "cd /x && frobnicate-plant --k " + secret, "run_in_background": True}}]}),
        rec("assistant", "pa2", t(2), message={"role": "assistant", "id": "msg_p2", "model": "sk-model-" + secret,
            "usage": usage, "content": [{"type": "tool_use", "id": "toolu_p2", "name": "mcp__acmeplant__get",
            "input": {}}, ]}),
        rec("assistant", "pa3", t(3), message={"role": "assistant", "id": "msg_p3", "model": "claude-opus-5-5",
            "usage": usage, "content": [{"type": "tool_use", "id": "toolu_AGP", "name": "Agent",
            "input": {"description": card, "prompt": "ROLE: builder\ndds-step: %s\n%s" % (card, brief)}}]}),
        rec("user", "pu2", t(4), message={"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "toolu_p1", "content": secret, "is_error": True}]}),
        rec("user", "pu3", t(5), message={"role": "user", "content":
            "<task-notification><task-id>tk1</task-id><tool-use-id>toolu_p1</tool-use-id>"
            "<status>completed</status><result>%s</result></task-notification>" % secret}),
        rec("attachment", "pt1", t(6), attachment={"type": "queued_command", "commandMode": "prompt",
            "prompt": "<task-notification><task-id>b1</task-id><tool-use-id>toolu_p1</tool-use-id>"
                      "</task-notification>"}),
        rec("system", "ps1", t(7), subtype="turn_duration", durationMs=1500),
        rec("summary", "ps2", t(8), summary=secret),
        '{"type": "user", "uuid": "broken',
        "[" * 3000 + "]" * 3000,
    ]
    with open(os.path.join(proj, sess + ".jsonl"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    sub = [rec("assistant", "sa1", t(20), agentId="PLANTAG", message={"role": "assistant", "id": "msg_s1",
           "model": "claude-opus-5-5", "usage": usage, "content": [{"type": "text", "text": brief}]})]
    sd = os.path.join(proj, sess, "subagents")
    with open(os.path.join(sd, "agent-" + email + ".jsonl"), "w", encoding="utf-8") as f:
        f.write("\n".join(sub) + "\n")
    with open(os.path.join(sd, "agent-" + email + ".meta.json"), "w", encoding="utf-8") as f:
        json.dump({"toolUseId": "toolu_AGP", "agentType": "weird-" + secret, "spawnDepth": 1,
                   "description": brief + " " + card}, f)
    plants = [secret, email, path, prompt, brief, card, "zqplant", "acmeplant", "PLANT", "plant", "toolu_",
              "msg_p", sess, "frobnicate", "mcp__"]
    return plants


def _read_csv(p):
    with open(p, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    lines = text.splitlines()
    hdr = lines[1].split(",")
    return text, hdr, [dict(zip(hdr, ln.split(","))) for ln in lines[2:]]


def self_test():
    """Returns a list of failed check names (empty = pass). Never reads real logs or the real salt."""
    bad = []
    d = tempfile.mkdtemp(prefix="sx-self-")
    try:
        plants = _selftest_tree(d)
        roots = [os.path.join(d, "projects")]
        s1, s2 = os.urandom(32), os.urandom(32)
        outs = []
        for i, (salt, agent) in enumerate(((s1, "jane-doe"), (s1, "jane-doe"), (s2, "epm"))):
            o = os.path.join(d, "out%d.csv" % i)
            outs.append((o, extract(roots, agent, o, salt)))
        t1, hdr, rows = _read_csv(outs[0][0])
        t2 = _read_csv(outs[1][0])[0]
        t3, _, rows3 = _read_csv(outs[2][0])

        def chk(name, ok):
            if not ok:
                bad.append(name)

        low = t1.lower()
        chk("header version line", t1.startswith("#header-version=%d\n" % HEADER_VERSION))
        chk("columns", hdr == COLUMNS and len(COLUMNS) == 47)
        chk("sub holds class words only", all(r["sub"] in SUB_CLASSES | {""} for r in rows))
        chk("first_edit and first_out flags", sum(1 for r in rows if r["first_out"] == "1") == 2 and
            all(r["first_edit"] == "" and r["arm"] == "" for r in rows))
        chk("no planted text in the file", not any(p.lower() in low for p in plants))
        chk("same salt, same bytes", t1 == t2)
        chk("another salt, other keys", rows and rows3 and rows[0]["record_key"] != rows3[0]["record_key"])
        chk("no formula starters", not any(v[:1] in "-=+@" for r in rows for v in r.values() if v))
        hexk = re.compile(r"^[0-9a-f]{12}$")
        keycols = [c for c in COLUMNS if c.endswith("_key") and c != "agent"]
        chk("keys are 12 hex", all(not r[c] or hexk.match(r[c]) for r in rows for c in keycols))
        chk("no unsalted hash", not any(hashlib.sha256(x.encode()).hexdigest()[:12] in t1
                                        for x in ("pu1", "msg_p1", "toolu_p1", sess_name())))
        chk("unknown agent keyed", rows[0]["agent"].startswith("a") and "jane" not in t1)
        chk("known agent raw", all(r["agent"] == "epm" for r in rows3))
        two = [r for r in rows if r["record_key"] == _k(s1, "r", "pa1")]
        chk("two blocks, two rows", [r["block_index"] for r in two] == ["0", "1"])
        chk("usage raw on every row", all(r["input"] == "3" and r["cache_creation"] == "" for r in two))
        chk("bash first command keyed", two and two[1]["bash_cmd"] == "x" + _k(s1, "w", "frobnicate-plant"))
        chk("background bool", two and two[1]["run_in_background"] == "1")
        chk("role line", any(r["role"] == "builder" for r in rows))
        chk("unknown tool keyed", any(r["tool_name"] == "mcp:x" + _k(s1, "t", "mcp__acmeplant__get") for r in rows))
        chk("model label", all(r["model"] in ("", "opus", "other") for r in rows))
        chk("notification in a user record", any(r["notif_origin"] == "subagent" for r in rows))
        chk("notification in an attachment", any(r["record_type"] == "attachment" and r["notif_origin"] == "bash"
                                                 for r in rows))
        chk("launch key on subagent rows", any(r["launch_key"] == _k(s1, "tu", "toolu_AGP") and
                                               r["record_type"] == "assistant" for r in rows))
        chk("meta row", sum(1 for r in rows if r["record_type"] == "meta") == 1)
        chk("deep and broken lines skipped", outs[0][1]["skipped"] == 2)
        # the trim, with a small cap
        o = os.path.join(d, "trim.csv")
        r2 = extract(roots, "dev", o, s1, cap=1200)
        chk("trim keeps the newest only", r2["start"] is not None and r2["rows"] < outs[0][1]["rows"])
    except Exception:
        bad.append("self-test crashed")
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return bad


def sess_name():
    return "99999999-aaaa-bbbb-cccc-000000000001"


def _k(salt, kind, raw):
    return hmac.new(salt, (kind + "\0" + raw).encode("utf-8"), hashlib.sha256).hexdigest()[:KEY_LEN]


# ---- main ----------------------------------------------------------------------------------
def say(s):
    print(s)
    sys.stdout.flush()


def main(argv=None):
    ap = argparse.ArgumentParser(description="numbers-only extract of Claude Code logs")
    ap.add_argument("dirs", nargs="*")
    ap.add_argument("--logs", action="append", default=[], metavar="DIR", help="a logs folder; may repeat")
    ap.add_argument("--agent", default="dev")
    ap.add_argument("--out", default=None)
    ap.add_argument("--plain-csv", action="store_true", help="accepted; the output is always plain csv")
    ap.add_argument("--since", default=None)
    ap.add_argument("--cards", default=None)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        bad = self_test()
        if bad:
            say("SELF-TEST FAIL: " + "; ".join(bad))
            return 1
        say("SELF-TEST PASS")
        return 0
    say(NOTICE)
    try:
        bad = self_test()
        if bad:
            say("SELF-TEST FAIL: " + "; ".join(bad))
            say("Nothing was read or sent.")
            return 1
        say("SELF-TEST PASS")
        since = parse_since(a.since)
        roots = a.logs + a.dirs or default_roots()
        for r in roots:
            if not os.path.isdir(r):
                raise Fail("A logs folder was not found.")
        agent = a.agent or "dev"
        out = a.out or "study.csv"  # no agent name in a file name
        try:
            cap = int(os.environ.get("STUDY_EXTRACT_CAP_BYTES") or DEFAULT_CAP)
        except ValueError:
            cap = DEFAULT_CAP
        salt = get_salt(say)
        res = extract(roots, agent, out, salt, since, cap, a.cards)
    except Fail as e:
        say("Failed: %s" % e)
        return 2
    except Exception as e:
        say("Failed: %s" % type(e).__name__)
        return 2
    if res["skipped"]:
        say("Skipped %d lines that could not be read (invalid or too deeply nested)." % res["skipped"])
    if res["types"]:
        say("Records without a row, by label: " + ", ".join("%s %d" % kv for kv in sorted(res["types"].items())))
    if res["start"] is not None:
        mb = ("%g MB" % (res["cap"] / 1048576.0)) if res["cap"] >= 1048576 else "%d bytes" % res["cap"]
        when = day_str(res["start"]) if res["unit"] == "day" else hour_str(res["start"])
        say("Your file starts at %s: the newest data that fits under %s" % (when, mb))
    say("Wrote file %s: %d rows, %d bytes, from %s to %s, %d files read in %.1f s" % (
        os.path.basename(out), res["rows"], res["bytes"],
        day_str(res["first"]) if res["first"] is not None else "n/a",
        day_str(res["last"]) if res["last"] is not None else "n/a", res["files"], res["secs"]))
    say("Columns (%d): %s" % (len(COLUMNS), ", ".join(COLUMNS)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
