def jobs_hook(inp):
    """The hook entry (SessionStart, SubagentStart, SubagentStop, Stop): the AI-only board at a session start, else ""."""
    if isinstance(inp, dict) and inp.get("hook_event_name") == "SubagentStop":
        try:  # XLI-1139b: the helper's step row gets its end (behind the process-steps flag; fails open)
            helper_finish(inp)
        except Exception:  # noqa: BLE001
            pass
    try:  # XLI-1172c: the handback's report checks (flag only)
        report_check(inp)
    except Exception:  # noqa: BLE001
        pass
    who = _jobs_who(inp)
    if who is None:
        return ""
    agent, folder = who
    now, ev = time.time(), inp.get("hook_event_name")
    if ev == "SessionStart":
        return _jobs_start(agent, now, inp)
    if ev == "SubagentStart":
        _jobs_sub_start(agent, folder, inp, now)
    elif ev == "SubagentStop":
        _jobs_sub_stop(agent, folder, inp, now)
        _jobs_in_flight(agent, folder, inp, now)
    elif ev == "Stop":
        _jobs_in_flight(agent, folder, inp, now)
    return ""


def cmd_jobs(args):
    """`datastash jobs`: this folder's agent's open jobs, the same words the session start gives (changes nothing). The
    hook entry (`hook`) is run by Claude Code; `clean-tab` by the plugin itself."""
    sub = args[0] if args else ""
    if sub == "hook":
        inp = hook_input()
        try:
            text = jobs_hook(inp)
        except Exception:  # noqa: BLE001 a hook never fails a session
            text = ""
        if text and inp.get("hook_event_name") == "SessionStart":
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))
        return 0
    if sub == "clean-tab":
        return _jobs_clean_tab(args[1:])
    if sub:
        print(JOBS_USAGE)
        return 1
    who = _jobs_who({"cwd": os.getcwd()})
    if who is None:
        print("datastash jobs: this folder has no datastash agent of its own (or it is off here); nothing to show")
        return 1
    agent, _folder = who
    running, died, _fin = jobs_board(agent, mark=False)
    print(jobs_board_text(running, died) or "datastash jobs: no open subagents or background commands for this agent.")
    return 0


# --- XLI-426: experience-based time estimates ("Uses your data. Good from day one, better every week.").
# One best estimate per card, from the account's OWN finished work, with how many cards it rests on (XLI-451: or "not
# enough data yet" when too few cards, never a made-up number); it never shows how it was made. The work it learns from:
#   - the account's Time per card tab (every agent's cards, the engine's minutes per card), and
#   - from day one the look-back: the Claude Code sessions already on this computer, read here in memory with time per
#     card's own active-minutes rules (TpcReader, unchanged; only numbers leave the reader and nothing is sent by it).
#     A file counts only when every folder it worked in is on (never a folder the person left off, never one whose time
#     per card is off; a subagent only when its session counts too), checked at every use. Its card: the subagent's
#     description, else the session's git branch, else (a subagent only) the card its first prompt names: the order time
#     per card uses (DATASTASH_CARD > git branch), with the prompt last. Today's DATASTASH_CARD is never put on past work.
# A card's work comes in stages (its stretches more than EST_STAGE_GAP_HOURS apart); each stage keeps its shape: the
# parts its edits touched (the server, the plugin, or both). XLI-451: one sample is one finished CARD (no work in the
# last EST_ACTIVE_HOURS, or marked done), its whole time: every stage, PR and session, subagents included, and the
# account's Time per card minutes when they are more (other computers and agents). The figure is the recency-weighted
# typical finished card (half the weight every EST_HALF_LIFE_DAYS) of the same shape when there are enough (else of
# all); a card already at work rests only on cards that took longer than it has so far. Fewer than EST_MIN_CARDS cards:
# "not enough data yet", never a made-up number; a wide spread shows its range. A new card's shape is what the agent read
# on it (--parts); a card at work has its own.
# The Estimates tab (x-live burn preset, the name burn setup answers as estimates_tab; null: none of ours, so nothing is
# written there) keeps the estimate once and, once the card is done, its actual (its Time per card minutes) and when.
# The person's cards: only after their own typed **DDS estimates on** (kept for the whole account on datastash), each
# estimated card gets ONE comment titled "DDS Development Time Estimate", edited in place, with this computer's own tracker
# login (gh, LINEAR_API_KEY, JIRA_*); the actual and difference are added once the card is done.
EST_TZ_LINE = "Times show in this computer's time zone; set DATASTASH_TZ (like America/New_York) to use another."
EST_USAGE = ("usage: datastash estimate [CARD[=server|plugin|both] ...] [--parts server|plugin|both] [--lists] [--local] | "
             "estimate done CARD ... | estimate report [--weeks N]   (one best estimate per card from your own finished cards; several cards: a total and "
             "a done-around time in your own time; no card: the cards in progress; CARD=parts or --parts: what a new card "
             "will change, so it rests on cards like it, kept for the card; --lists: your tracker's build lists; done: "
             "record a finished card's actual; report: estimate vs actual per week). A list's total counts the lanes your live helpers run and lands the list as one "
             "batch. " + EST_TZ_LINE)
