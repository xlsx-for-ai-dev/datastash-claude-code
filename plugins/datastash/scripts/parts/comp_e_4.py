# at each subagent stop and session end it reads this session's own Claude Code transcripts (the main one and its
# subagents' files) ON THIS COMPUTER and sends, per card, activity and model, the minutes, tool calls and token counts.
#
# On by default (owner 11-24, plugin 1.0.12): a folder that never chose sets the tabs up the way `datastash time-per-card
# on` does (at /datastash:install, else at its first hook) and is then on; `datastash time-per-card off` is kept for good. Privacy (plan section 3): no prompt, answer, file text, command text or path leaves this computer. Commands and
# paths are read here, in memory, only to pick the activity (and a short hash of a read target, kept in this computer's
# private state to tell a repeat lookup); only counts, minutes, model names, activity labels and card ids are sent. The
# split is by activity only, never by agent vs subagent.
#
# Activities (fixed local rules, first match): Edit/Write = coding; a test-runner command = testing; git commit or push,
# gh pr create/merge/ready, a lander or deploy = landing; a review subagent (its description says review) = reviewing for
# all its calls; Monitor, a wake-up or a `sleep`/datastash watch = wakes; a read (Read, Grep, Glob, a web read, a read-only
# shell command, an outside-tool lookup) of a target this session already read = lookups, else orienting; a shell command
# that writes a file (sed -i, a redirect, a script that writes) = coding; the rest (delegating, messages, other commands)
# = planning. A model turn's tokens go to its first tool call's activity (a turn with no tool call after a wake:
# wakes; else planning). Minutes are active time only: a model turn from its input (or its model request) to its last
# entry, and a tool from its call to its result (wall time, overlaps counted once); never the time before the person
# types, a tool waiting on the person (AskUserQuestion, ExitPlanMode, a permission prompt the person answered), a wait
# over 10 minutes before a model turn's first entry (a pause or a resume), nor a subagent's run in its parent. Burn takes
# whole minutes ({"inc": n} is whole numbers only); the rest of a minute is carried to the session's next send.
# The card: a subagent's description, else DATASTASH_CARD, else the git branch (an id like XLI-12), else "no card".
#
# Each send has an idempotency key from where it was read, so a retry never counts twice; each part is marked taken and
# the read offsets move only after datastash took the rows; a send left pending (a failed session-end send) is finished
# by the next session start or send of any session of that workbook. Burn rows are never folded or deleted now; a fold an
# older plugin cut short is finished, so each card reads the same totals. Every total, share and price a person reads is
# the engine's formula column.
# Never fails or slows a session: the hook starts a background run and returns at once.
TPC_USAGE = "usage: datastash time-per-card [on | off]   (time per card for this folder's agent; on by default)"
# {"projects": {folder: {"on": bool, "at": time, "by"?: "default"}}, "card_tabs": {wb: tab}, "default_tried": {folder: time}}
# A folder with no entry never chose (on by default, plugin 1.0.12); {"on": false} is the person's typed off, kept for good.
TPC_PATH = os.path.join(CONF, "time-per-card.json")
# The per-card tab: the card_tab ledger_feeds_setup answered at `on` ("Time per card" in a workbook set up since x-live #487,
# "Cards cost" in an older one), saved per workbook; "Cards cost" when none was saved (x-live also maps that name to "Time
# per card" in a newer workbook, so a send before the next `on` still lands).
TPC_BURN, TPC_CARDS = "Burn", "Cards cost"
TPC_PROGRESS = ("coding", "testing", "landing")
TPC_WAIT_SECONDS = 300.0
TPC_LOCK_SECONDS = 120.0
TPC_STEP = "-"
TPC_CARD_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2,10})-(\d{1,7})(?![0-9])")
TPC_NOT_CARD = {"alpha", "beta", "build", "bugfix", "chore", "deps", "dev", "develop", "feat", "feature", "fix", "hotfix",
                "main", "master", "patch", "pr", "prod", "rc", "rel", "release", "stage", "staging", "temp", "test",
                "tests", "tmp", "ver", "version", "wip"}
