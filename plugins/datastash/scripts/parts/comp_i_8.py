def _shown_full(v):
    """show_name without the 64-character cut ("" when nothing is left)."""
    v = "".join(ch for ch in str(v) if unicodedata.category(ch)[0] != "C" and ch not in "‎‏‪‫‬"
                "‭‮⁦⁧⁨⁩")
    return re.sub(r"\s+", " ", v).strip()


def show_name(v):
    """An agent name as the person sees it: no control or bidi characters, at most 64 characters (EPM MUST 2)."""
    return _shown_full(v)[:64] or "?"


_LOOKALIKE = str.maketrans("01i|53", "olllse")


def fold_name(v):
    """Names that differ only by case, spaces, dashes or look-alike letters fold the same (EPM MUST 2)."""
    v = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", show_name(v)).casefold())
    v = "".join(ch for ch in v if not unicodedata.combining(ch)).replace("rn", "m").translate(_LOOKALIKE)
    return re.sub(r"[\s_\-.]+", "", v)


def norm_list(body):
    """{list_id, agents: [{id, name, shut}]} from a ledger_agents_list answer (X2: {list_id, agents: [{agent_id, name,
    visibility "public" | "private"}]}), or None. Anything but "public" shows as private (fail closed)."""
    if not isinstance(body, dict) or not isinstance(body.get("list_id"), str) or not re.fullmatch(GRANT_ID_RE, body["list_id"].lower()):
        return None
    out = []
    for a in body.get("agents") if isinstance(body.get("agents"), list) else []:
        if isinstance(a, dict) and isinstance(a.get("agent_id"), str) and re.fullmatch(GRANT_ID_RE, a["agent_id"].lower()):
            out.append({"id": a["agent_id"].lower(), "name": show_name(a.get("name")), "shut": a.get("visibility") != "public",
                        "plain": plain_name(a.get("name"))})  # 1.0.11 final: the STORED name matches the strict rule
    return {"list_id": body["list_id"].lower(), "agents": out[:500]}


def list_lines(lst, head):
    return [head] + [f"- {a['name']} ({'private' if a['shut'] else 'public'})" for a in lst["agents"]]


_PICK_TOKEN_RE = re.compile(r'"([^"]*)"|“([^”"]*)”|([^\s,"“”]+)|(["“”])')
_RESERVED = ("all", "this")


def pick_tokens(text, keep_and=False):
    """The typed names as ([(token, quoted)], error | None). Tokens are split at whitespace, commas and the word "and";
    a double-quoted piece is one token (1.0.11 final: one with a space is never a plain name). Tokens are never joined
    into a longer name. keep_and: a bare "and" is kept as a token too (pick_check tells it from a name)."""
    out, err = [], None
    for m in _PICK_TOKEN_RE.finditer(text or ""):
        q, cq, word, stray = m.groups()
        if stray is not None:
            err = err or "quote"
        elif word is not None:
            if keep_and or word.casefold() != "and":
                out.append((word, False))
        else:
            out.append((q if q is not None else cq, True))
    return out, err


# Letters that show as blank but are not spaces or format characters (Hangul fillers, the blank braille cell).
_BLANK_LETTERS = "\u115f\u1160\u3164\uffa0\u2800"


def _listed_plain(a):
    """True when a listed agent's stored name is a plain name: the whole name matches PLAIN_NAME_RE (a-z, 0-9, "-", "_",
    ".", ignoring case). Anything else ("all,", "all and", "a b", "x;y", a look-alike) is an old-style name, never
    picked by name. An older saved list has no "plain": its shown name decides."""
    return a["plain"] if isinstance(a.get("plain"), bool) else plain_name(a["name"])


def _shape(v):
    """A name's shape for telling whether typed ASCII may stand for it: case, width, marks, spaces, "-", "_", ".",
    invisible and blank characters dropped, look-alike digits folded; every other character that is not ASCII is a
    wildcard (None) standing for any one letter."""
    v = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", str(v)).casefold())
    out = []
    for ch in v:
        if unicodedata.category(ch)[0] in "CMZ" or ch.isspace() or ch in "-_." or ch in _BLANK_LETTERS:
            continue
        out.append(ch.translate(_LOOKALIKE) if ch.isascii() else None)
    return out


def _shape_hit(tok_shape, shape):
    return len(tok_shape) == len(shape) and all(s is None or s == t for t, s in zip(tok_shape, shape))