EST_HALF_LIFE_DAYS = 3.0  # how a team builds changes fast: newer cards weigh more
EST_STAGE_GAP_HOURS = 3.0  # a card's work this far apart is a new stage
EST_PRECLAIM_MINUTES = 180.0  # XLI-455: at most this much lead-in time before a card's first entry counts for it
EST_MIN_STAGE_MINUTES = 20.0  # less than this was only a look at the card, not work on it
EST_ACTIVE_HOURS = 24.0  # a card worked on this recently is in progress
EST_MIN_CARDS = 5  # XLI-451: fewer finished cards than this to rest on: "not enough data yet", no number
EST_WIDE = 2.0  # XLI-451: the middle half of those cards this far apart (high / low): the range is shown
EST_V2_AT = 1795910400  # XLI-451 (2026-11-29T00:00Z, after the 1.0.48 release): any estimate stored before it, by
# 1.0.47 or earlier (rows record no version), is made again while the card is not done
EST_CACHE_VERSION = 3  # 2: each file keeps the parts its edits touched; 3: every cwd, nothing kept from left-off folders
EST_PARTS = ("server", "plugin", "both", "box", "site")  # XLS-13334: box and site cards are kinds of their own too
EST_LOOKBACK_PATH = os.path.join(STATE, "estimates-lookback.json")
EST_DONE_PATH = os.path.join(STATE, "estimates-done.json")  # cards an agent marked done here: {card: time}
EST_TABS_PATH = os.path.join(STATE, "estimates-tabs.json")  # per workbook: the estimates tab burn setup answered
EST_ASKED_DIR = os.path.join(STATE, "estimates-asked")  # one marker per session: the unanswered ask, once a session
EST_TAB_RECHECK = 86400.0
EST_PATH = "/api/v1/agent/estimates"
EST_COMMENT_TITLE = "DDS Development Time Estimate"
EST_ASK = "Put estimates on your cards? Type **DDS estimates on** (or **DDS estimates off**)."
EST_ONOFF_RE = re.compile(r"\s*(?:dds|datastash)\s+estimates\s+(on|off)\s*[.!]?\s*", re.I)
EST_ONOFF_KINDS = ("estimates_on", "estimates_off")
EST_ON_SAYING = "Turning estimates on your cards on."
EST_OFF_SAYING = "Turning estimates on your cards off."
EST_ON_DONE = f"Estimates on your cards: on. Each card gets one \"{EST_COMMENT_TITLE}\" comment, kept up to date."
EST_OFF_DONE = "Estimates on your cards: off. Nothing more is written on your cards."
EST_ONOFF_NO_LOGIN = "Not done: this computer is not signed in to datastash. Type **dds sync you@email.com** first."
EST_ONOFF_FAILED = "Not done: datastash could not save it just now. Type it again in a minute."
# XLI-497 step 1: while datastash says estimates are off (its GET answers estimates: "off"), the plugin shows only this
# line: no figures, no Estimates rows, no card comments, no C23 in the checklist. Its last answer is kept on this computer.
EST_OFF_LINE = "Time estimates are off for now while we improve them."
EST_STATE_PATH = os.path.join(STATE, "estimates-state.json")  # datastash's last answer: {"off": bool, "at": time}
EST_OFF_ITEMS = ("C23",)  # the checklist items that are not shown, written or pinged while estimates are off
EST_OFF_RULE = ("time estimates are off for now. Answer how-long questions without `datastash estimate` (do not run it); "
                "if you give a time, say it is your own rough guess.")
EST_TYPED_RE = re.compile(r"\s*(?:dds|datastash)\s+estimates?\s+((?:#?[A-Za-z][A-Za-z0-9]{1,9}-\d{1,7}|[\w.-]+/[\w.-]+#\d{1,9}|#\d{1,9})"
                          r"(?:[\s,]+(?:#?[A-Za-z][A-Za-z0-9]{1,9}-\d{1,7}|[\w.-]+/[\w.-]+#\d{1,9}|#\d{1,9}))*)\s*[.?!]*\s*", re.I)
EST_HOW_LONG_RE = re.compile(r"\b(how long|how much (?:more |longer )?time|time estimate|estimate[sd]?\b|\beta\b|done by when|"
                             r"when will (?:it|this|that|they|we|you)\b.{0,40}\b(?:be )?(?:done|ready|finished)|how many hours)", re.I)
EST_LIST_RE = re.compile(r"\b(build list|card list|list of cards|(?:list|show|plan) (?:the |my |our )?(?:next |open |remaining )?cards"
                         r"|cards (?:left|to build|next)|what'?s (?:next|left)|what is (?:next|left)|work plan|build plan|roadmap)", re.I)
# A card id as written in a prompt (capitals, as in XLI-417); never a word that only looks like one.
EST_PROMPT_ID_RE = re.compile(r"(?<![\w/.-])([A-Z][A-Z0-9]{1,9})-(\d{1,7})(?![\w-])")
EST_NOT_PREFIX = {"PLUGIN", "WT", "DEPLOY", "CLAUDE", "UTF", "SHA", "ISO", "RFC", "CVE", "HTTP", "TLS", "AES", "GPT", "LLM",
                  "API", "MCP", "PR", "CARD", "STEP", "ROUND", "RELEASE", "REVIEW", "MODE", "QA", "LIVE", "ONBOARDING", "SHARD",
                  "XPM", "EPM", "SPM", "PM"}
EST_RULE = ("answer every \"how long\" from `datastash estimate <card ids>` (one best estimate per card from this account's "
            "own finished cards; several cards also give a total and a done-around time; no card: the cards in progress). "
            "Say its lines as printed, a range or \"not enough data yet\" too; never your own guess, never how it was made. Whenever you write or show a build list, "
            "run it on every card id of the list first and show each card's estimate inline, the total and done-around time "
            "at the end. When a card is done, run `datastash estimate done <card>`. Name what each new card will change as "
            "CARD=server, CARD=plugin or CARD=both (one call for a whole list gives each card the same figure as alone).")
# --- XLI-428: lists give each card its own figure; done-around in the person's own time; DDS estimate recalc.
EST_PARTS_PATH = os.path.join(STATE, "estimates-parts.json")  # the parts each card was last named with: {card: parts}
EST_RECALC_PATH = os.path.join(STATE, "estimates-recalc.json")  # per agent: {"since", "at", "how", "setup"}
EST_RECALC_DAYS = 30.0  # each agent's own recalc: learning starts fresh this often by itself
EST_RECALC_OLD_WEIGHT = 0.1  # a card finished before the agent's recalc counts this much (never deleted)
EST_RECALC_KIND = "estimates_recalc"
EST_RECALC_RE = re.compile(r"\s*(?:dds|datastash)\s+estimates?\s+recalc(?:\s+since\s+(\S{3,12}))?\s*[.!]?\s*", re.I)
EST_RECALC_SAYING = "Starting estimates fresh."
EST_RECALC_DONE = "Estimates start fresh from {day}. Older cards still count, much less."
EST_RECALC_BAD_DATE = ("Not done: that date is not one I can use. Type **DDS estimate recalc since YYYY-MM-DD** (today or "
                       "earlier), or **DDS estimate recalc** for today.")
EST_RECALC_FAILED = "Not done: this computer could not save it just now. Type it again in a minute."
EST_SETUP_CHANGED = "Your setup changed. Type **DDS estimate recalc** to start estimates fresh."
EST_SETUP_KEYS = ("claude_code", "model", "plugins", "subagents")
EST_DEFAULT_ZONE = "UTC"  # XLI-427: a computer on UTC shows UTC, labelled (datastash keeps no account time zone)
EST_UTC_NAMES = ("UTC", "UCT", "Universal", "Zulu", "Etc/UTC", "Etc/UCT", "Etc/Universal", "Etc/Zulu")


