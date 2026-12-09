def _ago(t, now):
    if not t:
        return "time unknown"
    d = max(0, now - t)
    if d < 60:
        return "just now"
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if d < 86400:
        return f"{int(d // 3600)} h ago"
    return f"{int(d // 86400)} d ago"


def _dim(text):
    """Shown dimmed (italic): a value past its freshness limit, never shown as current. Shown by the plugin itself
    (plain text): marked "(older)" instead."""
    if not text:
        return text
    if _PLAIN[0]:
        return text + " (older)"
    return "_" + text.replace("_", "\\_") + "_"


def _b(text):
    return text if _PLAIN[0] else f"**{text}**"


def _sentence(text):
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    return m.group(1) if m else text


def _stale(t, limit, now):
    return not t or now - t > limit


def context_line(r, now):
    """branch · PR (GitHub's age) · tests · last change · when the agent wrote this. Values past their limit are
    dimmed; unknown values are left out."""
    c = r["context"]
    parts = []
    if c["branch"]:
        parts.append(c["branch"])
    pr = c["pr"]
    if pr:
        word = f"PR #{pr}" if pr.isdigit() else (pr if re.match(r"(?i)(pr|no pr)\b", pr) else f"PR {pr}")
        parts.append(word)
    if c["tests"]:
        parts.append(c["tests"] if c["tests"].lower().startswith("tests") else f"tests {c['tests']}")
    if c["last_change"]:
        parts.append(f"last: {c['last_change']}")
    parts.append(_ago(r.get("updated_at"), now))
    return " · ".join(parts)


def card_line(c):
    """XLI-12 title: built ✓ · merged ✓ · [review: Opus FAIL at abc123, CI red] · blocker: the owner"""
    head = c["id"] + (f" {c['title']}" if c["title"] else "")
    if not c["step"]:
        steps = [f"[{c['review']}]"] if c["review"] else []
    else:
        i = CARD_STEPS.index(c["step"])
        steps = [f"{CARD_STEP_WORDS[x]} ✓" for x in CARD_STEPS[:i]]
        now_word = CARD_STEP_WORDS[c["step"]] + (f": {c['review']}" if c["review"] and c["step"] == "review" else "")
        steps.append(f"{now_word} ✓" if c["step"] == "live_check" else f"[{now_word}]")
    return head + ": " + " · ".join(steps or ["step unknown"]) + (f" · blocker: {c['blocker']}" if c["blocker"] else "")


def extra_lines(r):
    """The dim lines under the context line: cards, what is running, health. Only what the agent has."""
    out = [card_line(c) for c in r["cards"]]
    if r["running"]:
        out.append("running: " + "; ".join(x["what"] + (f" on {x['on']}" if x["on"] else "") + (" (STUCK)" if x["stuck"] else "")
                                           for x in r["running"]))
    h = r["health"]
    hp = []
    if h["new_errors"] not in ("", "0"):
        hp.append(f"{h['new_errors']} new error{'s' if h['new_errors'] != '1' else ''} since the deploy")
    if h["failing_checks"]:
        hp.append("failing live check" + ("s" if len(h["failing_checks"]) > 1 else "") + ": " + ", ".join(h["failing_checks"]))
    if h["note"]:
        hp.append(h["note"])
    if hp:
        out.append("health: " + " · ".join(hp))
    if r["waiting_on"]:
        out.append("waiting on: " + "; ".join((f"{x['who']} for " if x["who"] else "") + x["what"] for x in r["waiting_on"]))
    if r["done_asked"]:
        out.append("you asked: " + "; ".join(x["request"] + (" ✓" + (f" ({x['proof']})" if x["proof"] else "") if x["done"]
                                                              else " (not done yet)") for x in r["done_asked"]))
    return out


def _active(r):
    return bool(r["asks"] or extra_lines(r))


def ask_line(a):
    text = a["text"].rstrip()
    q = text.endswith("?")
    core = text[:-1].rstrip() if q else text
    out = core + (f" ({a['touches']})" if a["touches"] else "") + ("?" if q else "")
    for word, v in (("If yes", a["if_yes"]), ("If no", a["if_no"])):
        if v:
            out += f" {word}: {v}" + ("" if v[-1] in ".!?" else ".")
    return out


def _doing(r, now, one=False):
    text = (_sentence(r["doing"]) if one else r["doing"]) if r["doing"] else "No status written yet."
    cut = _CUT_OFF[0].get(str(r.get("agent") or "").casefold()) if _CUT_OFF[0] else None
    if cut:  # XLI-518: its key was refused and not healed: never an old status shown as if it were current
        return f"{cut}. Last status: " + (_dim(text) if r["doing"] else text)
    return _dim(text) if r["doing"] and _stale(r.get("updated_at"), TEXT_STALE, now) else text


# XLI-518 (12-01): an agent of this computer whose key datastash refused and the plugin has not healed yet: the status
# list labels it plainly ("cut off since 11-26"), in front of its last status. Read from this computer's own agent files
# only (no network): an agent on another computer shows as before.
_CUT_OFF = [None]  # {agent name casefolded: label} while one list is drawn
