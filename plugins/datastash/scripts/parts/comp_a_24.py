def _who_block(r):
    v = lambda k: _clean(r.get(k), 300) or "-"  # noqa: E731
    lines = [f"{_clean(r.get('agent'), 64)}" + (f" ({v('other names')})" if _clean(r.get("other names")) else "")]
    lines += [f"  - Line: {v('line')}", f"  - Does: {v('does')}", f"  - Computer / OS user: {v('computer / OS user')}",
              f"  - Reach: {v('reach')}",
              f"  - Setup: plugin {v('plugin (installed / running)')}; registered {v('registered')}; typed sync "
              f"{v('typed sync')}",
              f"  - Missing: {v('full-DDS missing')}",
              f"  - Next step: {v('next step')}" + (f" ({v('who does it')})" if _clean(r.get("who does it")) else ""),
              f"  - Last checked: {v('last checked')}"]
    return lines


def who_text(kind, words, agent, here):
    """The answer, plain text the plugin shows itself, or None (a named agent that is not in the tab: not ours)."""
    rows = _who_rows(agent) or {}
    if kind == "self":
        mine = merge_setup_row(rows.get(agent["name"].strip().casefold()), setup_row_cells(agent, here))
        return "\n".join(["Who I am (from the Setup tab):"] + _who_block(mine))
    if kind == "all":
        if not rows:
            return "The Setup tab has no rows yet."
        lines = [f"Your agents (from the Setup tab, {len(rows)}):"]
        for _k, r in sorted(rows.items()):
            extra = "; ".join(x for x in (_clean(r.get("does"), 160), _clean(r.get("computer / OS user"), 80),
                                          "reach: " + (_clean(r.get("reach"), 80) or "-")) if x)
            lines.append(f"  - {_clean(r.get('agent'), 64)}"
                         + (f" ({_clean(r.get('other names'), 120)})" if _clean(r.get("other names")) else "")
                         + f": {extra}")
        return "\n".join(lines)
    w = _fold_words(words)
    hits = [r for r in rows.values() if w in _row_names(r)]
    if agent is not None and w in {_fold_words(agent["name"])}:
        hits = hits or [merge_setup_row(None, setup_row_cells(agent, here))]
    if len(hits) != 1:
        return None
    return "\n".join(["From the Setup tab:"] + _who_block(hits[0]))