class _EstReader(TpcReader):
    """Time per card's own reader (its minutes rules, unchanged), with the look-back's card for a past session: the
    subagent's description, else the session's git branch, else the card the subagent's first prompt names. Today's
    DATASTASH_CARD belongs to this session only, so it is never put on past work."""

    def __init__(self, state, card_hint=None, prompt_card=None):
        super().__init__(state, card_hint, False)
        self.prompt_card = prompt_card

    def card_of(self, e):
        return self.card_hint or tpc_card(e.get("gitBranch")) or self.prompt_card or "no card"


def est_prompt_card(path):
    """The card a subagent was started for: the id its first prompt names most often, written as an id (capitals); None
    when it names none. Read here in memory; nothing of the prompt is kept."""
    try:
        with open(path, "rb") as f:
            for _ in range(50):
                line = f.readline()
                if not line:
                    return None
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(e, dict) or e.get("type") != "user":
                    continue
                msg = e.get("message") if isinstance(e.get("message"), dict) else {}
                c = msg.get("content")
                text = c if isinstance(c, str) else " ".join(str(x.get("text") or "") for x in c if isinstance(x, dict)) \
                    if isinstance(c, list) else ""
                counts = {}
                for m in EST_PROMPT_ID_RE.finditer(text[:100000]):
                    if m.group(1) in EST_NOT_PREFIX or not m.group(1)[0].isalpha() or m.group(1).lower() in TPC_NOT_CARD:
                        continue
                    cid = f"{m.group(1)}-{int(m.group(2))}"
                    counts[cid] = counts.get(cid, 0) + 1
                return max(sorted(counts), key=lambda k: counts[k]) if counts else None
    except OSError:
        return None
    return None


def _est_part(fp):
    """Which part of the work an edited file is: "plugin", "server" or None (docs, notes, scratch)."""
    fp = fp if isinstance(fp, str) else ""
    if "/plugins/datastash/" in fp or re.search(r"/test/test_\w+\.py$", fp):
        return "plugin"
    if re.search(r"/(?:src|migrations|test/cases|scripts)/", fp) and "/ops/" not in fp:
        return "server"
    return None


def _est_parts_label(parts):
    return "both" if {"server", "plugin"} <= set(parts) else next((p for p in parts if p in ("server", "plugin")), None)


def _est_file(path, hint, sub):
    """One transcript, read here in memory: {"cwds": [...], "parts": [...], "cards": {card: [minutes, first, last]}}.
    parts: which parts its edits touched (from the edited files' paths; no path or text is kept). Reading stops at the
    first folder that is left off or has time per card off: then nothing of it is kept ("off": True)."""
    rd = _EstReader({}, hint, est_prompt_card(path) if sub and not hint else None)
    cwds, parts = [], set()
    try:
        with open(path, "rb") as f:
            for line in f:
                if not line.endswith(b"\n"):
                    break
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(e, dict):
                    continue
                cwd = e.get("cwd")
                if isinstance(cwd, str) and cwd and cwd not in cwds:
                    cwds.append(cwd)
                    if not _est_folder_on([cwd]):
                        return {"cwds": cwds, "parts": [], "cards": {}, "off": True}
                if len(parts) < 2 and e.get("type") == "assistant" and isinstance(e.get("message"), dict):
                    for x in e["message"].get("content") or [] if isinstance(e["message"].get("content"), list) else []:
                        if isinstance(x, dict) and x.get("type") == "tool_use" and x.get("name") in TPC_EDIT_TOOLS:
                            part = _est_part((x.get("input") or {}).get("file_path") if isinstance(x.get("input"), dict) else None)
                            if part:
                                parts.add(part)
                rd.entry(e)
    except OSError:
        return {"cwds": [], "parts": [], "cards": {}}
    rd.finish_turn()
    cards = {}
    for (card, _activity, _model), r in rd.rows.items():
        c = cards.setdefault(card, [0.0, None, None])
        c[0] += r.get("minutes") or 0.0
        if r.get("first") is not None:
            c[1] = r["first"] if c[1] is None else min(c[1], r["first"])
            c[2] = r["last"] if c[2] is None else max(c[2], r["last"])
    return {"cwds": cwds, "parts": sorted(parts), "cards": {k: v for k, v in cards.items() if v[1] is not None}}


def _est_transcripts():
    """[(path, card hint, is a subagent, its session's path)] for every Claude Code session on this computer: only regular
    files of this user inside Claude Code's own projects folder (tpc_files' rules)."""
    root = _tpc_projects_root()
    out = []
    try:
        projects = sorted(os.listdir(root))
    except OSError:
        return out
    for proj in projects:
        d = os.path.join(root, proj)
        try:
            names = sorted(n for n in os.listdir(d) if n.endswith(".jsonl"))
        except OSError:
            continue
        for n in names:
            main = None
            for p, hint, _review in tpc_files(os.path.join(d, n), n[:-len(".jsonl")]):
                main = main or p
                out.append((p, hint, p != main, main))
    return out


def _est_folder_on(cwds):
    """A file counts only when every folder it worked in is on: not left off, time per card not off."""
    if not isinstance(cwds, list) or not cwds:
        return False
    try:
        return all(isinstance(c, str) and not is_off(c) and tpc_choice(c) != "off" for c in cwds)
    except (OSError, ValueError):
        return False


def est_lookback(save=True):
    """{path: {"sig", "sub", "main", "cwds", "cards"}} for every session file on this computer, each file read once and
    kept (by size and time) in this computer's private state, so the next look-back reads only new or changed files.
    A file from a left-off folder is not read further and nothing of it is kept (re-read once its folders are on);
    folders are checked again at use (est_usable)."""
    cache = read_json(EST_LOOKBACK_PATH, {})
    files = cache.get("files") if isinstance(cache, dict) and cache.get("v") == EST_CACHE_VERSION and \
        isinstance(cache.get("files"), dict) else {}
    seen, changed = {}, False
    for path, hint, sub, main in _est_transcripts():
        try:
            st = os.stat(path)
        except OSError:
            continue
        sig = f"{st.st_size}:{int(st.st_mtime)}:{hint or ''}"
        got = files.get(path)
        if not isinstance(got, dict) or got.get("sig") != sig or (got.get("off") and _est_folder_on(got.get("cwds"))):
            got = {"sig": sig, "sub": sub, "main": main, **_est_file(path, hint, sub)}
            changed = True
        if not got.get("off") and got.get("cards") and not _est_folder_on(got.get("cwds")):
            got = {**got, "parts": [], "cards": {}, "off": True}  # left off since: keep nothing from it
            changed = True
        seen[path] = got
    if save and (changed or len(seen) != len(files)):
        try:
            ensure_dirs()
            write_private(EST_LOOKBACK_PATH, json.dumps({"v": EST_CACHE_VERSION, "files": seen}))
        except OSError:
            pass
    return seen


