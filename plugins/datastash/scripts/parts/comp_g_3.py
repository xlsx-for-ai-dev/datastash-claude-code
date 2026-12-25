# transcript shows the person typed the phrase. Each re-reads the phrase from the record and gives the person's lines.
SETTING_CHECK_AI = ("{note}: the person asked to {what}; datastash changes it only once it has checked that they typed it "
                    "(a few seconds), and then shows them its own line. Until then nothing changed: don't say it "
                    "changed. {call}Your whole reply is exactly this line: \"" + CLEAN_CHECKING + "\"")
SETTING_CALL_AI = ("Call the datastash connector's `sync` tool once now with action \"{action}\" and nothing else (it goes "
                   "out only once the check is done; if it is refused, say only the line it gives). Run no command "
                   "for it. ")
STANDING_OFF_SAY = "The standing yes is off: your agents ask you before acting on any message from your other agents."


def setting_check_ai(note, what, action=None):
    """The prompt hook's note for a setting phrase handed to the checker: the agent says only the checking line (and
    makes the one connector call, when the setting has one)."""
    call = SETTING_CALL_AI.format(action=action) if action else "Make no datastash calls and run no command for it. "
    return SETTING_CHECK_AI.format(note=note, what=what, call=call)


def _not_writable(what):
    return f"Not done: the datastash config folder is not writable, so {what} did not change."


def _apply_standing_off(rec, _typed):
    if standing_phrase(rec.get("prompt")) != "off":
        return []
    try:
        set_standing_yes(False)
    except OSError:
        return [_not_writable("the standing yes")]
    return [STANDING_OFF_SAY]


def _apply_timers_off(rec, typed):
    if timers_phrase(rec.get("prompt")) != "off":
        return []
    try:
        set_timers(False, "typed")
        grant_typed("timers_off", rec["sid"], typed)  # opens the one connector timers_off call
    except OSError:
        return [_not_writable("timers")]
    return [_plain_typed(TIMERS_OFF_LINE)]


def _apply_self_update(rec, _typed):
    want = {"self_update_on": "on", "self_update_off": "off"}.get(rec.get("kind"))
    if want is None or self_update_phrase(rec.get("prompt")) != want:
        return []
    try:
        on = set_self_update(want == "on")
    except OSError:
        return [_not_writable("self-update")]
    return [SELF_UPDATE_ON_SAY if on else SELF_UPDATE_OFF_SAY]


def _apply_chats_off(rec, typed):
    if onboard_phrase(rec.get("prompt")) != "chats_off":
        return []
    try:
        record_sessions(False)
        grant_typed("chats_off", rec["sid"], typed)  # opens the one connector stop_chatstash call
    except OSError:
        return [_not_writable("session saving")]
    return [_plain_typed(SESSIONS_OFF_LINE)]


def _apply_leave_off(rec, _typed):
    """"leave <name> off" / "datastash off here": the folders the prompt hook read, turned off (full OFF, XLI-328)."""
    ph = status_phrase(rec.get("prompt"))
    d = rec.get("data") if isinstance(rec.get("data"), dict) else {}
    folders = [f for f in d.get("folders") or [] if isinstance(f, str) and f]
    name = d.get("name") if isinstance(d.get("name"), str) else ""
    if ph is None or ph[0] not in ("leave", "here_off") or not folders:
        return []
    try:
        lines = turn_off(folders, name)
    except OSError:
        return [f'"{_clean(name, 64)}" could not be left off: the datastash config folder is not writable. Nothing changed.']
    return [_plain_typed("\n".join([" ".join(lines)] + install_update_lines()))]


# --- XLI-489 (review M5): the CLI commands that undo a person's choice the same way ("datastash off NAME", "datastash
# time-per-card off", "datastash logout") are the person's own step. Typed in Claude Code, the prompt hook hands them to
# the same checker, which runs the step once the transcript shows the person typed it; run in the person's own terminal
# they run as before; run from an agent's tool call they print the fixed Not done line (cli_person_here).
CLI_OFF_RE = re.compile(r"(?:datastash|dds) off ([a-z0-9@][a-z0-9 ._@\-]{0,63})")
TPC_OFF_RE = re.compile(r"(?:datastash|dds) time[- ]per[- ]card off")
LOGOUT_RE = re.compile(r"(?:datastash|dds) log ?out")
CLI_STEP_NOTE = "datastash note (a person-only step; the person's own choice)"