def _subseq(part, word):
    it = iter(word)
    return all(ch in it for ch in part)


def _reads_as_words(shape):
    """The pick words a name that is not plain ASCII may read as: every word when it is at most 4 letters long once
    invisible ones are dropped (one odd letter can look like two: "aǁ"), else each of "all", "this", "and" its ASCII
    letters all fit inside, in order ("Ꭺll", "ᴛhis", "ᴀʟʟ"; a name with no ASCII letter at all fits every word)."""
    part = "".join(ch for ch in shape if ch is not None)
    return set(PICK_WORDS) if len(shape) <= 4 else {w for w in PICK_WORDS if _subseq(part, w)}


def _old_words(name):
    """The pick words an old-style listed name (as shown) may read as: for a name with a character that is not ASCII,
    by its shape (_reads_as_words); for a plain-ASCII one ("all,", "all and", "this,", "a n d", "this?") the word it
    reads as itself, as each token the parser would split it into, or with every character but a-z and 0-9 dropped
    (1.0.11 stored-name LOW 1: "all!", "(all)", "t,his"). "all" is in the set, but it never blocks: "all" alone always
    asks the person to confirm the whole list (see pick_check)."""
    if not name.isascii():
        return _reads_as_words(_shape(name))
    got = {pick_word_like(name), pick_word_like(re.sub(r"[^a-z0-9]", "", name.casefold()))}
    got |= {pick_word_like(t) for t, _ in pick_tokens(name, keep_and=True)[0]}
    return got - {None}


def _old_typed(text, lst):
    """The listed agents with an old-style name (one with a letter or digit) that the typed text holds as it is shown,
    ignoring case and runs of spaces, at token edges: "all," typed with "all," listed ("a b" is not held by "alpha
    beta"). Such a pick is refused whole ("old")."""
    t = _shown_full(text or "").casefold()
    return [a for a in lst["agents"] if not _listed_plain(a) and re.search(r"[A-Za-z0-9]", a["name"])
            and re.search(_old_edge(a["name"]), t)]


_PICK_SEP = '\\s,"“”'


def _old_edge(name):
    """The pattern finding a shown name in typed text, casefolded, starting and ending at a separator or the text's edge
    (an edge that is itself a separator, as in "all,", needs none)."""
    n = name.casefold()
    pre = "" if n[:1] in ' ,"“”' else f"(?<![^{_PICK_SEP}])"
    post = "" if n[-1:] in ' ,"“”' else f"(?![^{_PICK_SEP}])"
    return pre + re.escape(n) + post


def _pick_index(lst):
    """(listed plain names by casefold, how many listed names share each fold, [(pick word, agent)] for every listed
    agent named like a pick word, [(shape, agent, may read as a pick word)] for every listed agent whose stored name is
    not plain ASCII): built once per pick. An agent whose name is not plain ASCII is never picked by name, and while one
    that may read as "this" or "and" is listed ("ᴛhis", "this,", "a n d", _old_words) that word is refused too."""
    low, folds, kept, odd = {}, {}, [], []
    for a in lst["agents"]:
        f = fold_name(a["name"])
        folds[f] = folds.get(f, 0) + 1
        if not _listed_plain(a):
            odd.append((_shape(a["name"]), a, _old_words(a["name"])))
            continue
        low.setdefault(a["name"].casefold(), []).append(a)
        w = pick_word_like(a["name"])
        if w:
            kept.append((w, a))
    return low, folds, kept, odd


