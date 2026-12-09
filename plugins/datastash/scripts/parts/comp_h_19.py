def _url_is_datastash_exact(url):
    """True only for an https URL whose host is exactly getdatastash.com (no subdomain, no user info, the default port)."""
    try:
        u = urllib.parse.urlsplit(url.strip()) if isinstance(url, str) else None
        port = u.port if u is not None else None
    except ValueError:
        return False
    return (u is not None and u.scheme.lower() == "https" and (u.hostname or "") == DATASTASH_HOST
            and u.username is None and u.password is None and port in (None, 443))


def _trusted_connector(inp, name):
    """XLI-391 review: a connector is datastash's for the chat_key, the _meta settings and install notes only when its
    configured URL is https on getdatastash.com itself (the plugin's own connector, or one the person added by that
    URL); never by a name containing "datastash", and never a server whose URL this computer can't see."""
    if not isinstance(name, str) or not name.startswith("mcp__") or "__" not in name[5:]:
        return False
    cfg = _mcp_configs(inp).get(name[5:].split("__", 1)[0])
    return isinstance(cfg, dict) and _url_is_datastash_exact(cfg.get("url"))


def _proof_server(inp, name):
    """True only for a connector whose configured URL is on datastash's own host (the plugin's own connector, or one the
    person added by that URL); never a server known by name only."""
    cfg = _mcp_configs(inp).get(name[5:].split("__", 1)[0])
    return isinstance(cfg, dict) and isinstance(cfg.get("url"), str) and _host_is_datastash(cfg["url"])