def cli_step_phrase(text):
    """("cli_off", NAME), ("tpc_off", None) or ("logout", None) for the person's whole prompt, else None."""
    if not isinstance(text, str) or len(text) > 600:
        return None
    t = _phrase(text)
    if TPC_OFF_RE.fullmatch(t):
        return "tpc_off", None
    if LOGOUT_RE.fullmatch(t):
        return "logout", None
    m = CLI_OFF_RE.fullmatch(t)
    if m and not HERE_OFF_RE.fullmatch(t) and not ab_kind(text):
        return "cli_off", m.group(1).strip()
    return None


def cli_step_prompt_context(inp):
    """The UserPromptSubmit note for the person's typed "datastash off NAME", "datastash time-per-card off" or
    "datastash logout", or None. Nothing changes here: the checker runs the step once it saw the person typed it."""
    ph = cli_step_phrase(inp.get("prompt") if isinstance(inp, dict) else None)
    shape = hook_shape(inp) if ph is not None else None
    if shape is None:
        return None
    kind, arg = ph
    data = ({"name": arg} if kind == "cli_off" else
            {"folder": os.path.realpath(project_of(inp))} if kind == "tpc_off" else {})
    if not start_check(shape, kind, inp["prompt"], data):
        return None
    what = {"cli_off": f'turn "{_clean(arg, 64)}" off on this computer', "tpc_off": "turn time per card off here",
            "logout": "sign this computer out of datastash"}[kind]
    return setting_check_ai(CLI_STEP_NOTE, what)


def cli_person_here(chain=None, env=None, tty=None):
    """True only when this CLI run is the person's own, typed in their own terminal: stdin is a terminal, nothing in
    its env says Claude Code started it (CLAUDECODE=1, which Claude Code sets for its tool calls, or an SDK
    entrypoint), and the process table shows no Claude Code above it. Anything unread: False (the person can type it
    in Claude Code instead, where the typed checker proves it)."""
    try:
        env = os.environ if env is None else env
        if env.get("CLAUDECODE") == "1" or str(env.get("CLAUDE_CODE_ENTRYPOINT") or "").strip().lower().startswith("sdk"):
            return False
        if tty is None:
            tty = sys.stdin is not None and sys.stdin.isatty()
        if tty is not True:
            return False
        chain = process_chain() if chain is None else chain
        return chain is not None and not any(_is_cc(c) or _strict_cc(c) for c in chain)
    except Exception:  # noqa: BLE001
        return False


def _apply_cli_off(rec, _typed):
    ph = cli_step_phrase(rec.get("prompt"))
    name = (rec.get("data") or {}).get("name")
    if ph is None or ph[0] != "cli_off" or not isinstance(name, str) or ph[1] != name:
        return []
    lines, _rc = off_name_lines(name)
    return [_plain_typed(" ".join(lines))]


def _apply_tpc_off(rec, _typed):
    folder = (rec.get("data") or {}).get("folder")
    if (cli_step_phrase(rec.get("prompt")) or (None,))[0] != "tpc_off" or not isinstance(folder, str) or not folder:
        return []
    lines, _rc = tpc_off_lines(folder)
    return [_plain_typed(" ".join(lines))]


def _apply_logout(rec, _typed):
    if (cli_step_phrase(rec.get("prompt")) or (None,))[0] != "logout":
        return []
    return [_plain_typed(" ".join(logout_lines()))]


PERSON_SETTING_KINDS = {"standing_off": _apply_standing_off, "timers_off": _apply_timers_off,
                        "self_update_on": _apply_self_update, "self_update_off": _apply_self_update,
                        "chats_off": _apply_chats_off, "leave_off": _apply_leave_off,
                        "cli_off": _apply_cli_off, "tpc_off": _apply_tpc_off, "logout": _apply_logout}
TYPED_WAIT_KINDS = tuple(PERSON_SETTING_KINDS)  # the Stop hook waits for these checks