TPC_EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
TPC_READ_TOOLS = {"Read", "Grep", "Glob", "LS", "WebFetch", "WebSearch", "ToolSearch", "NotebookRead"}
TPC_WAKE_TOOLS = {"Monitor", "ScheduleWakeup", "TaskOutput"}
TPC_AGENT_TOOLS = {"Agent", "Task"}
# Active minutes only (PM ruling on review M1): a tool that waits on the person is never timed, nor a tool whose result
# says the person answered its permission prompt (permissionDecision.source "user_..."). A wait before a model turn's
# first entry longer than Claude Code's own model-request timeout (10 minutes) is a pause (a suspended, closed or resumed
# session), not work: it is left out. A measurement rule, not a data limit.
TPC_PERSON_TOOLS = {"AskUserQuestion", "ExitPlanMode"}
TPC_PAUSE_SECONDS = 600.0
TPC_FOLDED = ("folded_minutes", "folded_calls", "folded_tokens", "folded_progress_tokens", "folded_est_cost")
TPC_BURN_COUNTS = ("minutes", "calls", "tokens_in", "tokens_out", "cache_read", "cache_write", "retries")
TPC_TEST_RE = re.compile(
    r"(?:^|[\s/])(?:pytest|py\.test|vitest|jest|mocha|rspec|phpunit|tox|nox|xpm-vitest|unittest|go\s+test|cargo\s+test|"
    r"dotnet\s+test|deno\s+test|bun\s+test|playwright\s+test|mvn\s+(?:\S+\s+)*test|gradlew?\s+(?:\S+\s+)*test|"
    r"make\s+(?:\S+\s+)*(?:test|check)|(?:npm|pnpm|yarn)\s+(?:run\s+)?test|python3?\s+(?:-\S+\s+)*\S*test\S*\.py)(?:\s|$)")
TPC_LAND_RE = re.compile(r"\bgit\s+(?:-C\s+\S+\s+)?(?:commit|push|merge)\b|\bgh\s+pr\s+(?:create|merge|ready)\b|land-pr\b|"
                         r"\blander\b|\bdeploy")
TPC_WAKE_RE = re.compile(r"^\s*(?:sleep\s+\d|\S*(?:datastash|(?<![\w.-])dds)\s+(?:watch|listen|inbox)\b)")
TPC_EDIT_RE = re.compile(r"\bsed\s+(?:-\S*\s+)*-i|\bperl\s+-\S*i|\btee\b|\bpatch\b|\bgit\s+apply\b|"
                         r"(?<![0-9&>])>{1,2}\s*(?!/dev/null)[^&\s|>]|\.write(?:_text)?\(|open\([^)]*['\"][wa]")
TPC_READ_RE = re.compile(r"^\s*(?:cat|head|tail|less|grep|egrep|rg|find|ls|tree|wc|stat|file|jq|sort|uniq|cut|tr|awk|nl|"
                         r"column|comm|diff|cmp|du|df|date|pwd|which|type|basename|dirname|realpath|readlink|sha256sum|"
                         r"md5sum|sed\s+-n|git\s+(?:-C\s+\S+\s+)?(?:log|show|status|diff|blame|grep|ls-files|branch|"
                         r"rev-parse|remote|fetch|worktree\s+list|describe|tag\s+--list))(?:\s|$)")
TPC_NEUTRAL_RE = re.compile(r"^\s*(?:(?:cd|pushd|popd|export|set|true|echo|printf|:)(?:\s|$)|\d*>?\s*$|"
                            r"[A-Za-z_][A-Za-z0-9_]*=\S*\s*$)")


def tpc_card(text):
    """The first card id in a branch name or a description ("xli-378e" -> "XLI-378"), or None. Ids are letters, a dash
    and digits only, so a sent id never holds a wildcard or an operator."""
    for m in TPC_CARD_RE.finditer(text if isinstance(text, str) else ""):
        if m.group(1).lower() not in TPC_NOT_CARD:
            return f"{m.group(1).upper()}-{int(m.group(2))}"
    return None


def _tpc_hash(*parts):
    return hashlib.sha256("\0".join(str(p) for p in parts).encode("utf-8", "replace")).hexdigest()[:16]


def tpc_bash_kind(cmd):
    """("testing" | "landing" | "wakes" | "read" | None, read target) for one shell command, from its text in memory."""
    if not isinstance(cmd, str):
        return None, None
    segs = [s.strip() for s in _SEG_RE.split(cmd[:100000]) if s.strip() and not TPC_NEUTRAL_RE.match(s)]
    for kind, rx in (("testing", TPC_TEST_RE), ("landing", TPC_LAND_RE)):
        if any(rx.search(s) for s in segs):
            return kind, None
    if TPC_EDIT_RE.search(cmd[:100000]):
        return "coding", None
    if segs and all(TPC_WAKE_RE.search(s) for s in segs):
        return "wakes", None
    if segs and all(TPC_READ_RE.search(s) or lookup_shape(s) for s in segs):
        return "read", _tpc_hash("Bash", " ".join(cmd.split()))
    return None, None


def tpc_tool_kind(name, args):
    """(activity or "read", read target or None) for one tool call."""
    args = args if isinstance(args, dict) else {}
    if name in TPC_EDIT_TOOLS:
        return "coding", None
    if name in TPC_WAKE_TOOLS:
        return "wakes", None
    if name in TPC_AGENT_TOOLS:
        about = f"{args.get('description') or ''} {args.get('subagent_type') or ''}"
        return ("reviewing" if re.search(r"review", about, re.I) else "planning"), None
    if name in ("Bash", "PowerShell"):
        kind, target = tpc_bash_kind(args.get("command"))
        return kind or "planning", target
    if name in TPC_READ_TOOLS:
        what = next((args.get(k) for k in ("file_path", "notebook_path", "url", "pattern", "query", "path") if args.get(k)), "")
        return "read", _tpc_hash(name, what, args.get("path") or "", args.get("glob") or "")
    return "planning", None




