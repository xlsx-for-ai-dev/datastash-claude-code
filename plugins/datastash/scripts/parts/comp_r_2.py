def self_check(agent, here):
    """[(id, what, state, step, who)] for every item the plugin can check (state True / False / None)."""
    out = []
    for _head, items in FULL_DDS:
        for iid, what, kind, step, who in items:
            if kind is not None:
                out.append((iid, what, _check_item(kind, agent, here), step, who))
    return out


def missing_items(checks):
    return [c for c in checks if c[2] is False]


def self_check_lines(checks):
    miss = missing_items(checks)
    if not miss:
        return ["Self-check: nothing missing that the plugin can check."]
    lines = ["Self-check, missing:"]
    lines += [f"  - {iid}: {_sentence(what)} Step: {step} ({who})." for iid, what, _s, step, who in miss]
    person = [f"{iid}: {step}" for iid, _w, _s, step, who in miss if who == "the person"]
    if person:
        lines.append("For the person to type: " + "; ".join(person) + ".")
    return lines


def checklist_text(agent, here, version=None):
    version = version or plugin_version()
    lines = [f"Full datastash (DDS) checklist, plugin {version}:"]
    hide = EST_OFF_ITEMS if est_off() else ()  # XLI-497: no C23 while estimates are off
    for head, items in FULL_DDS:
        lines.append(head)
        lines += [f"  - {iid}: {what}" for iid, what, _k, _s, _w in items if iid not in hide]
    lines += self_check_lines(self_check(agent, here))
    new = WHATS_NEW.get(version)
    if new:
        lines.append(f"What's new for your agent in {version}:")
        lines += [f"  - {x}" for x in new]
    return "\n".join(lines)


def _checklist_mark(s):
    return os.path.join(STATE, f"checklist-{s}.json")


def checklist_due(agent):
    return read_json(_checklist_mark(agent["slug"]), {}).get("version") != plugin_version()


def checklist_note(agent, here, force=False):
    """The checklist note for this agent once per plugin version (install, update), or None. Marks it given."""
    if agent is None or is_person(agent) or (not force and not checklist_due(agent)):
        return None
    try:
        text = checklist_text(agent, here)
        ensure_dirs()
        write_private(_checklist_mark(agent["slug"]), json.dumps({"version": plugin_version(), "at": int(time.time())}))
    except Exception as e:  # noqa: BLE001
        log(agent["slug"], f"checklist: {type(e).__name__}")
        return None
    return (f"{SETUP_NOTE}: the full-DDS checklist for this agent (install or a new plugin version). Read it; adopt what "
            "you need; for each missing item do its one step if it is yours, and tell the person once, in one short "
            "line, the steps that are theirs (never do a person's step yourself).\n" + text)


# --- the Setup tab row
def _utc_minute(t=None):
    return time.strftime("%Y-%m-%d %H:%MZ", time.gmtime(t or time.time()))
