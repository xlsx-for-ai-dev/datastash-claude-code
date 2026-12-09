def _listener_line(project, me):
    agent = listen_target(project, me=me) if project else None
    if agent is None and project and computer_cred() and main_root(project) is None and not is_main_session(me) \
            and not is_off(project):
        agent = computer_agent(project)  # XLI-556: the folder agent's listener (its lock is the folder's)
    if agent is None:
        return "note: listener: this folder has no agent yet, so there is no listener (it starts once the session registers)."
    s = agent["slug"]
    running, info = listener_running(s)
    if not running:
        return ("note: listener: not running right now. That is normal during a turn a wake started (it starts again when "
                "the turn ends) and in claude -p; if it stays off between turns, use datastash watch under a Monitor.")
    sid = (me or {}).get("sid")
    if sid and info.get("session_id") and info.get("session_id") != sid:
        return ("note: listener: running, but for another Claude Code session on this agent, so new messages wake that "
                "session, not this one. Use datastash watch under a Monitor here, or work in that session.")
    return f"ok: listener: running for this session (pid {info['pid']})."


# XLI-429: doctor names the version this session runs, the one Claude Code has on disk, and the newest published one
# (the public marketplace catalog's pin), and says plainly when this install is behind, with the one fix line.
CATALOG_URL = "https://raw.githubusercontent.com/xlsx-for-ai-dev/datastash-claude-code/main/.claude-plugin/marketplace.json"
UPDATE_CMD = "claude plugin marketplace update datastash && claude plugin update datastash@datastash"


def published_version(timeout=8):
    """The newest published datastash version ("X.Y.Z", from the public catalog's pinned vX.Y.Z tag), or None."""
    if os.environ.get("DATASTASH_NO_NETWORK") == "1":
        return None
    try:
        req = urllib.request.Request(CATALOG_URL, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            cat = json.loads(r.read(1 << 20).decode("utf-8"))
    except (OSError, ValueError, urllib.error.URLError, httpclient.HTTPException):
        return None
    pin = catalog_pin(cat)
    v = pin[0][1:] if pin and isinstance(pin[0], str) and pin[0].startswith("v") else None
    return v if version_tuple(v) else None


def installed_version(root=None):
    """The newest version Claude Code has installed on disk for datastash@datastash (installed_plugins.json), or None."""
    root = os.path.realpath(root or os.environ.get("CLAUDE_PLUGIN_ROOT") or PLUGIN_ROOT)
    plugins = (os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(root))))
               if installed_from_marketplace(root) else os.path.join(CLAUDE_DIR, "plugins"))
    rows = read_json(os.path.join(plugins, "installed_plugins.json"), {}).get("plugins")
    rows = rows.get(PLUGIN_ID) if isinstance(rows, dict) else None
    found = [r.get("version") for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    found = [v for v in found if version_tuple(v)]
    return max(found, key=version_tuple) if found else None


# XLI-475 (owner 11-29: "475 should just fix the issue"): Claude Code 2.1.332 keeps one installed_plugins.json entry per
# scope (user, project or local for a project folder, managed), each with its own version. Real runs in a throwaway HOME
# (two published tags, user and project scope): a session loads the FIRST entry in that file's list that applies to its
# folder (a user or managed entry, or a project/local entry for that folder or a folder above it), only that copy's hooks
# run, so the datastash on PATH is that copy too; `claude plugin update datastash@datastash` with no --scope updates only
# the entry the folder it runs in picks (in the folder of a project entry, that project entry), and says "already at the
# latest version" while another scope stays old; `--scope S` (run in the project's folder for project/local) updates
# exactly that entry and writes only Claude Code's own plugins folder (installed_plugins.json and its cache), never a
# settings file. So self-update brings EVERY entry to the reviewed release, one --scope run each.
# XLI-500 (owner 11-29: "your installs aren't uninstalling prior versions" ... "there is no reason to leave the old ones in
# place"): datastash keeps exactly ONE copy, the user-scope one, at the newest reviewed release. Every other copy (local
# scope, and project scope wherever the list names one) is removed with Claude Code's own `claude plugin uninstall
# datastash@datastash --scope S --keep-data`, run in that project's folder (real Claude Code 2.1.332: it takes out that
# entry and the datastash line of that folder's .claude/settings.json or settings.local.json, nothing else; --keep-data
# keeps the data folder the user copy shares). A project-scope removal changes a settings file that may be shared in a
# repo, so the person is told once which folder's file changed. No user copy: it is installed first (same pin check).
# A copy is removed only while the user copy is in the list at the release, so the last copy is never removed.
def installed_entries(root=None):
    """(plugins folder, [entry dicts in the file's order]) for datastash@datastash in installed_plugins.json; the list is
    None when the file is missing, can't be read or has a shape not known here."""
    root = os.path.realpath(root or os.environ.get("CLAUDE_PLUGIN_ROOT") or PLUGIN_ROOT)
    plugins = (os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(root))))
               if installed_from_marketplace(root) else os.path.join(CLAUDE_DIR, "plugins"))
    rows = read_json(os.path.join(plugins, "installed_plugins.json"), {}).get("plugins")
    rows = rows.get(PLUGIN_ID) if isinstance(rows, dict) else None
    if not isinstance(rows, list) or not rows:
        return plugins, None
    out = []
    for r in rows:
        if not isinstance(r, dict) or not version_tuple(r.get("version")) or not isinstance(r.get("scope"), str):
            return plugins, None
        out.append(r)
    return plugins, out