def est_cached_lookback():
    cache = read_json(EST_LOOKBACK_PATH, {})
    return cache.get("files") if isinstance(cache, dict) and cache.get("v") == EST_CACHE_VERSION and \
        isinstance(cache.get("files"), dict) else {}


def est_usable(files):
    """The look-back's files whose folders are all on; a subagent's only when its session's are too."""
    ok = {p for p, g in files.items() if isinstance(g, dict) and _est_folder_on(g.get("cwds"))}
    return {p: files[p] for p in ok if not files[p].get("sub") or files[p].get("main") in ok}


def est_spans(files):
    """{card: [[minutes, first, last, parts], ...]} from the usable look-back files (never "no card")."""
    out = {}
    for g in est_usable(files).values():
        parts = [x for x in (g.get("parts") or []) if x in ("server", "plugin")]
        got = {c: v for c, v in (g.get("cards") or {}).items()
               if isinstance(v, list) and len(v) == 3 and isinstance(v[1], (int, float))}
        real = [c for c in got if c != "no card"]
        for card in real:
            out.setdefault(card, []).append([*got[card], parts])
        # XLI-455: a session file that worked on ONE card only: its no-card time counts for that card only when all of
        # it ENDS at or before the card's first entry (the lead-in on the main branch, before the card's branch existed),
        # began at most EST_STAGE_GAP_HOURS before it, and then at most EST_PRECLAIM_MINUTES. No-card time after the
        # card's first entry (back on main: deploys, probes, other work) is never the card's.
        nc = got.get("no card")
        if nc and len(real) == 1 and isinstance(nc[1], (int, float)) and isinstance(nc[2], (int, float)):
            first = got[real[0]][1]
            if nc[2] <= first and nc[1] >= first - EST_STAGE_GAP_HOURS * 3600:
                out[real[0]].append([min(float(nc[0] or 0), EST_PRECLAIM_MINUTES), nc[1], nc[2], parts])
    return out


def est_stages(spans):
    """A card's stages: its stretches of work (by start), a new stage after a gap of EST_STAGE_GAP_HOURS. Each stage:
    {"minutes", "start", "end", "parts"} (parts: "server", "plugin", "both" or None)."""
    out, touched = [], []
    for x in sorted((x for x in spans if isinstance(x[1], (int, float))), key=lambda x: x[1]):
        m, a, b = x[0], x[1], x[2] if isinstance(x[2], (int, float)) else x[1]
        parts = x[3] if len(x) > 3 and isinstance(x[3], list) else []
        if out and a - out[-1]["end"] <= EST_STAGE_GAP_HOURS * 3600:
            out[-1]["minutes"] += float(m or 0)
            out[-1]["end"] = max(out[-1]["end"], b)
            touched[-1] |= set(parts)
        else:
            out.append({"minutes": float(m or 0), "start": a, "end": b})
            touched.append(set(parts))
    for st, t in zip(out, touched):
        st["parts"] = _est_parts_label(t)
    return out


def est_history(spans, account=None):
    """{card: {"stages": [...], "minutes", "last"}}: the look-back's stages per card, and for a card known only from the
    account's Time per card tab (another computer's or agent's), one stage of its minutes ending at its last_seen. The same
    work is never counted twice: a card the look-back has keeps its own stages."""
    out = {}
    for card, sp in (spans or {}).items():
        st = est_stages(sp)
        if st:
            out[card] = {"stages": st, "minutes": sum(s["minutes"] for s in st), "last": st[-1]["end"]}
    for card, p in (account or {}).items():
        if card == "no card" or not isinstance(p, dict):
            continue
        m, last = _est_num(p.get("minutes")), p.get("last")
        if m is None or not isinstance(last, (int, float)):
            continue
        if card in out:  # XLI-451: the account's minutes hold every agent's and computer's work on it: the larger counts
            if m > out[card]["minutes"]:
                out[card]["minutes"] = m
            out[card]["last"] = max(out[card]["last"], last)
            continue
        first = p.get("first") if isinstance(p.get("first"), (int, float)) else last
        out[card] = {"stages": [{"minutes": m, "start": first, "end": last, "parts": None}], "minutes": m, "last": last}
    return out


def _est_num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def est_shape(history, card, now=None, parts=None):
    """The card's shape: the parts named (--parts), else those of its own stage at work now, else None (any)."""
    if parts in EST_PARTS:
        return parts
    now = time.time() if now is None else now
    cur = [s for s in (history.get(card) or {}).get("stages") or [] if isinstance(s.get("end"), (int, float))
           and 0 <= now - s["end"] < EST_STAGE_GAP_HOURS * 3600]
    return cur[-1].get("parts") if cur and cur[-1].get("parts") in EST_PARTS else None


def _est_total(p):
    """A card's whole time so far: every stage (all its PRs and sessions, subagents included), or the larger total."""
    st = [x.get("minutes") or 0.0 for x in p.get("stages") or [] if isinstance(x, dict)]
    m = _est_num(p.get("minutes"))
    return max(m if m is not None else 0.0, float(sum(st)))


def _est_last(p):
    ends = [x.get("end") for x in p.get("stages") or [] if isinstance(x, dict) and isinstance(x.get("end"), (int, float))]
    last = p.get("last") if isinstance(p.get("last"), (int, float)) else None
    return max(ends + ([last] if last is not None else [])) if ends or last is not None else None


def _est_card_shape(p):
    return _est_parts_label({x for s in p.get("stages") or [] if isinstance(s, dict)
                             for x in ({"server", "plugin"} if s.get("parts") == "both" else {s.get("parts")})})


def _est_quantile(vals, q):
    """The weighted q-quantile of [(value, weight)] (sorted by value)."""
    total, run = sum(w for _v, w in vals), 0.0
    for v, w in vals:
        run += w
        if run >= q * total:
            return v
    return vals[-1][0]