class TpcReader:
    """One transcript file's new part, folded per (card, activity, model). Its state (open tool calls, read targets, the
    turn being read, the last input's time) carries over to the next read. Only numbers leave it."""

    def __init__(self, state, card_hint=None, review=False):
        self.st, self.card_hint, self.review = state, card_hint, review
        self.rows, self.cards = {}, {}

    @staticmethod
    def _span(r, ts):
        if ts is not None:
            r["first"] = ts if r.get("first") is None else min(r["first"], ts)
            r["last"] = ts if r.get("last") is None else max(r["last"], ts)
        return r

    def row(self, card, activity, model, ts):
        r = self.rows.setdefault((card, activity, model), {"minutes": 0.0, "calls": 0, "tokens_in": 0, "tokens_out": 0,
                                                           "cache_read": 0, "cache_write": 0, "retries": 0})
        return self._span(r, ts)

    def card_row(self, card, ts):
        return self._span(self.cards.setdefault(card, {"wakes": 0, "retries": 0}), ts)

    def card_of(self, e):
        return (self.card_hint or tpc_card(os.environ.get("DATASTASH_CARD", "")) or tpc_card(e.get("gitBranch"))
                or "no card")

    def activity(self, kind, target):
        if self.review:
            return "reviewing"
        if kind != "read":
            return kind
        seen = self.st.setdefault("seen", [])
        if target in seen:
            return "lookups"
        seen.append(target)
        return "orienting"

    def minutes(self, card, activity, model, secs, ts):
        if secs > 0:
            self.row(card, activity, model, ts)["minutes"] += secs / 60.0

    def mark(self, ts):
        """The latest input or model request so far; it never moves back (a compaction rewrites old times)."""
        if ts is not None:
            self.st["mark"] = ts if self.st.get("mark") is None else max(self.st["mark"], ts)

    def finish_turn(self):
        """The turn being read is complete (or the read ends): its tokens and its active time, from its input (or its
        model request) to its last entry. A wait before its first entry longer than TPC_PAUSE_SECONDS is a pause, left
        out."""
        t = self.st.pop("turn", None)
        if not t:
            return
        activity = t.get("activity") or ("reviewing" if self.review else "wakes" if t.get("wake") else "planning")
        r = self.row(t["card"], activity, t["model"], t.get("end"))
        for col, v in (t.get("usage") or {}).items():
            r[col] += v
        start, first, end = t.get("start"), t.get("first"), t.get("end")
        if first is not None and end is not None:
            secs = max(0.0, end - first)
            if start is not None and 0 <= first - start <= TPC_PAUSE_SECONDS:
                secs += first - start
            self.minutes(t["card"], activity, t["model"], secs, end)
        self.mark(end)

    def entry(self, e):
        if not isinstance(e, dict):
            return
        ts = _week_ts(e.get("timestamp"))
        if e.get("type") == "assistant":
            self.assistant(e, ts)
        elif e.get("type") == "user":
            if e.get("isCompactSummary") or e.get("isVisibleInTranscriptOnly"):
                return  # a compaction's summary carries an old prompt's time: not an input
            self.finish_turn()
            self.user(e, ts)
        elif e.get("type") == "api-request":
            self.mark(ts)  # a model request starts here (after a resume too): the turn's time starts at it at the latest

    def user(self, e, ts):
        st = self.st
        msg = e.get("message") if isinstance(e.get("message"), dict) else {}
        content = msg.get("content")
        results = [c for c in content if isinstance(c, dict) and c.get("type") == "tool_result"] if isinstance(content, list) else []
        if results:
            pd = e.get("permissionDecision") if isinstance(e.get("permissionDecision"), dict) else {}
            asked = str(pd.get("source") or "").startswith("user") or str(e.get("toolDenialKind") or "").startswith("user")
            for c in results:
                call = st.setdefault("open", {}).pop(str(c.get("tool_use_id")), None)
                if call is None:
                    continue
                if c.get("is_error") is True:
                    st["error"] = call["sig"]
                if ts is not None and call["timed"] and not asked:  # the person answered its prompt: not timed
                    since = max(call["ts"], st.get("until") or 0)
                    self.minutes(call["card"], call["activity"], call["model"], ts - since, ts)
                    st["until"] = max(st.get("until") or 0, ts)
            st["wake"] = False
        elif not e.get("isMeta"):
            origin = e.get("origin") if isinstance(e.get("origin"), dict) else {}
            st["wake"] = origin.get("kind") == "task-notification"
            if st["wake"]:
                self.card_row(self.card_of(e), ts)["wakes"] += 1
        self.mark(ts)

    def assistant(self, e, ts):
        st = self.st
        msg = e.get("message") if isinstance(e.get("message"), dict) else {}
        model = re.sub(r"[^A-Za-z0-9._:@/\-]", "", str(msg.get("model") or ""))[:80] or "unknown"
        if model == "synthetic":
            return
        mid = str(msg.get("id") or e.get("requestId") or e.get("uuid") or "")
        card = self.card_of(e)
        if (st.get("turn") or {}).get("id") != mid:
            self.finish_turn()
            if mid and mid in st.setdefault("done", []):
                t = None  # the rest of a turn already counted at an earlier read: its tool calls only
            else:
                u = msg.get("usage") if isinstance(msg.get("usage"), dict) else {}
                usage = {col: u[k] for col, k in (("tokens_in", "input_tokens"), ("tokens_out", "output_tokens"),
                                                  ("cache_read", "cache_read_input_tokens"),
                                                  ("cache_write", "cache_creation_input_tokens"))
                         if isinstance(u.get(k), int) and not isinstance(u.get(k), bool) and u[k] > 0}
                t = st["turn"] = {"id": mid, "card": card, "model": model, "usage": usage, "start": st.get("mark"),
                                  "first": ts, "end": ts, "wake": st.get("wake"), "activity": None}
                st["done"] = (st["done"] + [mid])[-50:]
        else:
            t = st["turn"]
            if ts is not None:
                t["end"] = ts if t.get("end") is None else max(t["end"], ts)
                t["first"] = ts if t.get("first") is None else t["first"]
        blocks = msg.get("content") if isinstance(msg.get("content"), list) else []
        for b in blocks:
            if not isinstance(b, dict) or b.get("type") != "tool_use":
                continue
            name = str(b.get("name") or "")
            args = b.get("input") if isinstance(b.get("input"), dict) else {}
            activity = self.activity(*tpc_tool_kind(name, args))
            r = self.row(card, activity, model, ts)
            r["calls"] += 1
            sig = _tpc_hash(name, json.dumps(args, sort_keys=True, default=str))
            if st.get("error") == sig:
                r["retries"] += 1
                self.card_row(card, ts)["retries"] += 1
            st["error"] = None
            st.setdefault("open", {})[str(b.get("id"))] = {"ts": ts or 0, "card": card, "activity": activity, "model": model,
                                                           "sig": sig, "timed": ts is not None and name not in TPC_AGENT_TOOLS
                                                           and name not in TPC_PERSON_TOOLS}
            if t is not None and t["activity"] is None:
                t["activity"] = activity