def _entry_applies(e, project):
    if e.get("scope") in ("user", "managed"):
        return True
    p = e.get("projectPath")
    if e.get("scope") not in ("project", "local") or not isinstance(p, str) or not p or not project:
        return False
    return _within(os.path.realpath(project), os.path.realpath(p))


def next_session_version(project=None, entries=None):
    """The datastash version a new Claude Code session in this folder loads (the first entry that applies), or None when
    that can't be known (no readable list, or no entry for this folder)."""
    if entries is None:
        entries = installed_entries()[1]
    project = project or session_here()
    return next((e["version"] for e in (entries or []) if _entry_applies(e, project)), None)


def scope_name(e):
    """"user", "project (/path)", ... for one entry, as doctor and the record say it."""
    p = e.get("projectPath")
    return f"{e.get('scope')} ({_tilde(p)})" if e.get("scope") in ("project", "local") and isinstance(p, str) else str(e.get("scope"))


def scope_blocked(e, plugins):
    """Why this entry may not be updated by this user (who can fix it), or None when it may."""
    if e.get("scope") == "managed":
        return "it is managed by an admin (enterprise settings); only an admin can update it"
    f = os.path.join(plugins, "installed_plugins.json")
    try:
        st = os.lstat(f)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or not os.access(plugins, os.W_OK) \
                or not os.access(f, os.W_OK):
            return f"Claude Code's plugins file ({_tilde(f)}) is not this user's to write; its owner or an admin can update it"
    except OSError:
        return f"Claude Code's plugins file ({_tilde(f)}) can't be read"
    if e.get("scope") in ("project", "local"):
        p = e.get("projectPath")
        try:
            st = os.stat(p)
        except (OSError, TypeError, ValueError):
            return f"its project folder ({_tilde(str(p))}) is gone; it is only used there, so it is left as it is"
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
            return f"its project folder ({_tilde(p)}) belongs to another user; that user can update it"
    elif e.get("scope") != "user":
        return f"Claude Code's scope \"{_clean(e.get('scope'), 20)}\" is not one the plugin knows"
    return None


def heal_scopes(version, plugins, entries):
    """Brings every entry older than `version` to it, one `claude plugin update --scope S` each (in the project's folder
    for project/local). [record dicts]: scope, from, result ("updated", "left", "failed"), why."""
    out, done = [], set()
    for e in entries:
        if version_tuple(e["version"]) >= version_tuple(version):
            continue
        key = (e.get("scope"), e.get("projectPath"))
        if key in done:
            continue
        done.add(key)
        rec = {"scope": scope_name(e), "from": e["version"]}
        why = scope_blocked(e, plugins)
        if why:
            out.append(dict(rec, result="left", why=why))
            continue
        cwd = e["projectPath"] if e.get("scope") in ("project", "local") else HOME
        rc = _run_claude(["plugin", "update", PLUGIN_ID, "--scope", e["scope"]], cwd=cwd)
        now = next((x for x in (installed_entries_at(plugins) or []) if (x.get("scope"), x.get("projectPath")) == key), None)
        if rc == 0 and now is not None and version_tuple(now.get("version")) >= version_tuple(version):
            out.append(dict(rec, result="updated", to=now["version"]))
        else:
            out.append(dict(rec, result="failed", why=f"Claude Code's update did not finish (exit {rc})"))
    return out