def est_figure(history, card, now=None, parts=None, since=None, done=None, sizes=None, kinds=None):
    """XLI-451: the card's figure from the account's finished cards: {"minutes", "low", "high", "rests_on", "so_far",
    "finished"}. One sample is one finished card's whole time (est_history: every stage, PR and session, subagents
    included); a card is finished once it has no work in the last EST_ACTIVE_HOURS (or is marked done), and under
    EST_MIN_STAGE_MINUTES was only a look. Of the card's shape when EST_MIN_CARDS have it, else of all. A card already
    at work (so_far) rests only on cards that took longer. minutes: the recency-weighted typical card (half the weight
    every EST_HALF_LIFE_DAYS; before `since`, the agent's recalc, EST_RECALC_OLD_WEIGHT as much); low / high: the middle
    half of those cards. minutes None: fewer than EST_MIN_CARDS cards to rest on (no made-up number). XLI-1433 Part C:
    with sizes (est_sizes), the pool is the finished cards of the card's own size band when EST_MIN_CARDS share it.
    XLS-13334: kinds (est_saved_parts: each card's named CARD=parts) wins over a card's edit-derived shape; the pool is
    the same-kind cards when EST_MIN_CARDS share it, then the size band inside it, then the fallbacks below."""
    now = time.time() if now is None else now
    done = done or {}
    parts = est_shape(history, card, now, parts)
    own = history.get(card) if isinstance(history.get(card), dict) else {}
    so_far = _est_total(own) if own else 0.0
    pool = []
    for c, p in history.items():
        if c in (card, "no card") or not isinstance(p, dict):
            continue
        m, last = _est_total(p), _est_last(p)
        if m < EST_MIN_STAGE_MINUTES or last is None or last > now:
            continue
        if now - last < EST_ACTIVE_HOURS * 3600 and c not in done:
            continue  # still at work: not finished yet
        pool.append((c, m, last, (kinds or {}).get(c) or _est_card_shape(p)))
    finished = len(pool)
    same = [x for x in pool if parts is not None and x[3] == parts]
    rough, size = False, None
    bands = est_size_bands({c: v for c, v in sizes.items() if c != card}) if sizes and card in sizes else None
    band = est_size_band(sizes[card]["lines"], bands) if bands else None
    base = same if len(same) >= EST_MIN_CARDS else pool
    sized = [x for x in base if band and (sizes.get(x[0]) or {}).get("actual")
             and est_size_band(sizes[x[0]]["lines"], bands) == band]
    if len(sized) >= EST_MIN_CARDS:
        pool, size = sized, (band, sizes[card]["lines"])
    elif base is same:
        pool = same
    else:  # XLI-455: else the cards of the same id prefix (XLI-, owner/repo#) when enough and narrower; else "rough"
        pre = [x for x in pool if _est_prefix(x[0]) == _est_prefix(card)]
        if EST_MIN_CARDS <= len(pre) < len(pool):
            pool = pre
        else:
            rough = True
    like = len(pool)
    if so_far >= EST_MIN_STAGE_MINUTES:
        pool = [x for x in pool if x[1] > so_far]
    fig = {"minutes": None, "low": None, "high": None, "rests_on": len(pool), "so_far": so_far, "finished": finished,
           "like": like, "rough": rough}
    if size:
        fig["size"] = size
    if len(pool) < EST_MIN_CARDS:
        return fig
    vals = []
    for _c, m, end, _p in pool:
        w = 0.5 ** (max(0.0, now - end) / 86400.0 / EST_HALF_LIFE_DAYS)
        if isinstance(since, (int, float)) and end < since:
            w *= EST_RECALC_OLD_WEIGHT
        vals.append((math.log(m), w))
    vals.sort()
    den = sum(w for _v, w in vals)
    mid = math.exp(sum(v * w for v, w in vals) / den)
    low, high = math.exp(_est_quantile(vals, 0.25)), math.exp(_est_quantile(vals, 0.75))
    fig.update({"minutes": int(round(mid)), "low": int(round(low)), "high": int(round(high))})
    return fig


def _est_prefix(card):
    """A card id's kind: its letters ("XLI" of XLI-12), or a GitHub card's repo ("owner/repo" of owner/repo#12)."""
    c = str(card)
    m = re.fullmatch(r"([A-Za-z][A-Za-z0-9]*)-\d+", c)
    return m.group(1).upper() if m else c.rsplit("#", 1)[0].lower()


def est_estimate(history, card, now=None, parts=None, since=None, done=None):
    """(minutes or None, rests_on): est_figure's typical card; None when there is not enough data yet."""
    kinds = est_saved_parts()  # XLS-13334: none saved: today's call
    f = est_figure(history, card, now, parts, since, done, **({"kinds": kinds} if kinds else {}))
    return f["minutes"], f["rests_on"]


def est_in_progress(history, now=None):
    """The cards worked on in the last EST_ACTIVE_HOURS, newest first."""
    now = time.time() if now is None else now
    act = [(p["last"], c) for c, p in history.items() if c != "no card" and isinstance(p.get("last"), (int, float))
           and now - p["last"] <= EST_ACTIVE_HOURS * 3600]
    return [c for _t, c in sorted(act, reverse=True)]


def est_hours(minutes):
    return f"{minutes / 60.0:.1f} h" if minutes >= 60 else f"{int(round(minutes))} min"


def est_span(low, high):
    a, b = est_hours(low), est_hours(high)
    return f"{a[:-2]}-{b}" if a.endswith(" h") and b.endswith(" h") else f"{a}-{b}"


def _est_what(fig):
    """XLI-451: the figure in the owner's words: "about 2.5 h (1.0-4.0 h; 1.5 h so far; from 40 of your cards)", or
    "not enough data yet (3 finished cards)". Never the method."""
    so = fig.get("so_far") or 0.0
    so_far = f"{est_hours(so)} so far" if so >= EST_MIN_STAGE_MINUTES else None
    if fig.get("minutes") is None:
        n = int(fig.get("like") or 0)
        k = n - int(fig.get("rests_on") or 0)
        why = (f"longer than all {n} of your cards" if k >= n else f"longer than {k} of your {n} cards") \
            if so_far and n >= EST_MIN_CARDS else \
            f"{int(fig.get('finished') or 0)} finished card{'' if fig.get('finished') == 1 else 's'}"
        return "not enough data yet (" + "; ".join(x for x in (so_far, why) if x) + ")"
    lo, hi = fig.get("low"), fig.get("high")
    rng = est_span(lo, hi) if lo and hi and hi >= EST_WIDE * lo else None
    size = f"size {fig['size'][0]} (about {fig['size'][1]} lines)" if fig.get("size") else None
    past = f"; usually within {fig['past']:.1f}x either way" if fig.get("past") else ""  # XLS-13334 d5
    return f"about {est_hours(fig['minutes'])} (" + "; ".join(
        x for x in ("rough" if fig.get("rough") else None, size, rng, so_far, f"from {fig['rests_on']} of your cards") if x) + ")" + past