def _pick_match(tok, quoted, idx):
    """("reserved" | "kept" | "skip" | "one" | "two" | "unknown", ids) for one token. A pick word is never a name: a
    token that reads as one is "kept" when a listed agent is named like that word (ambiguous: refused), else the word
    itself unquoted ("reserved"; a bare "and" is a separator, "skip"), else "unknown". Otherwise the token must equal
    exactly one listed name, ignoring case, with no other listed name that differs from it only by case, spaces,
    dashes or look-alike letters; in double quotes, a name typed character for character as exactly one listed name
    picks it even then. 1.0.11 final: a token that is not plain ASCII is "ascii" (refused); "this" or "and" while an
    agent with an old-style name that may read as that word is listed is "odd-word"; a token that may stand for the name of an
    agent whose name is not plain ASCII is "odd" (same length, each odd letter standing for any one letter)."""
    low, folds, kept, odd = idx
    if not ascii_text(tok):
        return "ascii", []
    w = pick_word_like(tok)
    if w is not None:
        if any(k == w for k, _ in kept):
            return "kept", []
        # 1.0.11 stored-name HIGH (PM ruling): "this" and a bare "and" are refused only while an old-style listed
        # name may read as that very word; "all" is never blocked by one (alone it asks to confirm the whole list)
        if w != "all" and any(w in r for _, _, r in odd):
            return "odd-word", []
        if not quoted and tok.casefold() == "and":
            return "skip", []
        if not quoted and tok.casefold() in _RESERVED:
            return "reserved", []
        return "unknown", []
    if not plain_name(tok):  # 1.0.11 final: a typed name matches the same strict rule as a stored one
        return "notplain", []
    full = _shown_full(tok)
    if not full or len(full) > 64:  # cycle 2 LOW 1: never a match on the first 64 characters of a longer token
        return "unknown", []
    ts = _shape(full)
    if any(_shape_hit(ts, sh) for sh, _, _ in odd):
        return "odd", []
    same = low.get(full.casefold(), [])
    if not same:
        return "unknown", []
    if len(same) == 1 and folds.get(fold_name(full), 0) <= 1:
        return "one", [same[0]["id"]]
    exact = [a for a in same if a["name"] == full]
    return ("one", [exact[0]["id"]]) if quoted and len(exact) == 1 else ("two", [])


def pick_check(text, lst, own, reserved=True):
    """The one strict parser for every command that takes agent names (uninstall, make <names> private/public).
    (picked ids | "none" | None, the token that failed or None, why). "none" when no token names anything (the prompt is
    something else, and the failing token, if any, is still given); None refuses the whole command, changing nothing:
    typed text holding a listed old-style name as shown ("old": a stored name that is not a plain name, "all,", "a b"),
    a token that is not plain ASCII ("ascii"), not a plain name ("notplain"), unknown ("unknown") or matching two agents
    ("two"), a pick word while a listed agent is named like it ("kept") or one with an old-style name may read as it
    ("odd-word"), a token that may stand for such an agent ("odd"), "all"/"this" next to any other token ("mixed") or
    where they are not names ("reserved", when reserved is False), an unclosed quote ("quote"), more than 100 names
    ("many"). 1.0.11 stored-name HIGH (PM ruling): "all" typed alone (uninstall only) is never refused and never
    removes anything by itself: it is "confirm" (with every listed agent; why "all"), and the plugin asks the person to
    type "remove all N" (all_confirm_lines)."""
    toks, err = pick_tokens(text, keep_and=True)
    if reserved and not err and (text or "").strip().casefold() == "all":
        return ("confirm", None, "all") if lst["agents"] else (None, toks[0][0], "unknown")
    old = _old_typed(text, lst)
    if old:  # 1.0.11 final (PM ruling): an old-style name typed as listed is refused, whatever its tokens read as
        return None, old[0]["name"], "old"
    if reserved and any(not q and t.casefold() == "all" for t, q in toks):
        # 1.0.11 confirm review HIGH (PM ruling): typed "all" anywhere must be the whole input, "all" alone; with any
        # other token or stray separator ("all and", "and all", "all,", ", all", "all all") the command is refused
        return None, next(t for t, q in toks if not q and t.casefold() == "all"), "mixed"
    idx = _pick_index(lst)
    seen = [(t, q, *_pick_match(t, q, idx)) for t, q in toks]
    seen = [x for x in seen if x[2] != "skip"]
    hits = sum(1 for _, _, k, _ in seen if k in ("one", "two", "kept", "ascii", "odd", "odd-word")
               or (reserved and k == "reserved"))
    first_bad = next(((t, k) for t, _, k, _ in seen if k in ("unknown", "two", "notplain")), (None, "unknown"))
    if hits == 0:
        return "none", *first_bad
    if len(seen) > 100:  # cycle 2 LOW 2: after "names nothing", so a long ordinary prompt passes through
        return None, None, "many"
    if err:
        return None, '"', "quote"
    for why in ("ascii", "kept", "odd-word", "odd"):
        bad = next((t for t, _, k, _ in seen if k == why), None)
        if bad is not None:
            return None, bad, why
    res = [t for t, _, k, _ in seen if k == "reserved"]
    if res:
        if not reserved:
            return None, res[0], "reserved"
        if len(seen) > 1:
            return None, res[0], "mixed"
        # 1.0.11 confirm review HIGH (PM ruling): only a typed "this" alone picks this session's agent; never a fallback
        if res[0].casefold() == "this" and own:
            return [own], None, None
        return None, res[0], "unknown"
    if first_bad[0] is not None:
        return None, *first_bad
    picked = []
    for _, _, _, ids in seen:
        picked += [i for i in ids if i not in picked]
    return picked, None, None