def tpc_read(path, fst, card_hint=None, review=False):
    """Read path's complete lines from fst["offset"]; returns (reader, new offset). fst (the file's state) is changed in
    place; the caller keeps it only once the rows were sent."""
    rd = TpcReader(fst, card_hint, review)
    off = int(fst.get("offset") or 0)
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            if f.tell() < off:
                off = 0  # the file was replaced: read it from the start
            f.seek(off)
            while True:
                line = f.readline()
                if not line.endswith(b"\n"):
                    break  # a line still being written: next time
                off += len(line)
                try:
                    rd.entry(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return rd, int(fst.get("offset") or 0)
    rd.finish_turn()
    return rd, off


def _tpc_iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t)) if isinstance(t, (int, float)) else None


def _tpc_projects_root():
    return os.path.realpath(os.path.join(CLAUDE_DIR, "projects"))


def tpc_files(transcript, sid):
    """[(path, card hint, review)] for this session: its main transcript and each of its subagents' files, only regular
    files of this user inside Claude Code's own projects folder."""
    root = _tpc_projects_root()
    out = []
    real = os.path.realpath(transcript) if isinstance(transcript, str) and transcript else ""

    def ok(p):
        try:
            s = os.lstat(p)
        except OSError:
            return False
        return stat.S_ISREG(s.st_mode) and s.st_uid == os.getuid() and os.path.realpath(p).startswith(root + os.sep)
    if real and ok(real):
        out.append((real, None, False))
        sub = os.path.join(os.path.dirname(real), sid or "", "subagents")
        try:
            names = sorted(os.listdir(sub)) if sid else []
        except OSError:
            names = []
        for n in names:
            p = os.path.join(sub, n)
            if not re.fullmatch(r"agent-[A-Za-z0-9_\-]{1,80}\.jsonl", n) or not ok(p):
                continue
            meta = read_json(p[:-len(".jsonl")] + ".meta.json", {})
            about = f"{meta.get('description') or ''} {meta.get('agentType') or ''}"
            out.append((os.path.realpath(p), tpc_card(str(meta.get("description") or "")), bool(re.search(r"review", about, re.I))))
    return out


