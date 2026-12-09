def _when_text(v):
    m = _WHEN_RE.fullmatch(v.strip()) if isinstance(v, str) else None
    return f"{m.group(1)} {m.group(2)}{' UTC' if m.group(3) else ''}" if m else None


def chatstash_setting(body):
    """{state, by, at} from the chatstash route's answer or a _meta.datastash_settings object, else None."""
    c = body.get("chatstash") if isinstance(body, dict) else None
    if not isinstance(c, dict) or c.get("state") not in ("on", "off"):
        return None
    by = c.get("set_by")
    by = show_name(by).replace('"', "'") if isinstance(by, str) and by.strip() else None
    return {"state": c["state"], "by": by, "at": _when_text(c.get("set_at"))}


def chatstash_line(st):
    """The fixed note for a setting: on or off, who set it and when."""
    by = f'"{st["by"]}"' if st["by"] else None
    who = (CHATSTASH_WHO.format(by=by, at=st["at"]) if by and st["at"] else CHATSTASH_WHO_BY.format(by=by) if by else
           CHATSTASH_WHO_AT.format(at=st["at"]) if st["at"] else CHATSTASH_WHO_NONE)
    return (CHATSTASH_ON if st["state"] == "on" else CHATSTASH_OFF).format(who=who)


def _chat_sig(st):
    return [st["state"], st["by"], st["at"]]
