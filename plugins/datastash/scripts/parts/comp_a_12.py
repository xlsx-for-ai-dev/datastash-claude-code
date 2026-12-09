def _name_hit(text, want):
    return isinstance(text, str) and _phrase(text) == want


def _off_matches(name):
    """The off folders the person means by name (the name they used, or the folder's name)."""
    want = _phrase(name)
    return sorted(f for f, n in off_folders().items()
                  if _name_hit(n, want) or _name_hit(os.path.basename(f.rstrip("/")), want))


def _known_match(name):
    """A folder of this user on this computer that the person means by name (its name, its path or ~/path), else None."""
    want = _phrase(name)
    home = os.path.realpath(HOME)
    for f in known_folders():
        rp = os.path.realpath(f)
        tilde = "~" + rp[len(home):] if _within(rp, home) else None
        if want in (_phrase(os.path.basename(rp.rstrip("/"))), _phrase(rp), _phrase(tilde or "")):
            return rp
    return None