def tpc_rows(readers, ended, main_card, now, carry=None):
    """The Burn and Cards cost rows for one send: Burn one row per (card, activity, model), Cards cost one per card, and
    the minutes carried to the next send. datastash's {"inc": n} adds whole numbers only, so Burn gets the whole minutes
    and the part of a minute left over is kept here for the next send of this session ({key: [card, activity, model,
    minutes]}); the session's last send (ended) rounds what is left to the nearest minute."""
    cards, merged = {}, {}
    carry = {k: v for k, v in (carry or {}).items() if isinstance(v, list) and len(v) == 4}

    def card(c):
        return cards.setdefault(c, {"card": c})
    for rd, new_sub in readers:
        for (c, activity, model), r in sorted(rd.rows.items()):
            m = merged.setdefault((c, activity, model), {k: 0 for k in TPC_BURN_COUNTS})
            for k in TPC_BURN_COUNTS:
                m[k] += r.get(k) or 0
            if r.get("first") is not None:
                m["first"] = r["first"] if m.get("first") is None else min(m["first"], r["first"])
                m["last"] = r["last"] if m.get("last") is None else max(m["last"], r["last"])
        for c, x in rd.cards.items():
            cr = card(c)
            for col in ("wakes", "retries"):
                if x[col]:
                    cr[col] = {"inc": (cr.get(col) or {}).get("inc", 0) + x[col]}
        if new_sub:
            cr = card(new_sub)
            cr["subagents"] = {"inc": (cr.get("subagents") or {}).get("inc", 0) + 1}
    if ended:  # the rest carried from earlier sends of this session goes out now
        for k, (c, activity, model, _) in carry.items():
            merged.setdefault((c, activity, model), {x: 0 for x in TPC_BURN_COUNTS})
    burn, left = [], {}
    for (c, activity, model), r in sorted(merged.items()):
        key = f"{c} / {TPC_STEP} / {activity} / {model}"
        total = r["minutes"] + float((carry.get(key) or [0, 0, 0, 0])[3] or 0)
        whole = int(math.floor(total + (0.5 if ended else 1e-9)))
        if not ended and total - whole > 1e-9:
            left[key] = [c, activity, model, round(total - whole, 6)]
        counts = {k: int(r[k]) for k in TPC_BURN_COUNTS if k != "minutes"}
        if whole <= 0 and not any(counts.values()):
            continue  # only part of a minute so far: it waits in the carry
        row = {"key": key, "card": c, "step": TPC_STEP, "activity": activity, "model": model, "minutes": {"inc": whole},
               **{k: {"inc": v} for k, v in counts.items()}}
        if r.get("first") is not None:
            row["first_seen"], row["last_seen"] = {"min": _tpc_iso(r["first"])}, {"max": _tpc_iso(r["last"])}
            cr = card(c)
            cr["first_seen"] = {"min": min(_tpc_iso(r["first"]), (cr.get("first_seen") or {}).get("min") or "9")}
            cr["last_seen"] = {"max": max(_tpc_iso(r["last"]), (cr.get("last_seen") or {}).get("max") or "")}
        burn.append(row)
    for key, v in carry.items():  # a key with no new lines this time keeps its carry
        if not ended and key not in left and (v[0], v[1], v[2]) not in merged:
            left[key] = v
    if ended:
        cr = card(main_card or "no card")
        cr["sessions"] = {"inc": 1}
        cr.setdefault("last_seen", {"max": _tpc_iso(now)})
    return burn, [cards[c] for c in sorted(cards)], left


def _tpc_state_path(sid):
    return os.path.join(STATE, f"tpc-{sid}.json")


def _tpc_card_tab(wb):
    """The per-card tab saved for this workbook at `on`, else "Cards cost"."""
    t = (_tpc_settings().get("card_tabs") or {}).get(str(wb or "").lower())
    return t if _tpc_card_tab_ok(t) else TPC_CARDS


def _tpc_card_tab_ok(t):
    return isinstance(t, str) and 0 < len(t) <= 100 and t == t.strip() and not any(ord(c) < 32 or ord(c) == 127 for c in t)


def _tpc_cards(client):
    return getattr(client, "cards_tab", None) or TPC_CARDS


def _tpc_fold_ready(client):
    """True only when Cards cost has every folded_* column (x-live #486). An older Cards cost tab is never folded: its
    Burn rows stay and are only added to, so no total can drop."""
    body = client.tool("ledger_rows_filter", {"workbook_id": client.wb, "tab": _tpc_cards(client), "where": {"ne": ["card", ""]},
                                              "columns": ["card", *TPC_FOLDED], "limit": 1}, "checking Cards cost", soft=True)
    return body is not None


def tpc_fold(client, keep, journal_path):
    """No new fold is ever started. Only a fold an older plugin
    cut short is finished (its journal: the folded_* cells are already written, so its Burn rows must go or that card
    would count twice). One fold per workbook at a time (a lock beside the journal). Returns the cards folded."""
    lock = open(journal_path + ".lock", "a")
    try:
        if fcntl is not None:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return []  # another send is finishing this workbook's fold now
        j = read_json(journal_path, None)
        if not (isinstance(j, dict) and isinstance(j.get("row"), dict) and isinstance(j.get("keys"), list)):
            return []
        if not _tpc_fold_ready(client):
            return []
        _tpc_fold_apply(client, j, journal_path)
        _drop(journal_path)
        return [j["row"].get("card")]
    finally:
        lock.close()