def extra_copies(entries):
    """XLI-500: the copies that should not be there: the project and local entries (with their folder). Never a user
    entry (also a second one in a list Claude Code did not write), a managed one (an admin's) or a scope not known."""
    return [e for e in entries or [] if e.get("scope") in ("project", "local") and isinstance(e.get("projectPath"), str)
            and e["projectPath"]]


def _user_entry(plugins):
    return next((x for x in (installed_entries_at(plugins) or []) if x.get("scope") == "user"), None)


def settings_file_of(e):
    """The settings file Claude Code's uninstall changes for a project or local entry, else None."""
    p = e.get("projectPath")
    if e.get("scope") not in ("project", "local") or not isinstance(p, str) or not p:
        return None
    return os.path.join(p, ".claude", "settings.json" if e["scope"] == "project" else "settings.local.json")


def remove_copies(version, plugins, extras):
    """XLI-500: removes each extra copy with Claude Code's own uninstall (in its project's folder), only while the user
    copy is listed at `version` or newer (checked again before each one, so the last copy is never removed). [record
    dicts]: scope, from, result ("removed", "left", "failed"), why, and for a removal the settings file it changed."""
    out, done = [], set()
    for e in extras:
        key = (e.get("scope"), e.get("projectPath"))
        if key in done:
            continue
        done.add(key)
        rec = {"scope": scope_name(e), "from": e["version"]}
        if e.get("scope") not in ("project", "local") or not isinstance(e.get("projectPath"), str):
            continue  # only ever a project or local copy (review L1)
        user = _user_entry(plugins)
        if user is None or version_tuple(user.get("version")) is None \
                or version_tuple(user["version"]) < version_tuple(version):
            out.append(dict(rec, result="left", why=f"the user copy is not at datastash {version} yet, so this copy "
                                                    "stays for now (the plugin never removes the last copy)"))
            continue
        if _user_enabled() is not True:  # review H1: listed is not enough; the user copy must be turned on
            out.append(dict(rec, result="left", user_off=True,
                            why=f"the user copy is turned off in {_tilde(_user_settings())}, so this copy stays (it may "
                                "be the only one that loads); turn the user copy on, then the plugin removes this one"))
            continue
        why = scope_blocked(e, plugins)
        if why and why.endswith("is gone; it is only used there, so it is left as it is"):
            why = (f"its project folder ({_tilde(str(e.get('projectPath')))}) is gone, and Claude Code's uninstall runs "
                   "only in that folder; the fix below makes it again, empty, and removes the copy")
        if why:
            out.append(dict(rec, result="left", why=why.replace("can update it", "can remove it")))
            continue
        shared = _is_user_settings(settings_file_of(e))  # a project copy for the home folder: ~/.claude/settings.json
        was_on = shared  # the user copy is on (checked just above)
        rc = _run_claude(["plugin", "uninstall", PLUGIN_ID, "--scope", e["scope"], "--keep-data"], cwd=e["projectPath"])
        now = installed_entries_at(plugins)
        still = now is None or any((x.get("scope"), x.get("projectPath")) == key for x in now)
        if rc != 0 or still:
            out.append(dict(rec, result="failed", why=f"Claude Code's uninstall did not finish (exit {rc})"))
            continue
        rec = dict(rec, result="removed", settings=settings_file_of(e))
        # real Claude Code 2.1.332: that uninstall takes datastash out of the one file both scopes share, which turns the
        # user copy off too; it is turned on again with Claude Code's own enable (only when it was on before)
        if was_on and _user_enabled() is not True:
            ensure_dirs()
            rc = _run_claude(["plugin", "enable", PLUGIN_ID, "--scope", "user"], cwd=STATE)
            if _user_enabled() is not True:
                rec["enable_failed"] = (f"Claude Code's uninstall also turned the user copy off (both use "
                                        f"{_tilde(settings_file_of(e))}), and turning it on again did not finish "
                                        f"(exit {rc})")
        out.append(rec)
    return out


def claude_home_dir(root=None):
    """XLI-500 review L2: Claude Code's own config folder, the one this copy was installed in (<config>/plugins/cache/
    datastash/datastash/<v>, so a custom config folder counts too), when that folder has a settings.json; else
    claude_folder (XLI-645)."""
    try:
        root = os.path.realpath(root or os.environ.get("CLAUDE_PLUGIN_ROOT") or PLUGIN_ROOT)
        if installed_from_marketplace(root):
            d = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(root)))))
            if os.path.isfile(os.path.join(d, "settings.json")):
                return d
    except (OSError, ValueError):
        pass
    return CLAUDE_DIR