def est_line(card, minutes, rests_on, actual=None, fig=None):
    """One card's line: its figure (fig) or estimate and how many cards it rests on; once done, its actual and the
    difference."""
    if fig is not None and not actual:
        return f"{card}: {_est_what(fig)}"
    if minutes is None and actual:
        return f"{card}: done in {est_hours(actual)}"  # XLI-455: finished: its time only, no "not enough data yet"
    if minutes is None:
        line = f"{card}: not enough data yet"
    else:
        line = f"{card}: about {est_hours(minutes)} (from {rests_on} of your cards)"
    if actual:
        line += f"; done in {est_hours(actual)}"
        if minutes is not None:
            d = actual - minutes
            line += f" ({'+' if d >= 0 else '-'}{est_hours(abs(d))})"
    return line


def est_comment_body(minutes, rests_on, actual=None, fig=None):
    if fig is not None and not actual:
        return f"{EST_COMMENT_TITLE}\n\nEstimate: {_est_what(fig)}"
    if minutes is None and actual:
        return f"{EST_COMMENT_TITLE}\n\nDone in {est_hours(actual)}"  # XLI-455: no "not enough data yet" once done
    body = f"{EST_COMMENT_TITLE}\n\nEstimate: " + (
        f"{est_hours(minutes)} (from {rests_on} of your cards)" if minutes is not None else "not enough data yet")
    if actual:
        body += f"\nActual: {est_hours(actual)}"
        if minutes is not None:
            d = actual - minutes
            body += f"\nDifference: {'+' if d >= 0 else '-'}{est_hours(abs(d))}"
    return body


# --- XLI-428: each card's own parts, the person's own time, and the recalc.

def est_saved_parts():
    d = read_json(EST_PARTS_PATH, {})
    return {k: v for k, v in d.items() if isinstance(k, str) and v in EST_PARTS} if isinstance(d, dict) else {}


def est_card_parts(cards, named=None, every=None):
    """{card: parts} for these cards: the parts named for the card in this call (CARD=parts), else --parts (every card),
    else the parts the card was last named with on this computer, else none. What was named is kept for next time, so a
    list call and a single call give a card the same figure."""
    named = named or {}
    saved = est_saved_parts()
    out, keep = {}, {}
    for c in cards:
        p = named.get(c) or every
        if p in EST_PARTS:
            out[c] = keep[c] = p
        elif saved.get(c) in EST_PARTS:
            out[c] = saved[c]
    if any(saved.get(c) != p for c, p in keep.items()):
        try:
            ensure_dirs()
            write_private(EST_PARTS_PATH, json.dumps({**saved, **keep}))
        except OSError:
            pass
    return out


def est_zone():
    """The person's time zone: DATASTASH_TZ when set, else this computer's own, except a computer on UTC (a server the
    person reaches from elsewhere), which shows UTC with its label (XLI-427: never US Central; datastash keeps no time
    zone for the account to use instead). None: this computer's local."""
    try:
        import zoneinfo
    except ImportError:
        return None
    for name in (os.environ.get("DATASTASH_TZ"),):
        if isinstance(name, str) and name.strip():  # the person's own override, kept
            try:
                return zoneinfo.ZoneInfo(name.strip())
            except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError):
                pass
    tz = os.environ.get("TZ")
    tz = tz.lstrip(":").strip() if isinstance(tz, str) else None
    names = {tz} if tz else set(time.tzname)
    try:
        utc = time.localtime().tm_gmtoff == 0 and bool(names) and all(n in EST_UTC_NAMES for n in names)
    except (AttributeError, TypeError, ValueError, OverflowError):
        utc = False
    if not utc:
        return None
    try:
        return zoneinfo.ZoneInfo(EST_DEFAULT_ZONE)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError):
        return None


def _est_local(t):
    import datetime
    z = est_zone()
    return (datetime.datetime.fromtimestamp(t, z) if z is not None else datetime.datetime.fromtimestamp(t).astimezone()), z


def est_when(t):
    """A time as the person reads it: "Fri 7:16 pm CST", in their own time zone (est_zone)."""
    d, _z = _est_local(t)
    name = d.tzname() or ""
    return f"{d.strftime('%a')} {d.hour % 12 or 12}:{d.minute:02d} {'am' if d.hour < 12 else 'pm'}" + \
        (f" {name}" if name and not re.fullmatch(r"[+-]\d+", name) else "")


def est_day_start(t, days_back=0):
    """The start of the person's day `days_back` before the day of t (their own time zone), as a timestamp."""
    import datetime
    d, z = _est_local(t)
    d = d.replace(hour=0, minute=0, second=0, microsecond=0) - datetime.timedelta(days=days_back)
    return d.timestamp() if z is not None else datetime.datetime(d.year, d.month, d.day).timestamp()


def est_recalc_date(text, now=None):
    """The start of the person's day for "since DATE" (YYYY-MM-DD, YYYY/MM/DD, M/D, M-D, M/D/YYYY, M/D/YY): a timestamp,
    or None when it is not a real date or is after today. A date with no year is the latest one not after today."""
    import datetime
    now = time.time() if now is None else now
    text = text.strip() if isinstance(text, str) else ""
    today = _est_local(now)[0].date()
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if m:
        y, mo, dd = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})(?:[-/.](\d{2}|\d{4}))?", text)
        if not m:
            return None
        mo, dd = int(m.group(1)), int(m.group(2))
        y = int(m.group(3)) if m.group(3) else today.year
        y = y + 2000 if y < 100 else y
        if not m.group(3):
            try:
                if datetime.date(y, mo, dd) > today:
                    y -= 1
            except ValueError:
                return None
    try:
        day = datetime.date(y, mo, dd)
    except ValueError:
        return None
    if day > today:
        return None
    return est_day_start(now, (today - day).days)


def est_recalc_kind(prompt, now=None):
    """(EST_RECALC_KIND, since or None) for the person's whole prompt **DDS estimate recalc** (or "... since DATE";
    "datastash" works for DDS), None for anything else. since None with a date: a date that can't be used."""
    m = EST_RECALC_RE.fullmatch(prompt) if isinstance(prompt, str) and len(prompt) <= 60 else None
    if m is None:
        return None
    if m.group(1) is None:
        return EST_RECALC_KIND, est_day_start(time.time() if now is None else now)
    return EST_RECALC_KIND, est_recalc_date(m.group(1).rstrip(".!"), now)


