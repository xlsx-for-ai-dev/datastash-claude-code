def _held_card_asked(inp, here):
    """XLI-615: whether this call names a card at all (an Agent call's description, else this session's card), so a
    folder agent's edit with no card makes no workbook call."""
    ti = inp.get("tool_input") if isinstance(inp.get("tool_input"), dict) else {}
    if inp.get("tool_name") in SPAWN_TOOLS:
        return held_card(ti.get("description")) is not None
    return card_of_session(here, held_card) is not None


def held_card_deny(inp):
    """PreToolUse: an Agent call for a card another agent holds, or a file edit while this session's card is held by
    another agent: refused with the plain line. None otherwise (and whenever it can't tell)."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") != "PreToolUse":
        return None
    tool = inp.get("tool_name")
    if tool not in SPAWN_TOOLS and tool not in EDIT_TOOLS:
        return None
    ti = inp.get("tool_input") if isinstance(inp.get("tool_input"), dict) else {}
    if tool in SPAWN_TOOLS:
        card = held_card(ti.get("description"))
    else:
        if inp.get("agent_id"):
            return None  # a subagent's card is its description, checked when it was started
        card = None
    agent, key, here = _held_agent(inp) if (card or tool in EDIT_TOOLS) else (None, None, None)
    if agent is None:
        return None
    if card is None:
        card = card_of_session(here, held_card)
    if card is None:
        return None
    holder = held_cached(agent, key, card, fresh=0 if tool in SPAWN_TOOLS else HELD_CHECK_SECONDS)
    if holder is None:
        return None
    line = held_line(card, holder)
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": line}}


def load_facts(agent, key, timeout=HELD_TIMEOUT):
    """The Team tab's facts, newest first: [(fact, source, date)]. [] when there is no Team tab here."""
    rows = all_tab_rows(key, agent["workbook_id"], TEAM_TAB, timeout, deadline=time.time() + timeout)
    if rows is None:
        return []
    out = []
    for r in rows:
        c = r.get("cells") if isinstance(r, dict) and not r.get("deleted") else None
        if not isinstance(c, dict):
            continue
        fact = c.get("fact")
        if not (isinstance(fact, str) and fact.strip()):
            fact = "; ".join(f"{k}: {v}" for k, v in c.items() if v not in (None, "") and not isinstance(v, (dict, list)))
        if fact.strip():
            out.append((fact, c.get("source"), c.get("date")))
    out.reverse()
    return out


def facts_line(facts):
    if not facts:
        return None
    items = []
    for i, (fact, source, date) in enumerate(facts, 1):
        tail = ", ".join(x for x in (_clean(source, 64), _clean(date, 32)) if x)
        items.append(f"{i}. {_clean(fact, 300)}" + (f" ({tail})" if tail else ""))
    return f"{FACTS_NOTE}: " + " ".join(items)


def session_extras(agent, key, here, out):
    """The session start's held-card line and remembered facts (in a helper thread): out["lines"]."""
    lines = []
    try:
        card = card_of_session(here, held_card)
        holder = held_cached(agent, key, card, fresh=0) if card else None
        if holder:
            lines.append(held_line(card, holder))
    except Exception:  # noqa: BLE001
        pass
    try:
        f = facts_line(load_facts(agent, key))
        if f:
            lines.append(f)
    except Exception:  # noqa: BLE001
        pass
    out["lines"] = lines
    try:  # XLI-497: datastash's word on whether estimates are off, kept for the checklist note (read after this thread)
        est_fetch(key, timeout=3)
    except Exception:  # noqa: BLE001
        pass


def skills_sync_kick(agent, here):
    """The kept skills, synced in the background (the hook goes on at once)."""
    if agent is None or is_person(agent):
        return
    try:
        spawn_detached([sys.executable, os.path.realpath(__file__), "--agent", agent["name"], "skills-sync",
                        "--folder", here or ""], here if here and os.path.isdir(here) else HOME)
    except OSError:
        pass


def _skill_dir_name(name):
    d = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:64].strip("-")
    return d or None


def _sha(text):
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def skill_file_text(name, description, body):
    """SKILL.md as Claude Code reads it: the saved text as it is when it has its own front matter, else with one."""
    if body.lstrip().startswith("---"):
        return body if body.endswith("\n") else body + "\n"
    desc = _clean(description, 1000) or f"The kept skill {_clean(name, 200)}."
    return (f"---\nname: {json.dumps(_skill_dir_name(name))}\ndescription: {json.dumps(desc)}\n---\n\n"
            + body + ("" if body.endswith("\n") else "\n"))


def sync_skills(agent, key, skills_dir=None, timeout=30):
    """Writes the person's own kept skills that are new or changed here. Answers (written, skipped)."""
    skills_dir = skills_dir or SKILLS_DIR
    listed, cursor = [], None
    for _ in range(100):
        args = {"limit": 500}
        if cursor:
            args["cursor"] = cursor
        err, page = mcp_tool(key, "list_skills", args, timeout=timeout, path=SKILLS_MCP_PATH)
        if err:
            return 0, 0
        listed += [x for x in page.get("skills") or [] if isinstance(x, dict)]
        cursor = page.get("next_cursor")
        if not cursor:
            break
    with StateLock("skills-sync"):
        st = read_json(SKILLS_SYNC_PATH, {})
        st = st if isinstance(st, dict) else {}
        done = st.get("skills") if isinstance(st.get("skills"), dict) else {}
        written = skipped = 0
        for s in listed:
            name = s.get("name")
            if s.get("owner") != "you" or s.get("written_by") or not isinstance(name, str) or not name.strip():
                continue  # only the person's own skills; the built-in starter and others' shares are not written
            d = _skill_dir_name(name)
            ver = s.get("latest_version")
            if d is None or not isinstance(ver, int):
                continue
            mine = done.get(d) if isinstance(done.get(d), dict) else None
            path = os.path.join(skills_dir, d, "SKILL.md")
            try:
                with open(path, encoding="utf-8") as f:
                    now = _sha(f.read())
            except OSError:
                now = None
            if now is not None and (mine is None or mine.get("sha") != now):
                skipped += 1  # a skill folder this plugin did not write, or one changed here since: never overwritten
                continue
            if now is not None and mine is not None and mine.get("version") == ver:
                continue
            err, got = mcp_tool(key, "get_skill", {"name": name}, timeout=timeout, path=SKILLS_MCP_PATH)
            body = got.get("text") if not err else None
            if not isinstance(body, str) or not body.strip():
                continue
            text = skill_file_text(name, s.get("description"), body)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".datastash-tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, path)
            done[d] = {"name": name, "version": ver, "sha": _sha(text)}
            written += 1
        st["skills"] = done
        st["at"] = int(time.time())
        ensure_dirs()
        write_private(SKILLS_SYNC_PATH, json.dumps(st))
    return written, skipped