def _user_settings():
    """Claude Code's user settings file (its config folder's settings.json, see claude_home_dir)."""
    return os.path.join(claude_home_dir(), "settings.json")


def _is_user_settings(f):
    """True when this settings file is the user settings file, also through a link."""
    try:
        return isinstance(f, str) and os.path.realpath(f) == os.path.realpath(_user_settings())
    except (OSError, ValueError):
        return False


def _user_enabled():
    """datastash's enabledPlugins value in the user settings file (read only): True, False, or None when not set (Claude
    Code counts a missing line as off)."""
    v = read_json(_user_settings(), {})
    v = v.get("enabledPlugins") if isinstance(v, dict) else None
    v = v.get(PLUGIN_ID) if isinstance(v, dict) else None
    return v if isinstance(v, bool) else None


# XLI-500: the person's one line for each project-scope copy removed (its settings file may be shared in a repo); kept
# here until a session start (or the install's answer) shows it, once.
COPIES_TOLD_FILE = os.path.join(STATE, "copies-removed.json")
PROJECT_REMOVED_LINE = "Removed another datastash copy in {folder}; this changed {file}."


def note_removed(scopes):
    """Saves the person's lines for the project-scope copies just removed (added to any not shown yet)."""
    lines = [PROJECT_REMOVED_LINE.format(folder=_tilde(os.path.dirname(os.path.dirname(r["settings"]))),
                                         file=_tilde(r["settings"]))
             for r in scopes if r.get("result") == "removed" and r["scope"].startswith("project")
             and isinstance(r.get("settings"), str)]
    if not lines:
        return
    rec = read_json(COPIES_TOLD_FILE, {})
    have = [x for x in (rec.get("lines") or []) if isinstance(x, str)] if not rec.get("told") else []
    try:
        ensure_dirs()
        write_private(COPIES_TOLD_FILE, json.dumps({"lines": have + [x for x in lines if x not in have],
                                                    "at": int(time.time())}))
    except OSError:
        pass


def removed_copies_line():
    """The lines not shown yet (one per project folder whose settings file changed), marked shown; else None."""
    rec = read_json(COPIES_TOLD_FILE, {})
    lines = [x for x in (rec.get("lines") or []) if isinstance(x, str)] if isinstance(rec, dict) else []
    if not lines or rec.get("told"):
        return None
    try:
        write_private(COPIES_TOLD_FILE, json.dumps(dict(rec, told=int(time.time()))))
    except OSError:
        return None  # not recorded: say nothing rather than say it at every start
    return " ".join(lines)


def scopes_signature():
    """The installed copies as [[scope, projectPath, version], ...] when there is more than one copy (XLI-500: also at one
    version) or no user copy, else None (one user copy, an admin's managed copies, or a list that can't be read)."""
    entries = installed_entries()[1]
    if not entries or not (extra_copies(entries) or len({e["version"] for e in entries}) > 1):
        return None
    return [[str(e.get("scope")), str(e.get("projectPath") or ""), str(e["version"])] for e in entries]


def installed_entries_at(plugins):
    """The entry list of installed_plugins.json in this plugins folder (see installed_entries), or None."""
    rows = read_json(os.path.join(plugins, "installed_plugins.json"), {}).get("plugins")
    rows = rows.get(PLUGIN_ID) if isinstance(rows, dict) else None
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else None


def _scope_fix_cmd(e):
    base = f"claude plugin update {PLUGIN_ID} --scope {shlex.quote(str(e.get('scope')))}"
    p = e.get("projectPath")
    return f"cd {shlex.quote(p)} && {base}" if e.get("scope") in ("project", "local") and isinstance(p, str) else base


def _remove_fix_cmd(e):
    """XLI-500: the one command that removes an extra copy (Claude Code's own uninstall, in its project's folder; a folder
    that is gone is made again first, empty, as Claude Code's uninstall needs it), or None when this user can't."""
    if e.get("scope") not in ("project", "local") or not isinstance(e.get("projectPath"), str):
        return None
    p = shlex.quote(e["projectPath"])
    base = f"claude plugin uninstall {PLUGIN_ID} --scope {e['scope']} --keep-data"
    if _is_user_settings(settings_file_of(e)):  # the home folder's project copy: that uninstall turns the user copy off
        base += f" && claude plugin enable {PLUGIN_ID} --scope user"
    return f"mkdir -p {p} && cd {p} && {base}" if not os.path.isdir(e["projectPath"]) else f"cd {p} && {base}"