def _est_recalc_key(aid):
    return aid.lower() if isinstance(aid, str) and re.fullmatch(GRANT_ID_RE, aid.lower()) else "this computer"


def _est_recalc_update(aid, fn):
    """Changes one agent's recalc record under a lock; returns the record after the change."""
    lock = None
    try:
        ensure_dirs()
        lock = open(EST_RECALC_PATH + ".lock", "a")
        if fcntl is not None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        d = read_json(EST_RECALC_PATH, {})
        d = d if isinstance(d, dict) else {}
        k = _est_recalc_key(aid)
        old = d.get(k) if isinstance(d.get(k), dict) else {}
        r = fn(dict(old))
        if r != old:
            d[k] = r
            write_private(EST_RECALC_PATH, json.dumps(d))
        return r
    except OSError:
        return {}
    finally:
        if lock is not None:
            lock.close()


def est_recalc_since(aid, now=None):
    """The agent's recalc (a timestamp: learning starts fresh there) or None. Each agent's own monthly recalc: once
    EST_RECALC_DAYS have passed since its last one (typed or by itself), learning starts fresh from today. The first
    time an agent is seen, its month starts; nothing changes yet."""
    now = time.time() if now is None else now

    def fn(r):
        at = r.get("at")
        if not isinstance(at, (int, float)) or isinstance(at, bool):
            r["at"] = int(now)
        elif now - at >= EST_RECALC_DAYS * 86400:
            r.update({"since": int(est_day_start(now)), "at": int(now), "how": "monthly"})
        return r
    since = _est_recalc_update(aid, fn).get("since")
    return since if isinstance(since, (int, float)) and not isinstance(since, bool) else None


def est_recalc_set(aid, since, now=None, setup=None):
    """The person's typed recalc: learning starts fresh at `since`; the next monthly one is a month from now. The setup
    as it is now becomes the one compared against."""
    now = time.time() if now is None else now

    def fn(r):
        r.update({"since": int(since), "at": int(now), "how": "typed"})
        if setup:
            r["setup"] = {**(r.get("setup") if isinstance(r.get("setup"), dict) else {}), **setup}
        return r
    return _est_recalc_update(aid, fn)


def _est_names(folder, ext):
    try:
        return sorted(n[:-len(ext)] for n in os.listdir(folder) if n.endswith(ext) and not n.startswith("."))
    except OSError:
        return []


def est_setup(transcript=None, project=None):
    """This agent's setup now, in parts (the release and model only when this session's transcript shows them, the
    plugins only when Claude Code's plugins file reads): the Claude Code release (major.minor), the model it last answered
    with, the plugins Claude Code has installed (names) and the subagents it can start (this user's and this folder's;
    none when there is no such folder). Names and versions only."""
    out = {}
    if transcript:
        for e in reversed(_jsonl_tail(transcript, 256 * 1024)):
            if "claude_code" not in out and isinstance(e.get("version"), str):
                m = re.match(r"(\d+\.\d+)\.", e["version"])
                if m:
                    out["claude_code"] = m.group(1)
            msg = e.get("message") if e.get("type") == "assistant" and isinstance(e.get("message"), dict) else {}
            model = msg.get("model")
            if "model" not in out and isinstance(model, str) and re.fullmatch(r"[A-Za-z0-9._:@/\-]{1,80}", model) \
                    and not model.startswith("<"):
                out["model"] = model
            if "claude_code" in out and "model" in out:
                break
    d = read_json(os.path.join(claude_plugins_dir(), "installed_plugins.json"), {})
    if isinstance(d, dict) and isinstance(d.get("plugins"), dict):
        out["plugins"] = sorted(str(k)[:200] for k in d["plugins"])
    subs = _est_names(os.path.join(CLAUDE_DIR, "agents"), ".md")
    here = _est_names(os.path.join(project, ".claude", "agents"), ".md") if project else []
    out["subagents"] = sorted(set(subs or []) | set(here or []))  # no folder: none
    return out


def est_setup_root(project, agent=None):
    """XLI-427: the one folder whose .claude/agents both the prompt hook and `datastash estimate` read: the agent's own
    linked folder that holds `project` (the deepest), else the nearest folder at or above `project` with .claude/agents
    (never the home folder or "/"), else `project` itself. So a session's subfolder and its project root agree."""
    if not project:
        return project
    here = os.path.realpath(project)
    best = None
    for p in (agent or {}).get("projects") or []:
        rp = os.path.realpath(p) if isinstance(p, str) else None
        if rp and _within(here, rp) and (best is None or len(rp) > len(best)):
            best = rp
    if best:
        return best
    d = here
    while True:
        if _home_or_root(d):
            break
        if os.path.isdir(os.path.join(d, ".claude", "agents")):
            return d
        up = os.path.dirname(d)
        if up == d:
            break
        d = up
    return here


def est_setup_changed(aid, setup):
    """True once when the agent's setup changed since it was last seen (each part compared only when it can be read
    both times); the new setup is kept, so each change is told once. The first time: kept, nothing told."""
    setup = {k: v for k, v in (setup or {}).items() if k in EST_SETUP_KEYS and v is not None}
    if not setup:
        return False
    seen = {}

    def fn(r):
        old = r.get("setup") if isinstance(r.get("setup"), dict) else None
        seen["changed"] = old is not None and any(k in old and old[k] != v for k, v in setup.items())
        r["setup"] = {**(old or {}), **setup}
        return r
    _est_recalc_update(aid, fn)
    return bool(seen.get("changed"))


# --- the Estimates tab: only the one burn setup names as ours (estimates_tab); a workbook without one gets no writes.

def est_tab(agent, key, now=None):
    """The estimates tab burn setup answered for this agent's workbook (re-asked once a day), or None (none of ours)."""
    now = time.time() if now is None else now
    wb = str(agent["workbook_id"]).lower()
    saved = read_json(EST_TABS_PATH, {})
    got = saved.get(wb) if isinstance(saved, dict) else None
    if isinstance(got, dict) and isinstance(got.get("at"), (int, float)) and now - got["at"] < EST_TAB_RECHECK:
        t = got.get("tab")
        return t if _tpc_card_tab_ok(t) else None
    feed, _why = _tpc_setup(agent, key)
    if feed is None:
        return None
    t = feed.get("estimates_tab")
    t = t if _tpc_card_tab_ok(t) else None
    try:
        ensure_dirs()
        saved = saved if isinstance(saved, dict) else {}
        saved[wb] = {"tab": t, "at": int(now)}
        write_private(EST_TABS_PATH, json.dumps(saved))
    except OSError:
        pass
    return t