def _tpc_fold_apply(client, j, journal_path):
    """One card's fold, from its journal: the folded_* cells (only when none is set yet), then each Burn row deleted if it
    still holds what was folded; a row that took more since (another session) gives back only what was folded."""
    card = j["row"]["card"]
    now = client.filter(_tpc_cards(client), {"eq": ["card", card]}, pages=1)
    if not any(r.get(k) not in (None, "") for r in now for k in TPC_FOLDED):
        client.tool("ledger_rows_upsert", {"workbook_id": client.wb, "tab": _tpc_cards(client), "rows": [j["row"]], "key": "card",
                                           "idempotency_key": j["idem"]}, "folding a card")
    done = j.setdefault("done", [])
    snaps = j.get("snap") if isinstance(j.get("snap"), dict) else {}
    have = {r["key"]: r for r in client.filter(TPC_BURN, {"eq": ["card", card]}) if isinstance(r.get("key"), str)}
    gone, back = [], []
    for k in j["keys"]:
        if k in done or k not in have:
            continue
        snap = snaps.get(k)
        if not isinstance(snap, dict) or all(abs(_ci_num(have[k].get(c)) - _ci_num(v)) < 1e-9 for c, v in snap.items()):
            gone.append(k)
        else:
            back.append({"key": k, **{c: {"inc": -int(round(_ci_num(v)))} for c, v in snap.items() if int(round(_ci_num(v)))}})
    for i in range(0, len(gone), CI_PAGE):
        client.tool("ledger_rows_delete", {"workbook_id": client.wb, "tab": TPC_BURN, "keys": gone[i:i + CI_PAGE]},
                    "folding a card")
        done += gone[i:i + CI_PAGE]
        write_private(journal_path, json.dumps(j))
    for i in range(0, len(back), CI_PAGE):
        client.tool("ledger_rows_upsert", {"workbook_id": client.wb, "tab": TPC_BURN, "rows": back[i:i + CI_PAGE], "key": "key",
                                           "idempotency_key": f"{j['idem']}-back-{i // CI_PAGE}"}, "folding a card")
        done += [r["key"] for r in back[i:i + CI_PAGE]]
        write_private(journal_path, json.dumps(j))


def tpc_run(sid, transcript, ended, key, wb, now=None):
    """One send for this session: first any send of this workbook left pending (this session's, then other sessions'),
    then read what is new, send it, then fold if Burn is past the limit. Returns a summary."""
    now = time.time() if now is None else now
    path = _tpc_state_path(sid)
    lock = open(path + ".lock", "a")
    try:
        deadline = time.time() + TPC_LOCK_SECONDS
        while fcntl is not None:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.time() > deadline:
                    raise CiProblem("another send for this session is still running")
                time.sleep(0.5)
        state = read_json(path, {})
        first = "files" not in state  # XLI-1479: this session's first run reads nothing from before it
        files = state.setdefault("files", {})
        client = CiClient(key, wb, time.time() + TPC_WAIT_SECONDS)
        client.cards_tab = _tpc_card_tab(wb)

        def save():
            write_private(path, json.dumps(state))
        pend = state.get("pending")
        if isinstance(pend, dict):  # a send that did not finish: its parts not yet taken, same rows and keys, then its offsets
            _tpc_finish_pending(client, state, pend, save)
            files = state["files"]
        retried = tpc_retry_pending(client, wb, sid)
        new_files = json.loads(json.dumps(files))
        readers, main_card, sent = [], state.get("main_card"), {"burn": 0, "cards": 0}
        todo = tpc_files(transcript, sid)
        if not todo:  # no transcript of this user inside Claude Code's projects folder: nothing is read or sent
            real = os.path.realpath(transcript) if isinstance(transcript, str) and transcript else ""
            if first and real.startswith(_tpc_projects_root() + os.sep):  # not there yet: a new session, read from its start
                files[real] = {"offset": 0}
                save()
            return dict(sent, folded=[], fold_problem=None, retried=retried)
        for p, hint, review in todo:
            if first and p not in new_files:  # a file already there at the first run starts at its end (no backfill)
                try:
                    new_files[p] = {"offset": os.path.getsize(p)}
                except OSError:
                    pass
            fst = new_files.setdefault(p, {"offset": 0})
            start = int(fst.get("offset") or 0)
            rd, off = tpc_read(p, fst, hint, review)
            fst["offset"] = off
            new_sub = None
            if p != os.path.realpath(transcript) and not fst.get("counted") and (rd.rows or off):
                fst["counted"] = True
                new_sub = hint or (sorted(rd.rows)[0][0] if rd.rows else "no card")
            if p == os.path.realpath(transcript) and rd.rows:
                main_card = max(rd.rows.items(), key=lambda kv: kv[1].get("last") or 0)[0][0]
            readers.append((rd, new_sub))
            fst["read_from"] = start
        burn, cards, carry = tpc_rows(readers, ended, main_card, now, state.get("carry"))
        tag = "tpc-" + _tpc_hash(sid, json.dumps(sorted((p, f.get("read_from"), f.get("offset")) for p, f in new_files.items())),
                                 bool(ended))
        pend = {"tag": tag, "wb": wb, "burn": burn, "cards": cards, "files": new_files, "carry": carry, "done": []}
        if burn or cards:
            state["pending"] = pend
            save()
            _tpc_send(client, pend, save)
            sent = {"burn": len(burn), "cards": len(cards)}
            est_after_send(client, cards, {"workbook_id": wb}, now)  # XLI-426: a card an agent started gets its estimate
        state.pop("pending", None)
        state["files"], state["main_card"], state["carry"] = new_files, main_card, carry
        save()
        folded, fold_problem = [], None
        if burn:
            try:
                folded = tpc_fold(client, {c["card"] for c in cards}, os.path.join(STATE, f"tpc-fold-{wb}.json"))
            except CiProblem as e:  # the rows are sent; the fold is tried again at the next send
                fold_problem = str(e)
        return dict(sent, folded=folded, fold_problem=fold_problem, retried=retried)
    finally:
        lock.close()