def version_lines(newest, loaded, project, heal=None, me=None):
    """doctor's version lines with every scope (XLI-475): [(kind, text)]. When a copy is older than the newest reviewed
    release, the scopes disagree, or (XLI-500) there is more than one copy or no user copy, the self-update pass runs
    first (its own hour, pin and off rules; heal() for tests), and a problem is named only when that fix could not be
    done: the scopes, their versions, which copy this session loaded, and who can fix it, with the exact fix. A list that
    can't be read, or one current copy: version_report as before."""
    plugins, entries = installed_entries()
    running = loaded or PLUGIN_VERSION or "unknown"
    if entries is None:
        return version_report(newest, installed_version(), loaded)
    # the newest reviewed release; only when it can't be read, the newest installed copy (a copy newer than the
    # release, a local build, is never a reason to call the others old)
    target = newest if version_tuple(newest) else max((e["version"] for e in entries), key=version_tuple)
    healed = None
    if scopes_signature() or any(version_tuple(e["version"]) < version_tuple(target) for e in entries):
        healed = (heal or (lambda: self_update_locked(tidy=False, trigger="doctor")))()
        plugins, entries = installed_entries()
        if entries is None:
            return version_report(newest, installed_version(), loaded)
    nxt = next_session_version(project, entries)
    scopes = ", ".join(f"{scope_name(e)} {e['version']}" for e in entries)
    first = (f"version: this session runs datastash {running}; installed: {scopes}; a new session here loads "
             f"{nxt or 'no copy (no scope applies to this folder)'}; newest: {newest or 'could not be read right now'}.")
    extras = extra_copies(entries)
    no_user = bool(extras) and not any(e.get("scope") == "user" for e in entries)  # beside only an admin's copy: fine
    old = [e for e in entries if e not in extras and version_tuple(e["version"]) < version_tuple(target)]
    rec = read_json(SELF_UPDATE_FILE, {})
    off = next((r["enable_failed"] for r in rec.get("scopes") or [] if isinstance(r.get("enable_failed"), str)), None)
    if off and _user_enabled() is not True:
        return [("note", first), ("problem", f"version: {off}; a new session loads no datastash. Not fixed: run the "
                                             "fix below."),
                ("fix", f"claude plugin enable {PLUGIN_ID} --scope user")]
    if not old and not extras and not no_user:
        lines = [("ok" if version_tuple(running) == version_tuple(nxt) or nxt is None else "note", first)]
        done = rec.get("scopes") or [] if healed in ("updated", "partial") else []
        up = [r["scope"] for r in done if r.get("result") in ("updated", "installed")]
        gone = [f"{r['scope']} {r.get('from')}" for r in done if r.get("result") == "removed"]
        if up:
            lines.append(("fixed", "version: brought " + ", ".join(up)
                          + f" to datastash {target} (every scope datastash is installed in now has it)."))
        if gone:
            lines.append(("fixed", f"version: removed the other datastash copies ({', '.join(gone)}); one copy is left: "
                                   f"{scopes}."))
        if version_tuple(nxt) and version_tuple(running) and version_tuple(nxt) > version_tuple(running) \
                and not any(version_tuple(e["version"]) > version_tuple(nxt) for e in entries):
            lines[0] = ("note", first + " " + _session_moves_line(project, nxt))
        return lines
    # some copy is still older, or still there: say why the plugin could not fix it, and who can
    which = next((e for e in entries if _entry_applies(e, project) and e["version"] == running), None)
    loaded_txt = (f"this session loaded {running}" + (f" (the {scope_name(which)} copy)" if which else "")
                  + f", and a new session here loads {nxt or 'no copy'}")
    res = rec.get("result") if healed in (None, "recent", "busy") else healed  # within the hour: the last pass's own result
    whys = {r.get("scope"): r.get("why") for r in rec.get("scopes") or [] if r.get("why")}
    what = []
    if old:
        what.append(f"{', '.join(scope_name(e) + ' ' + e['version'] for e in old)} is older than {target}")
    if no_user:
        what.append("there is no user-scope copy (the one copy datastash keeps)")
    if extras:
        what.append(f"{', '.join(scope_name(e) + ' ' + e['version'] for e in extras)} should be removed (datastash "
                    "keeps only the user copy)")
    what = "; ".join(what)
    if res == "off":
        who = ("self-update is off on this computer (the person's own choice), so the plugin does not change it; the "
               "person can type \"turn on self-update\", or run the fix below")
    elif res in ("recent", "busy", "checking", "current") and not whys:
        return [("note", first),
                ("note", f"version: {what}; {loaded_txt}. The plugin fixes it by itself: {_doctor_when(project, me)}. "
                         "Nothing to do.")]
    elif res == "pin-mismatch":
        return [("note", first),
                ("note", f"version: datastash {target} is tagged but the catalog does not pin it yet, so nothing is "
                         "changed until it does (a release in progress); the plugin tries again 15 minutes after its last "
                         f"try: {_doctor_when(project, me)}. Nothing to do.")]
    elif whys:
        who = "; ".join(f"{s}: {w}" for s, w in whys.items())
    else:
        why = {"no-release": "the release list could not be read right now",
               "marketplace-failed": "Claude Code could not refresh the datastash catalog",
               "not-installed": "this copy is not one Claude Code installed from the datastash marketplace"}.get(
                   res, f"the plugin's update could not finish ({_clean(res, 40) or 'no result'})")
        who = (f"{why}: a development copy never updates itself, so update it the way it was put there, or run the "
               "fix below" if res == "not-installed" else
               f"{why}; the plugin tries again by itself ({_doctor_when(project, me)}), or run the fix below")
    out = [("note", first),
           ("problem", f"version: datastash is installed in {len(entries)} scope{'s' if len(entries) != 1 else ''} and "
                       f"{what}; {loaded_txt}. Not fixed: {who}.")]
    if extras and not no_user and _user_enabled() is not True:
        out.append(("fix", f"claude plugin enable {PLUGIN_ID} --scope user"))  # first: the copy that stays must load
    for e in old:
        w = whys.get(scope_name(e)) or ""
        if e.get("scope") == "user" and not w.startswith("Claude Code's plugins file"):
            out.append(("fix", f"claude plugin marketplace update {MARKETPLACE_NAME} && {_scope_fix_cmd(e)}"))
    if no_user and not any(w.startswith("Claude Code's plugins file") for w in whys.values()):
        out.append(("fix", f"claude plugin marketplace update {MARKETPLACE_NAME} && claude plugin install {PLUGIN_ID} "
                           "--scope user"))
    for e in extras:
        w = whys.get(scope_name(e)) or ""
        if "another user" in w or w.startswith("Claude Code's plugins file") or w.startswith("Claude Code's scope"):
            continue  # not this user's to change: the problem line says who can
        cmd = _remove_fix_cmd(e)
        if cmd:
            out.append(("fix", cmd))
    return out


