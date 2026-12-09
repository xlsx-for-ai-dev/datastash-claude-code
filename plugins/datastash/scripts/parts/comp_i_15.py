def _vis_line_ok(line, kind, names):
    """True when the server's line is X6's fixed line (src/agents/agent-notes.ts visibilityLine) over names from this
    list only: nothing else the server could say is shown as the plugin's line."""
    if not isinstance(line, str) or len(line) > 4000 or not names:
        return False
    alt = "|".join(re.escape(n) for n in sorted(set(names), key=len, reverse=True))
    q = f'"(?:{alt})"'
    now = (f"{q} is private now: it shares nothing with your other agents\\." if kind == "private" else f"{q} is public now\\.")
    same = f"{q}(?:, {q})* (?:is|are) already {kind}, or switched off\\."
    return re.fullmatch(f"(?:{now})(?: {now})*(?: {same})?|{same} Nothing changed\\.", line) is not None


def vis_line(kind, changed, unchanged):
    """The same fixed line, made here from list names (when the server's is not that line)."""
    on = kind == "private"
    lines = [f'"{n}" is private now: it shares nothing with your other agents.' if on else f'"{n}" is public now.'
             for n in changed]
    if unchanged:
        lines.append(", ".join(f'"{n}"' for n in unchanged) + f" {'is' if len(unchanged) == 1 else 'are'} already "
                     f"{kind}, or switched off.")
    if not changed:
        lines.append("Nothing changed.")
    return " ".join(lines)