def _tpc_finish_pending(client, state, pend, save):
    """Send what is left of a pending send, then move its offsets and carry into the state and drop it."""
    _tpc_send(client, pend, save)
    state["files"] = pend.get("files") if isinstance(pend.get("files"), dict) else state.get("files") or {}
    if isinstance(pend.get("carry"), dict):
        state["carry"] = pend["carry"]
    state.pop("pending", None)
    save()


def tpc_retry_pending(client, wb, own_sid):
    """Other sessions' sends to this workbook left pending (a session-end send that failed has no later hook of its own):
    each is finished under that session's own lock, skipped while that session's run holds it. Parts already taken are
    never sent again. A problem stops the retries for now (the next send tries again). Returns how many were finished."""
    n = 0
    try:
        names = sorted(os.listdir(STATE))
    except OSError:
        return 0
    for name in names:
        m = re.fullmatch(r"tpc-(" + SID_RE + r")\.json", name)
        if not m or m.group(1) == own_sid or m.group(1).startswith("fold-"):
            continue
        path = os.path.join(STATE, name)
        p = read_json(path, {}).get("pending")
        if not isinstance(p, dict) or p.get("wb") != wb:
            continue
        lock = open(path + ".lock", "a")
        try:
            if fcntl is not None:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    continue
            st = read_json(path, {})  # again, under its lock
            p = st.get("pending")
            if not isinstance(p, dict) or p.get("wb") != wb:
                continue
            try:
                _tpc_finish_pending(client, st, p, lambda st=st, path=path: write_private(path, json.dumps(st)))
            except CiProblem:
                break
            n += 1
        finally:
            lock.close()
    return n


def _tpc_send(client, pend, save):
    """The pending send's parts not taken yet, in order. Each part is marked done (and saved) once datastash took it, so
    a retry, however late (past the idempotency window too), never sends a part twice."""
    done = pend.setdefault("done", [])
    parts = [(f"b-{i // CI_PAGE}", TPC_BURN, "key", pend["burn"][i:i + CI_PAGE]) for i in range(0, len(pend.get("burn") or []), CI_PAGE)]
    parts += [(f"c-{i // CI_PAGE}", _tpc_cards(client), "card", pend["cards"][i:i + CI_PAGE])
              for i in range(0, len(pend.get("cards") or []), CI_PAGE)]
    for pid, tab, keycol, rows in parts:
        if pid in done:
            continue
        client.tool("ledger_rows_upsert", {"workbook_id": client.wb, "tab": tab, "rows": rows, "key": keycol,
                                           "idempotency_key": f"{pend['tag']}-{pid}"}, f"writing {tab}")
        done.append(pid)
        save()


class TpcUnreadable(Exception):
    """time-per-card.json is there but can't be read, parsed, or has an unexpected shape: every folder counts as chose off
    for this run, no default is applied and nothing rewrites the file (fail closed, plugin 1.0.12 review)."""


_TPC_UNREADABLE = []  # why the latest read of the file failed in this run, for the one log line