def _session_moves_line(project, version):
    """XLI-521: a running session on an older copy than the installed one: it moves at the end of this turn with no
    restart (and which parts still need /reload-plugins or a new session), or, when it can't switch (self-update off, a
    development copy), the new-session line."""
    try:
        t = switch_target(project)
    except Exception:  # noqa: BLE001
        t = None
    if t is None:
        return NEW_SESSION_LINE.format(version=version)
    parts = reload_parts(os.environ.get("DATASTASH_LOADED_ROOT") or os.path.realpath(PLUGIN_ROOT), t[1])
    return (f"This session moves to datastash {t[0]} at the end of this turn, with no restart"
            + (f"; its new {_parts_text(parts)} load only with /reload-plugins (typed by the person) or in a new "
               "session." if parts else "."))


def _doctor_when(project, me):
    """XLI-521: when this session gets the fix, for its real state (a listener or not); the doctor line's words."""
    if not os.environ.get("CLAUDE_CODE_SESSION_ID") and not (me or {}).get("sid"):
        return ("at the next session start, or in a running session by its listener's hourly check or a typed prompt "
                "after the hour")
    return self_update_when(session_has_listener(project, me))


def version_report(newest, on_disk, running=None):
    """doctor's version lines: [(kind, text)], kind ok/note/problem/fix."""
    running = running or PLUGIN_VERSION or "unknown"
    disk = on_disk or running
    first = (f"version: this session runs datastash {running}; installed: {disk}; newest: "
             f"{newest or 'could not be read right now'}.")
    have = max((v for v in (running, on_disk) if version_tuple(v)), key=version_tuple, default=None)
    if not newest:
        return [("note", first)]
    if have is None or version_tuple(have) < version_tuple(newest):
        return [("note", first),
                ("problem", f"version: this computer is behind (datastash {have or running}, newest {newest}). Update "
                            "in a terminal, then restart Claude Code."),
                ("fix", UPDATE_CMD)]
    if version_tuple(running) is not None and version_tuple(running) < version_tuple(have):
        return [("note", first + " " + NEW_SESSION_LINE.format(version=have))]
    return [("ok", first)]