# XLI-518 (12-01): a typed change that only tightens applies at once in the prompt hook, without waiting for the typed
# check, and the plugin's own line shows in the same turn: the standing yes off,
# timers off and session saving off. Each only adds a limit or stops something. The typed check still runs behind it: a
# line the transcript does not show as the person's own (a forged hook input, a headless entry) is undone, and the person
# gets one line. The person gate still runs first (a headless, SDK, nested or started Claude Code changes nothing), and
# a desktop or VS Code host keeps its own narrower rule (the checker, as before). Every change that loosens (the
# standing yes on, timers on, sync, saving on, self-update either way, logout,
# an agent or folder off) keeps waiting for the typed check.
TIGHTEN_NOW_KINDS = {"standing_off": (_apply_standing_off, "standing_yes"), "timers_off": (_apply_timers_off, "timers"),
                     "chats_off": (_apply_chats_off, "sessions")}
TIGHTEN_GRANTS = {"timers_off": "timers_off", "chats_off": "chats_off"}
TIGHTEN_UNDONE_LINE = ("Undone: datastash could not find that line as typed by you in this session, so the change is back "
                       "as it was.")
TIGHTEN_AI = ("{note}: the person typed it, and datastash made the change at once and showed them its own line: \"{line}\". "
              "{rules}{call}Don't repeat that line. Reply in one short sentence that it is done.")


def _tighten_path(pid):
    return os.path.join(STATE, f"status-tighten-{pid}.json")


def _consent_part(key):
    whole = read_json(CONSENT_PATH, {})
    return whole.get(key) if isinstance(whole, dict) else None


def tighten_now(shape, kind, prompt):
    """The plugin's lines for a tighten-only change made now (TIGHTEN_NOW_KINDS), with its typed check handed over
    behind it, or None: not one of them, refused by the person gate (the caller then answers as before), a desktop or
    VS Code host outside its two opt-outs, or the check could not be handed over (the caller's own check then runs)."""
    got = TIGHTEN_NOW_KINDS.get(kind)
    if got is None or not isinstance(prompt, str) or gate_refused(prompt):
        return None
    if person_host() is not None and kind not in HOST_NARROW_KINDS:
        return None
    apply, key = got
    sid, _tp, pid = shape
    before = _consent_part(key)
    if not start_check(shape, kind, prompt, {"applied": True}):
        return None
    now = time.time()
    rec = {"kind": kind, "sid": sid, "pid": pid, "prompt": prompt, "at": now}
    lines = [x for x in (apply(rec, {"pid": pid, "prompt": prompt, "typed_at": int(now * 1000)}) or [])
             if isinstance(x, str) and x]
    try:
        write_private(_tighten_path(pid), json.dumps({"kind": kind, "sid": sid, "key": key, "before": before,
                                                      "after": _consent_part(key)}))
    except OSError:
        pass
    log("status", f"tighten: {kind} applied at once; the typed check runs behind it")
    return lines or None


def tighten_undo(rec):
    """The typed check behind a tighten-at-once change did not find the person's line: put the setting back as it was
    (only while it is still what this change made; a later change of the person's stays) and close its one connector
    call. True when something was put back."""
    t = read_json(_tighten_path(rec.get("pid") or ""), None)
    _drop(_tighten_path(rec.get("pid") or ""))
    g = TIGHTEN_GRANTS.get(rec.get("kind"))
    if g and isinstance(rec.get("sid"), str):
        _drop(_grant_path(g, rec["sid"]))
    if not isinstance(t, dict) or t.get("kind") != rec.get("kind") or t.get("sid") != rec.get("sid") \
            or t.get("key") not in [k for _a, k in TIGHTEN_NOW_KINDS.values()]:
        return False
    whole = read_json(CONSENT_PATH, {})
    whole = whole if isinstance(whole, dict) else {}
    if whole.get(t["key"]) != t.get("after"):
        return False
    if t.get("before") is None:
        whole.pop(t["key"], None)
    else:
        whole[t["key"]] = t["before"]
    write_private(CONSENT_PATH, json.dumps(whole))
    log("status", f"tighten: {rec.get('kind')} undone (no typed line found)")
    return True


