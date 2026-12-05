"""XLI-692: every row of a datastash tab, paged until the server says there are no more.

Loaded by plugins/datastash/scripts/datastash (by path, beside it). No row limit and no page limit of any kind: the only
stop besides the server's own "no more" is a loop guard on a cursor the server already gave (it would never end).
A read that can't finish raises; it never hands back part of a tab as if it were the whole tab."""


class PagingBroken(ValueError):
    """The server's paging could not be followed to the end (a repeated cursor, or more rows but no cursor)."""


def all_rows(get_page):
    """Every row, in the server's order. get_page(cursor) answers one page (cursor None for the first) as the rows GET's
    body: {"rows": [...], "more": bool, "cursor": str}. Errors from get_page are raised as they are."""
    out, cursor, seen = [], None, set()
    while True:
        body = get_page(cursor)
        if not isinstance(body, dict):
            raise PagingBroken("a page of rows was not an object")
        rows = body.get("rows")
        if rows is None:
            rows = []
        if not isinstance(rows, list):
            raise PagingBroken("a page of rows was not a list")
        out.extend(rows)
        if not body.get("more"):
            return out
        nxt = body.get("cursor")
        if not isinstance(nxt, str) or not nxt:
            raise PagingBroken("the server said more rows but gave no cursor")
        if nxt in seen:
            raise PagingBroken("the server repeated a cursor")
        seen.add(nxt)
        cursor = nxt
