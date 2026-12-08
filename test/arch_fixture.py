"""Fixture F of the XLI-754 plan (Appendix A), shared by the tools/arch tests (test_arch_*.py): the in-memory plugin
program, areas table, kset and baseline texts. Moved byte-exact from test_arch_place.py (XLI-755 untangle; XPM ruling
R-832-2: a third user moves them to a shared helper). The tests only ever write these texts, never read a plugin path."""


LISTED = {
    1: 'import re',
    2: r'KEY_FUNC_RE = re.compile(r"\b(?:read_key)\b")',
    3: 'class ApiError(Exception): pass',
    4: 'SHARED = 1',
    5: 'TIE = 2',
    6: 'INNER = 3',
    7: 'def FOLLOWER(): return INNER',
    8: 'LONELY = 4',
    9: 'SRC = "def claude_folder(h): return h"',
    10: 'exec(SRC)',
    11: 'def log(m): return m',
    12: 'def gone(): return log(0)',
    15: 'def c4(): return log(1)',
    16: 'def m5(): return TWICE',
    18: 'def a7(): return TIE, ApiError',
    19: 'def a8(): return SHARED',
    21: 'def cursor(): return 0',
    22: 'def h11(): return TIE',
    25: 'def h14(): return SHARED + SHARED',
    26: 'def h15(): return cursor()',
    28: 'def r17(): return claude_folder(1)',
    30: 'def p19(): return FOLLOWER()',
    31: 'TWICE = 1',
    36: 'TWICE = 2',
    40: 'def a29(): return KEY_FUNC_RE',
}
KSET = "K=log\n"
BASE_JSON = '{"D1": {"old_name": 0}}\n'


def _line(i):
    if i in LISTED:
        return LISTED[i]
    k = 0 if i <= 10 else (1 if i <= 12 else i - 11)
    return "X%d_%d = %d" % (k, i, i)


def datastash_text(parts=False):
    lines = [_line(i) for i in range(1, 115)]
    if parts:
        lines[40 - 1] = '_part("p1")'
    return "\n".join(lines) + "\n"


def areas_rows():
    rows = ["k\tstart\tend", "0\t1\t10", "1\t11\t12"]
    rows += ["%d\t%d\t%d" % (k, k + 11, k + 11) for k in range(2, 104)]
    return rows


def areas_text(rows=None):
    return "\n".join(areas_rows() if rows is None else rows) + "\n"