def _tpc_read():
    """(settings, None) from a file read cleanly (a missing file reads as empty: nobody chose), else (None, why)."""
    try:
        with open(TPC_PATH, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return {"projects": {}}, None
    except OSError as e:
        return None, f"can't be read ({type(e).__name__})"
    try:
        s = json.loads(raw.decode("utf-8"))
    except ValueError:
        return None, "is not valid JSON" if raw.strip() else "is empty"
    if not isinstance(s, dict) or not isinstance(s.get("projects"), dict):
        return None, "has an unexpected shape"
    if any(not isinstance(v, dict) or not isinstance(v.get("on"), bool) for v in s["projects"].values()):
        return None, "has an unexpected shape"
    if any(k in s and not isinstance(s[k], dict) for k in ("card_tabs", "default_tried")):
        return None, "has an unexpected shape"
    return s, None


def _tpc_settings():
    """The settings read cleanly, or a view where nothing is set (callers that decide on or off use tpc_choice)."""
    s, why = _tpc_read()
    _TPC_UNREADABLE[:] = [] if why is None else [why]  # the latest read decides
    if why is not None:
        return {"projects": {}, "unreadable": why}
    return s


def tpc_unreadable_line():
    """The one plain log line for a run that found the settings file unreadable, or None."""
    if not _TPC_UNREADABLE:
        return None
    return (f"time per card: the settings file time-per-card.json {_TPC_UNREADABLE[0]}, so time per card was left off "
            f"for every folder in this run and the file was not changed")


def tpc_choice(folder):
    """This folder's own choice: "on", "off", or None when nobody chose here (plugin 1.0.12: on by default). An unreadable
    or odd settings file means "off" for every folder (fail closed)."""
    s = _tpc_settings()
    if "unreadable" in s:
        return "off"
    got = s["projects"].get(os.path.realpath(folder))
    if got is None:
        return None
    return "on" if got["on"] is True else "off"


def tpc_is_on(folder):
    """On unless the folder chose off: a typed `off` is kept for good (owner 11-24: time per card ships on)."""
    return tpc_choice(folder) != "off"


def _tpc_update(fn):
    """Read, change and write the settings under one lock, so a typed choice and a default never overwrite each other.
    The write is atomic (a temp file, then a rename), so a crash or a reader never sees half a file. A file that can't be
    read cleanly is never rewritten: TpcUnreadable."""
    ensure_dirs()
    lock = open(TPC_PATH + ".lock", "a")
    try:
        if fcntl is not None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        s = _tpc_settings()
        if "unreadable" in s:
            raise TpcUnreadable(s["unreadable"])
        out = fn(s)
        write_private(TPC_PATH, json.dumps(s))
        return out
    finally:
        lock.close()


def _tpc_setup(agent, key):
    """ledger_feeds_setup services ["burn"] (tabs Burn, Time per card and Prices): (feed, None) or (None, why not)."""
    try:
        is_err, body = mcp_tool(key, "ledger_feeds_setup", {"workbook_id": agent["workbook_id"], "services": ["burn"]})
    except (OSError, ValueError, ApiError, httpclient.HTTPException) as e:
        return None, f"datastash can't be reached ({ci_clean(e, 120)})"
    feed = next((f for f in body.get("feeds") or [] if isinstance(f, dict) and f.get("service") == "burn"), {})
    if is_err or feed.get("ok") is not True:
        return None, f"the tabs were not set up ({ci_clean(feed.get('message') or body.get('message') or body.get('code'), 200)})"
    return feed, None


def _tpc_save_tab(s, agent, feed):
    if _tpc_card_tab_ok(feed.get("card_tab")):  # the per-card tab this workbook has (x-live #487)
        tabs = s.get("card_tabs") if isinstance(s.get("card_tabs"), dict) else {}
        tabs[str(agent["workbook_id"]).lower()] = feed["card_tab"]
        s["card_tabs"] = tabs


TPC_DEFAULT_RETRY = 3600.0  # a default set-up that failed is tried again at most once an hour


def tpc_default_due(folder):
    """True when this folder never chose and its tabs are not set up yet (and no set-up failed in the last hour)."""
    folder = os.path.realpath(folder)
    if tpc_choice(folder) is not None:
        return False
    tried = (_tpc_settings().get("default_tried") or {}).get(folder)
    return not isinstance(tried, (int, float)) or time.time() - tried >= TPC_DEFAULT_RETRY


def tpc_default_on(folder, agent, key):
    """The default for a folder that never chose: set the tabs up as `on` does, then save it as on (by default). A
    choice typed meanwhile wins. (True, None) when it is on now, else (False, why not)."""
    folder = os.path.realpath(folder)
    choice = tpc_choice(folder)
    if _TPC_UNREADABLE:
        return False, tpc_unreadable_line()
    if choice is not None:
        return choice == "on", None
    feed, why = _tpc_setup(agent, key)

    def save(s):
        # The default only adds a new folder entry; it never rewrites or drops one that is there.
        if folder in s["projects"]:
            return s["projects"][folder]["on"] is True  # the person chose meanwhile: theirs stands
        if feed is None:
            tried = s.get("default_tried", {})
            tried[folder] = int(time.time())
            s["default_tried"] = tried
            return False
        s["projects"][folder] = {"on": True, "at": int(time.time()), "by": "default"}
        if str(agent["workbook_id"]).lower() not in s.get("card_tabs", {}):
            _tpc_save_tab(s, agent, feed)
        return True

    try:
        on = _tpc_update(save)
    except TpcUnreadable:
        return False, tpc_unreadable_line()
    return on, (None if on else why or "the folder chose off")