def tighten_reply(note, lines, rules="", action=None):
    """The prompt hook's answer for a change tighten_now made: the person's line now (systemMessage) and the AI's note."""
    line = "\n".join(lines)
    call = (f'Call the datastash connector\'s `sync` tool once now with action "{action}" and nothing else; run no '
            "command for it. ") if action else "Make no datastash calls and run no command for it. "
    return {"say": line, "ai": TIGHTEN_AI.format(note=note, line=line.replace("\n", " "),
                                                  rules=(rules.rstrip(" ") + " ") if rules else "", call=call)}


def _self_update_finished_at(st):
    """When the last check FINISHED (any trigger), or None. A record from before 1.0.92 has only its start time."""
    t = st.get("finished_at")
    if isinstance(t, (int, float)) and not isinstance(t, bool):
        return t
    t = st.get("checked_at")
    return t if isinstance(t, (int, float)) and not isinstance(t, bool) and st.get("result") != "checking" else None


def self_update_wait(st, now, trigger):
    """XLI-521: seconds until `trigger` may run a check (0: now). A real session start ("start"): 5 minutes after the
    last check finished, whoever ran it. Every other trigger (the listener, a typed prompt, doctor, the install, a
    compaction's start): an hour after it finished, 15 minutes after a pin-mismatch; a check still running ("checking")
    holds them for SELF_UPDATE_STALE from its start (XLI-429: one that died then counts as gone)."""
    st = st if isinstance(st, dict) else {}
    fin = _self_update_finished_at(st)
    if trigger == "start":
        if st.get("result") == "checking" and fcntl is None:  # no lock to tell a live check from a dead one
            began = st.get("checked_at")
            if isinstance(began, (int, float)) and 0 <= now - began < SELF_UPDATE_START_GAP:
                return SELF_UPDATE_START_GAP - (now - began)
        return max(0.0, SELF_UPDATE_START_GAP - (now - fin)) if fin is not None and now >= fin else 0.0
    if st.get("result") == "checking":
        began = st.get("checked_at")
        if isinstance(began, (int, float)) and 0 <= now - began < SELF_UPDATE_STALE:
            return SELF_UPDATE_STALE - (now - began)
        return 0.0
    gap = SELF_UPDATE_PIN_RETRY if st.get("result") == "pin-mismatch" else SELF_UPDATE_EVERY
    return max(0.0, gap - (now - fin)) if fin is not None and now >= fin else 0.0