def resolve_picks(text, lst, own, reserved=True):
    """The agent ids the person's typed names pick; "none" when no token names anything (the prompt is something
    else); "confirm" for "all" alone (nothing is picked until the person types "remove all N"); None when the whole
    command is refused (pick_check)."""
    return pick_check(text, lst, own, reserved)[0]


def all_confirm(lst):
    """The confirm step "all" opens: every listed agent's id and their count, bound to this list."""
    return {"n": len(lst["agents"]), "ids": [a["id"] for a in lst["agents"]], "list_id": lst["list_id"]}


def all_confirm_lines(lst):
    """The person's lines for "all": every listed agent by its shown name (old-style names too), then the one reply that
    goes ahead."""
    n = len(lst["agents"])
    return "\n".join(list_lines(lst, ALL_HEAD.format(n=n, s="" if n == 1 else "s")) + [ALL_CONFIRM_LINE.format(n=n)])


def all_confirmed(prompt, rec):
    """True when the person's reply is exactly "remove all N" for the confirm step open in rec, and the step still
    matches its list (same list id, the same agents, the count shown). Case and runs of spaces are ignored."""
    c, lst = rec.get("confirm"), rec.get("list")
    if not isinstance(c, dict) or not isinstance(lst, dict) or not isinstance(prompt, str):
        return False
    ids = [a["id"] for a in lst["agents"]]
    return (c.get("list_id") == lst["list_id"] and c.get("ids") == ids and c.get("n") == len(ids) and len(ids) > 0
            and " ".join(prompt.split()).casefold() == ALL_CONFIRM_TEXT.format(n=len(ids)))


def pick_refused_why(text, lst, own, reserved=True):
    """Why a pick was refused, naming the failing token and the listed names closest to it, or None."""
    _, tok, why = pick_check(text, lst, own, reserved)
    if why == "many":
        return "more than 100 names were typed"
    if why == "quote":
        return "a quote is not closed"
    if tok is None:
        return None
    t, names = show_name(tok) + ("..." if len(_shown_full(tok)) > 64 else ""), [a["name"] for a in lst["agents"]]
    q = lambda ns: ", ".join(chr(34) + n + chr(34) for n in ns)  # noqa: E731
    if why == "ascii":
        return (f'"{t}" has a character that is not plain ASCII (an accent, a look-alike or invisible letter); type '
                "names with plain letters a-z, digits, \"-\", \"_\" and \".\" only")
    if why == "kept":
        w = pick_word_like(tok)
        kept = [a["name"] for k, a in _pick_index(lst)[2] if k == w]
        return (f'"{t}" is a word this command keeps, never a name, and your agent {q(kept)} is named like it, so '
                "that agent can't be picked by name")
    if why in ("odd", "odd-word", "old"):
        odd = _pick_index(lst)[3]
        ts, w = _shape(_shown_full(tok)), pick_word_like(tok)
        if why == "old":
            who = [a["name"] for a in _old_typed(text, lst)]
        else:
            who = [a["name"] for sh, a, r in odd if (w in r if why == "odd-word" else _shape_hit(ts, sh))]
        names_ = f"{q(who[:3])}{' and others' if len(who) > 3 else ''}"
        head = {"odd-word": f'"{t}" is a word this command keeps, and your agent {names_} has an old-style name that '
                            f'may read as it, so "{t}" is refused while that agent is on the list',
                "odd": f'"{t}" may stand for your agent {names_}, which has an old-style name, so "{t}" is refused while '
                       "that agent is on the list",
                "old": f"your agent {names_} can't be picked by name"}[why]
        return head
    if why == "notplain":
        return (f'"{t}" is not a plain name: type names with plain letters a-z, digits, "-", "_" and "." only, as the '
                "list shows them")
    if why == "mixed":
        return f'"{t}" must be typed alone, never with other names'
    if why == "reserved":
        return f'"{t}" is not a name here; type the names exactly as the list shows them'
    if why == "two":
        close = [n for n in names if fold_name(n) == fold_name(tok)]
        head = f'"{t}" matches more than one agent'
        tail = "; type one in double quotes exactly as the list shows it"
        return head + (f" (closest exact names: {', '.join(chr(34) + n + chr(34) for n in close)})" if close else "") + tail
    low = {n.casefold(): n for n in names}
    close = [low[c] for c in difflib.get_close_matches(t.casefold(), list(low), n=3, cutoff=0.5)]
    head = f'"{t}" is not on the list'
    return head + (f" (closest exact names: {', '.join(chr(34) + n + chr(34) for n in close)})" if close else "")


