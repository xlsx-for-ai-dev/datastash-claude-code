RESERVED_NAMES = ("person", "datastash", "@feedback")
# 1.0.11 review 2: the words the name commands (uninstall, make <names> private/public) read as words, never as names:
# "all" (every agent), "this" (this session's agent) and "and" (a separator). No agent is ever named like one of them.
PICK_WORDS = ("all", "this", "and")
# Latin look-alikes of the letters in PICK_WORDS (Cyrillic, Greek, fullwidth is folded by NFKC), for name_reserved only.
_PICK_LOOKALIKE = str.maketrans("аαіιɩӏⅼѕτһԁոпη", "aaiiillsthdnnn")


def pick_word_like(v):
    """The pick word (all, this, and) a name reads as, compared case-insensitively, trimmed, and folded the way the name
    commands fold names (spaces, dashes, dots, look-alike letters), else None."""
    if not isinstance(v, str):
        return None
    f = fold_name(v.translate(_PICK_LOOKALIKE))
    return next((w for w in PICK_WORDS if v.strip().casefold() == w or f == fold_name(w)), None)


# 1.0.11 final (PM ruling): an agent name is plain ASCII: only letters a-z, digits, "-", "_" and "." (compared ignoring
# case, so A-Z are the same letters). No look-alike or invisible letter can reach a name, so none can pass for another.
PLAIN_NAME_RE = re.compile(r"[A-Za-z0-9._-]+")


def plain_name(v):
    """True when v is a plain agent name: only ASCII letters, digits, "-", "_" and "."."""
    return isinstance(v, str) and PLAIN_NAME_RE.fullmatch(v) is not None


def ascii_text(v):
    """True when v is printable ASCII only (space to "~"): no look-alike, invisible, format or control character."""
    return isinstance(v, str) and all(" " <= ch <= "~" for ch in v)


def name_reserved(name):
    """True when a new agent may never be named `name`: not a plain name, a reserved name (person, datastash, @feedback)
    or one as a whole word (as the server reads it: "datastash-bot", "p.e.r.s.o.n"), or a pick word."""
    return not plain_name(name) or name.strip().lower() in RESERVED_NAMES or pick_word_like(name) is not None \
        or reserved_word_in(name)


def reserved_word_in(name):
    """XLI-419 (the quick check's bad_agent_name): the server refuses a name whose words, or whose letters run together,
    are "person" or "datastash" (src/agents/store.ts reservedNameLike)."""
    if not isinstance(name, str):
        return False
    low = name.strip().lower()
    return re.sub(r"[^a-z0-9@]", "", low) in RESERVED_NAMES or any(
        w in ("person", "datastash") for w in re.split(r"[^a-z0-9]+", low))


def without_reserved_words(name):
    """The folder's name with the reserved words dropped ("datastash-claude-code" -> "claude-code"); "" when none is left."""
    if not reserved_word_in(name):
        return name
    keep = [w for w in re.split(r"[-_.]+", name) if w and w.lower() not in ("person", "datastash")]
    v = plain_agent_name("-".join(keep))
    return "" if not v or reserved_word_in(v) else v


BOT_NAME_FALLBACK = "mausbot-bot"  # XLI-652 P2: a bot's agent name when its own name gives no usable one


def bot_name_header(folder):
    """XLI-652 P2: DDS-Folder-Name for a call keyed to folder: the MausBot bot's name (bot_here) made a plain agent name
    (lower-case, whitespace to "-", only a-z 0-9 . _ -, ends stripped, at most 64), reserved words dropped; a name that
    is still reserved, a pick word, or has a word that folds to person or datastash is BOT_NAME_FALLBACK. Never the bot
    id. None when folder is no bot's."""
    bot = bot_here(folder)
    if bot is None:
        return None
    v = re.sub(r"\s+", "-", str(bot.get("name") or "").lower())
    v = re.sub(r"[^a-z0-9._-]", "", v).strip("-._")[:64].strip("-._")
    v = without_reserved_words(v) if v else ""
    if not v or name_reserved(v) or any(fold_name(w) in ("person", "datastash") for w in re.split(r"[-_.]+", v) if w):
        return BOT_NAME_FALLBACK
    return v


RESERVED_NAME_LINE = ('"{name}" is a word the datastash name commands keep ("all", "this", "and"), so no agent is named '
                      "like it. Pick another name. Nothing was saved.")
NOT_PLAIN_NAME_LINE = ('"{name}" is not a plain agent name: a name has only the letters a-z, digits, "-", "_" and "." '
                       "(no spaces, accents, look-alike or invisible letters). Pick another name. Nothing was saved.")
NOT_ASCII_NAME_LINE = ('"{name}" has a character that is not plain ASCII (an accent, a look-alike or invisible letter), so '
                       "it is never an agent name here. Type the name with plain letters. Nothing was saved.")
