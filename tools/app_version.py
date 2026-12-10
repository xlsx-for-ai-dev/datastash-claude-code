"""XLI-895: app manifest versions (Codex, Gemini) may trail the Claude plugin version, never ahead of it.
plain() uses the XLI-880 diff check's rule: a str of x.y.z digits, compared as int tuples."""
import re


def _vt(v):
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", v) if isinstance(v, str) else None
    return tuple(map(int, m.groups())) if m else None


def plain(v):
    return _vt(v) is not None


def never_ahead(app, claude):
    a, c = _vt(app), _vt(claude)
    return a is not None and c is not None and a <= c