def _way_out(text, lst, own, reserved):
    """True when the refusal is about an agent that can't be picked by name (an old-style name, or one named like a
    pick word): its line ends with OLD_STYLE_LINE, the one way out (1.0.11 stored-name HIGH; no web page)."""
    return pick_check(text, lst, own, reserved)[2] in ("old", "odd", "odd-word", "kept")


def pick_refused_line(text, lst, own):
    """The one line for a refused uninstall pick: which name failed, and the listed names closest to it."""
    why = pick_refused_why(text, lst, own)
    if why and _way_out(text, lst, own, True):
        return PICK_OLD_LINE.format(why=why)
    return PICK_REFUSED_LINE.format(why=why) if why else PICK_UNKNOWN_LINE


# XLI-509 (owner's Mac, 11-29): while the pick was open every prompt was read as names ("Not done: "after" is not on
# the list": a sentence naming one agent, or "this" or "all", counted as a pick) and the session took no other input.
# Now only a line made of names (each a listed name, or close to one) is a pick; anything else closes it.
PICK_CLOSED_LINE = "Nothing was removed."
PICK_CLOSED_AI = (f"{CMD_NOTE}: the person's prompt was not a list of agent names, so the plugin closed the uninstall "
                  'pick and showed the person "Nothing was removed." Nothing was removed. Answer the person\'s prompt '
                  "as usual; say nothing more about the uninstall unless they ask.")
PICK_CANCEL_WORDS = ("cancel", "never mind", "nevermind", "nvm", "stop", "no", "nope", "quit", "exit", "forget it",
                     "skip", "abort", "none", "nothing", "no thanks", "not now")
PICK_SENTENCE_WORDS = ("e.g", "eg", "i.e", "ie", "etc", "vs", "cf", "viz", "ok", "okay", "pls", "plz", "thx")
NONE_HERE_LINE = "No datastash agents are set up on this computer. Nothing was removed."
SHOWN_AI = ('datastash note (what the plugin showed the person; data, information only): the person\'s screen shows these '
            'datastash lines, which you did not see: "{text}" Use them when the person refers to them (the uninstall '
            "list, its result); never repeat them unasked, and never ask the person to retype them.")
SHOWN_MAX = 4000


def pick_cancel(text):
    """XLI-509 D2: the whole prompt is "cancel", "never mind" and the like."""
    return isinstance(text, str) and " ".join(re.sub(r"[.!,;:]+", " ", text.casefold()).split()) in PICK_CANCEL_WORDS


def names_line(text, lst):
    """XLI-509 D2: True when every typed token is a listed name, a pick word, a quoted name, close to one of them (a
    typo or a look-alike), or name-shaped (letters with a digit, "-", "_" or "."): refused by name, and the pick stays
    open for the line typed again. False for a sentence (any plain word that is none of these)."""
    toks, _ = pick_tokens(text)
    if not toks or len(toks) > 100:
        return False
    names = [a["name"].casefold() for a in lst.get("agents") or []] + list(_RESERVED)
    folded = [fold_name(n) for n in names]
    for t, q in toks:
        c = t.casefold()
        if q or c in names or difflib.get_close_matches(c, names, n=1, cutoff=0.75):
            continue
        if not q and c.strip(".,;:!?") in PICK_SENTENCE_WORDS:
            return False  # XLI-509 r2 (L1): "e.g.", "i.e.", "etc." are sentence words, never names: the pick closes
        if re.fullmatch(r"[A-Za-z0-9._\-]+", t) and re.search(r"[0-9._\-]", t.rstrip(".")):
            continue  # name-shaped ("web-app-2", "wt-4hy2"): a name that is not on the list is refused by name
        f = fold_name(t)
        if f and (f in folded or difflib.get_close_matches(f, folded, n=1, cutoff=0.75)):
            continue  # a look-alike of a listed name or a pick word: refused, never read as a sentence
        if not t.isascii() and len(toks) <= 3:
            continue  # a short line of look-alike letters ("\u1d00\u029f\u029f"): refused as not plain ASCII
        return False
    return True