def est_account(client):
    """{card: {"minutes", "first", "last"}} from the account's Time per card tab (the engine's minutes), or {}."""
    out = {}
    for r in client.filter(_tpc_cards(client), {"ne": ["card", ""]}):
        c = r.get("card") if isinstance(r.get("card"), str) else None
        m = _est_num(r.get("minutes"))
        if c and m is not None:
            out[c] = {"minutes": m, "first": _week_ts(r.get("first_seen")), "last": _week_ts(r.get("last_seen"))}
    return out


def est_rows(client, tab, cards):
    body = client.tool("ledger_rows_get", {"workbook_id": client.wb, "tab": tab, "keys": list(cards)}, "reading estimates",
                       missing_ok=True)
    return {r.get("card"): r for r in (body or {}).get("rows") or [] if isinstance(r, dict) and isinstance(r.get("card"), str)}


def est_done_cards():
    d = read_json(EST_DONE_PATH, {})
    return d if isinstance(d, dict) else {}


def est_record(client, tab, history, cards, now=None, done=None, actuals=None, parts=None, since=None):
    """For each card: its stored estimate, or a new one written once; once the card is done (done: {card: time}), its
    actual (actuals: its Time per card minutes) and done time, written once. Returns [(card, minutes, rests_on, actual or
    None)]. tab None: nothing is read or written. parts: one for every card, or {card: parts} (XLI-428: each card its
    own, so a list gives each card the figure it gets alone). since: the agent's recalc; a stored estimate made before
    it is made again while the card is not done."""
    now = time.time() if now is None else now
    done, actuals = done or {}, actuals or {}
    have = est_rows(client, tab, cards) if tab and cards else {}
    out, write = [], []
    for c in cards:
        row = have.get(c) or {}
        m, n = _est_num(row.get("estimate_minutes")), _est_num(row.get("rests_on"))
        made = _week_ts(row.get("estimated_at"))
        if m is not None and made is not None and not row.get("done_at") and c not in done and (
                made < EST_V2_AT or isinstance(since, (int, float)) and made < since):
            m = None  # made before the recalc (or XLI-451's whole-card figures) and not done yet: made again
        new = {}
        if m is None:
            m, n = est_estimate(history, c, now, parts.get(c) if isinstance(parts, dict) else parts, since, done)
            if m is not None:  # XLI-451: not enough data yet: nothing stored, made at a later call
                new.update({"estimate_minutes": int(m), "rests_on": int(n), "estimated_at": _tpc_iso(now)})
        actual = _est_num(row.get("actual_minutes")) if row.get("done_at") else None
        own = history.get(c) if isinstance(history.get(c), dict) else {}
        # XLI-455: the card's whole time is the larger of the account's Time per card minutes and this computer's
        # look-back (every session and PR, plus a one-card session's lead-in ending before the card's first entry, at most
        # EST_PRECLAIM_MINUTES), never the account's alone
        whole = max(float(_est_num(actuals.get(c)) or 0.0), _est_total(own) if own else 0.0)
        if actual is None and c in done:
            actual = whole or None
            if actual:
                new.update({"actual_minutes": int(round(actual)), "done_at": _tpc_iso(done[c])})
        elif actual is not None and whole >= actual + 1:
            actual = whole  # more of its time found since it was done: the kept actual grows (never shrinks)
            new["actual_minutes"] = int(round(actual))
        if new and tab:
            write.append({"card": c, **new})
        out.append((c, None if m is None else int(m), int(n or 0), actual))
    if write:
        client.tool("ledger_rows_upsert", {"workbook_id": client.wb, "tab": tab, "key": "card", "rows": write,
                                           "idempotency_key": "est-" + _tpc_hash(json.dumps(write, sort_keys=True))},
                    "writing estimates", soft=True)
    return out


# --- the account's choice for the person's cards (datastash keeps it: one answer for every agent and computer).

def est_choice(key):
    """True / False / None (not answered) from datastash, or "unknown" when it can't be reached (nothing is written)."""
    got = est_fetch(key)
    if got is None:
        return "unknown"
    v = got.get("estimates_on_cards")
    return v if v in (True, False, None) else "unknown"


def est_fetch(key, timeout=15):
    """datastash's GET of the estimates choice (a dict), or None when it can't be reached. XLI-497: keeps whether it
    says estimates are off."""
    try:
        got = api_json("GET", EST_PATH, key, timeout=timeout)
    except (ApiError, urllib.error.URLError, httpclient.HTTPException, OSError, ValueError):
        return None
    if not isinstance(got, dict):
        return None
    off = got.get("estimates") == "off"
    if read_json(EST_STATE_PATH, {}).get("off") is not off or not os.path.exists(EST_STATE_PATH):
        try:
            ensure_dirs()
            write_private(EST_STATE_PATH, json.dumps({"off": off, "at": int(time.time())}))
        except OSError:
            pass
    return got


def est_off():
    """XLI-497: True when datastash's last answer on this computer said estimates are off."""
    try:
        return read_json(EST_STATE_PATH, {}).get("off") is True
    except Exception:  # noqa: BLE001  can't tell: as before
        return False


def est_ask_once(sid):
    """True the first time in this Claude Code session (then False): the unanswered ask is shown once a session."""
    sid = sid if isinstance(sid, str) and re.fullmatch(SID_RE, sid) else "no-session-" + time.strftime("%Y%m%d")
    try:
        os.makedirs(EST_ASKED_DIR, mode=0o700, exist_ok=True)
        os.close(os.open(os.path.join(EST_ASKED_DIR, sid), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        return True
    except OSError:
        return False


def est_onoff_kind(prompt):
    """"estimates_on" / "estimates_off" for the person's whole prompt **DDS estimates on** / **off** (or "datastash
    estimates on/off"), else None. Nothing else (no bare yes, no answer to another question) ever sets it."""
    m = EST_ONOFF_RE.fullmatch(prompt) if isinstance(prompt, str) and len(prompt) <= 60 else None
    return None if m is None else ("estimates_on" if m.group(1).lower() == "on" else "estimates_off")