def self_update(now=None, force=False, trigger="hour"):
    """One self-update pass; returns what happened (one word, also recorded). XLI-521: when it may run depends on what
    started it (self_update_wait: a session start 5 minutes after the last finished check, the others an hour, 15
    minutes after a pin-mismatch). XLI-506: force, the in-session `datastash self-update --now`, skips the wait. Never
    while the person has turned self-update off."""
    now = time.time() if now is None else now
    began = time.time()
    if not self_update_on():
        return "off"  # the person's choice: no check, no network, no Claude Code run
    if step_running():
        return "step-running"  # XLI-1348: a merge or deploy step is running here; the next pass after it ends updates
    st = read_json(SELF_UPDATE_FILE, {})
    # XLI-475 (owner 11-29, self-heal): copies at different versions that no pass has tried yet (a new split, or one a
    # pre-1.0.60 pass left) are healed at this session start, not an hour later; the same split is tried again only
    # after the wait, so a copy the plugin may not change costs no check at every start.
    split = scopes_signature()
    if not force and self_update_wait(st, now, trigger) > 0 and not (
            st.get("result") != "checking" and split and split != st.get("split")):
        return "recent"
    if not installed_from_marketplace():
        return "not-installed"

    def done(result, **extra):
        st.update(checked_at=now, result=result, trigger=trigger, **extra)
        if result != "checking":
            st["finished_at"] = now + max(0, int(time.time() - began))  # the wait counts from when it finished (whole s)
        try:
            ensure_dirs()
            write_private(SELF_UPDATE_FILE, json.dumps(st))
        except OSError:
            pass
        return result
    st.pop("scopes", None)  # XLI-475: each pass records its own scopes, and the split it saw
    st["split"] = split
    done("checking")  # the check counts from its start, so a failing check is not retried at every start within the hour
    cur = version_tuple(PLUGIN_VERSION)
    if cur is None:
        return done("no-version")
    rel = newest_release(_ls_remote())
    if rel is None:
        return done("no-release")
    version, commit = rel
    st["newest"] = version  # XLI-521: the newest reviewed release this computer knows of (datastash version shows it)
    # XLI-475: every scope datastash is installed in (Claude Code's own list), not only the one this folder picks.
    # XLI-500: one copy only: the user copy is brought to (or installed at) the release, then every other copy is removed.
    plugins, entries = installed_entries()
    if entries is None:  # the list can't be read: Claude Code's own choice of scope, as before; nothing is removed
        if version_tuple(version) <= cur:
            return done("current")
        if _run_claude(["plugin", "marketplace", "update", MARKETPLACE_NAME]) != 0:
            return done("marketplace-failed")
        if catalog_pin(marketplace_catalog()) != ("v" + version, commit):
            return done("pin-mismatch")
        if _run_claude(["plugin", "update", PLUGIN_ID]) != 0:
            return done("update-failed")
        return done("updated", updated_to=version)
    user = next((e for e in entries if e.get("scope") == "user"), None)
    extras = extra_copies(entries)
    managed = [e for e in entries if e.get("scope") == "managed" and version_tuple(e["version"]) < version_tuple(version)]
    # no user copy: installed only when a project or local copy is there to be replaced (never beside an admin's copy)
    need_user = bool(extras) if user is None else version_tuple(user["version"]) < version_tuple(version)
    if not need_user and not extras and not managed:
        return done("current", scopes=[])
    scopes = heal_scopes(version, plugins, managed)  # an admin's copy: left, with who can update it
    if need_user:
        why = scope_blocked(user or {"scope": "user"}, plugins)
        if why:  # nothing this user may change: no Claude Code run, nothing removed
            scopes.append({"scope": "user", "from": (user or {}).get("version"), "result": "left", "why": why})
            scopes += remove_copies(version, plugins, extras)
            return done("left", scopes=scopes)
        if _run_claude(["plugin", "marketplace", "update", MARKETPLACE_NAME]) != 0:
            return done("marketplace-failed")
        if catalog_pin(marketplace_catalog()) != ("v" + version, commit):
            return done("pin-mismatch")  # the catalog does not name that reviewed tag's commit: leave it
        if user is not None:
            scopes += heal_scopes(version, plugins, [user])
        else:  # no user copy (only project or local ones): install it first, in a folder that is no project's
            ensure_dirs()
            rc = _run_claude(["plugin", "install", PLUGIN_ID, "--scope", "user"], cwd=STATE)
            got = _user_entry(plugins)  # XLI-521: its own name (it was `now`, which then stamped the check's time)
            ok_now = rc == 0 and got is not None and version_tuple(got.get("version")) is not None \
                and version_tuple(got["version"]) >= version_tuple(version)
            scopes.append({"scope": "user", "from": None, "result": "installed" if ok_now else "failed",
                           **({"to": got["version"]} if ok_now else
                              {"why": f"Claude Code's install did not finish (exit {rc})"})})
    removed = remove_copies(version, plugins, extras)
    note_removed(removed)
    scopes += removed
    ok = [r for r in scopes if r["result"] in ("updated", "installed", "removed") and not r.get("enable_failed")]
    if len(ok) == len(scopes):
        return done("updated", updated_to=version, scopes=scopes)
    if ok:
        return done("partial", updated_to=version, scopes=scopes)
    return done("update-failed" if any(r["result"] == "failed" or r.get("enable_failed") for r in scopes) else "left",
                scopes=scopes)


def updated_line():
    """At session start: UPDATED_LINE once, when this copy is newer than the one the last session start ran."""
    cur = PLUGIN_VERSION
    if version_tuple(cur) is None:
        return None
    seen = read_json(VERSION_SEEN_FILE, {}).get("version")
    if seen == cur:
        return None
    try:
        ensure_dirs()
        write_private(VERSION_SEEN_FILE, json.dumps({"version": cur}))
    except OSError:
        return None  # not recorded: say nothing rather than say it at every start
    old = version_tuple(seen)
    return UPDATED_LINE.format(version=cur) if old is not None and version_tuple(cur) > old else None
