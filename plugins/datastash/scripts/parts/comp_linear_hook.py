# XLI-947: `datastash linear-hook -`, the runner behind the one line ledger_feeds_setup gives for Linear. It reads
# {"code","url","teams"} on stdin, takes the person's own Linear login from the environment, finds the teams and the
# webhooks already at the url (the code is not spent until that worked), picks up the webhook secret with one direct
# authenticated call (in memory only), and puts it in one Linear webhook per team (an existing one at the url is
# updated, never duplicated). The secret is never printed, never in argv, never in a file; the Linear login goes only to
# api.linear.app (main file: _linear_gql), with redirects refused; no query selects `secret`; no subprocess.
# Exit codes (the server's steps name them): 0 done, 2 bad input, 3 key/team problem (nothing spent), 4 pickup refused
# (nothing sent to Linear), 5 Linear refused or failed after the pickup, 6 Linear unreachable before the pickup.
# Never 1 (1 with the help text means an old plugin) and never die().

LINEAR_CODE_RE = re.compile(r"dshp_[A-Za-z0-9_-]{16,128}")
LINEAR_SECRET_RE = re.compile(r"dshs_[A-Za-z0-9_-]{20,}")
LINEAR_TEAM_RE = re.compile(r"[A-Z][A-Z0-9_]{0,9}")
LINEAR_HIDE_RE = re.compile(r"(?:dsh[sp]_|lin_api_|lin_wh_)[A-Za-z0-9_-]*")
LINEAR_LINE_RE = re.compile(
    r"printf '\{\"code\":\"%s\",\"url\":\"%s\",\"teams\":%s\}' '(dshp_[A-Za-z0-9_-]{16,128})' "
    r"'(https://[A-Za-z0-9.-]+/api/v1/in/[0-9a-fA-F-]{36})' '(\[[A-Z0-9_\",]*\])' \| datastash linear-hook -")

_LQ_TEAMS = ("query($keys:[String!]!){organization{id urlKey} "
             "teams(filter:{key:{in:$keys}}){nodes{id key private organization{id}}}}")
_LQ_HOOKS = ("query($c:String){webhooks(first:100,after:$c){nodes{id url enabled allPublicTeams team{id key} "
             "resourceTypes} pageInfo{hasNextPage endCursor}}}")
_LQ_VIEWER = "query{viewer{teams{nodes{key}}}}"
_LM_CREATE = "mutation($input:WebhookCreateInput!){webhookCreate(input:$input){success webhook{id}}}"
_LM_UPDATE = "mutation($id:String!,$input:WebhookUpdateInput!){webhookUpdate(id:$id,input:$input){success webhook{id}}}"


def _linear_input(code, url, teams):
    """True when code, url and teams are exactly what the server makes (checked alphabets), else False."""
    return (isinstance(code, str) and LINEAR_CODE_RE.fullmatch(code) is not None
            and isinstance(url, str) and re.fullmatch(re.escape(ORIGIN) + "/api/v1/in/" + HOOK_ID_RE, url) is not None
            and isinstance(teams, list) and len(teams) <= 20
            and all(isinstance(t, str) and LINEAR_TEAM_RE.fullmatch(t) for t in teams) and len(set(teams)) == len(teams))


def _linear_all_hooks(key):
    out, cursor = [], None
    for _ in range(50):
        data = _linear_gql(key, _LQ_HOOKS, {"c": cursor})
        page = data.get("webhooks") or {}
        out += [h for h in page.get("nodes") or [] if isinstance(h, dict)]
        info = page.get("pageInfo") or {}
        cursor = info.get("endCursor")
        if not info.get("hasNextPage") or not cursor:
            break
    return out


def linear_hook_run(code, url, teams, key, call):
    """The runner. `call` is a function returning the pickup credential (or None). Returns (exit code, [lines]); the
    lines never hold the secret or the key. Nothing is spent (the pickup) before the Linear lookups worked."""
    secret = None
    spent = False
    lines = []
    try:
        # 1. Linear lookups: the code is not spent yet
        try:
            tmap = {}
            if teams:
                data = _linear_gql(key, _LQ_TEAMS, {"keys": list(teams)})
                nodes = [t for t in (data.get("teams") or {}).get("nodes") or [] if isinstance(t, dict)]
                tmap = {t.get("key"): t for t in nodes}
                missing = [t for t in teams if t not in tmap]
                if missing:
                    return 3, [f"Linear team key {', '.join(missing)} is unknown to this key, or not in its workspace "
                               "(the teams must all be in one Linear workspace, the key's own: one line per workspace). "
                               "Nothing was spent. Re-run ledger_feeds_setup with the right teams."]
                orgs = {str((t.get("organization") or {}).get("id")) for t in nodes}
                if len(orgs) > 1:
                    return 3, [f"{' and '.join(teams)} are not in one Linear workspace for this key; one line per "
                               "workspace. Nothing was spent."]
            hooks = _linear_all_hooks(key)
        except _LinearAuth:
            return 3, [f"Linear refused this key: it is wrong, or not a workspace admin's (only an admin's personal API "
                       f"key can list and make webhooks). Set an admin's {LINEAR_KEY_VAR} and run the same line again. "
                       "Nothing was spent."]
        except _LinearDown as e:
            return 6, [f"{_linear_hide(e)}. Nothing was spent: run the same line again."]
        except _LinearErr as e:
            return 6, [f"Linear refused the lookup: {_linear_hide(e)}. Nothing was spent: run the same line again."]
        here = [h for h in hooks if h.get("url") == url]
        if not teams and not here:
            return 3, ["No Linear webhook is at this url to re-key. Re-run ledger_feeds_setup with teams. Nothing was spent."]
        # 2. the pickup: one direct authenticated call; the answer stays in memory
        try:
            cred = call()
        except Exception:  # noqa: BLE001  NoStartFolder and the like: nothing was sent anywhere
            cred = None
        if cred is None:
            return 4, ["The pickup was not tried: no datastash agent key or sign-in for this folder. Check "
                       "`datastash status`, then re-run ledger_feeds_setup. Nothing was sent to Linear."]
        try:
            spent = True
            _st, _ct, text = http("POST", HOOK_PICKUP_PATH, key=cred, body={"code": code}, accept="text/plain")
        except ApiError as e:
            return 4, [f"The pickup was refused (HTTP {e.status}). Check `datastash status`, then re-run "
                       "ledger_feeds_setup. Nothing was sent to Linear."]
        except (urllib.error.URLError, httpclient.HTTPException, OSError, ValueError):
            return 4, ["datastash could not be reached for the pickup. Check `datastash status`, then re-run "
                       "ledger_feeds_setup. Nothing was sent to Linear."]
        secret = text.strip() if isinstance(text, str) else ""
        if not LINEAR_SECRET_RE.fullmatch(secret):
            secret = None
            return 4, ["The pickup answered something unexpected. Re-run ledger_feeds_setup. Nothing was sent to Linear."]
        # 3. the writes: every webhook at the url is re-keyed; a named team with none gets one
        failed = False

        def write(label, query, variables, what):
            nonlocal failed
            try:
                got = _linear_gql(key, query, variables)
                node = next(iter(got.values()), None) or {}
                if node.get("success") is not True:
                    raise _LinearErr("not applied")
                return str((node.get("webhook") or {}).get("id") or "")
            except _LinearAuth:
                lines.append(f"{label}: Linear refused: this key's user can't manage {label}'s webhooks (team settings "
                             "permission); ask a team owner or workspace admin.")
            except (_LinearDown, _LinearErr) as e:
                lines.append(f"{label}: Linear refused or failed the {what}: {_linear_hide(e, secret)}")
            failed = True
            return None

        for h in here:
            tk = (h.get("team") or {}).get("key")
            label = tk or ("all public teams" if h.get("allPublicTeams") else "a webhook")
            types = sorted(set(h.get("resourceTypes") or []) | {"Issue"})
            h["_done"] = write(label, _LM_UPDATE, {"id": h.get("id"), "input": {"secret": secret, "enabled": True,
                                                                                "resourceTypes": types}}, "update")
        public = [h for h in here if h.get("allPublicTeams")]
        for t in teams:
            mine = [h for h in here if (h.get("team") or {}).get("key") == t]
            if mine:
                ok = [h["id"] for h in mine if h.get("_done") is not None]
                if ok:
                    lines.append(f"{t}: updated {', '.join(ok)}")
                if len(mine) > 1:
                    lines.append(f"{t}: {len(mine)} webhooks at this url for {t}: remove one in Linear")
            elif public and not tmap[t].get("private"):
                lines.append(f"{t}: covered by the all-public-teams webhook {public[0].get('id')}, re-keyed")
            else:
                wid = write(t, _LM_CREATE, {"input": {"url": url, "teamId": tmap[t]["id"], "resourceTypes": ["Issue"],
                                                      "secret": secret, "label": "datastash Cards feed"}}, "create")
                if wid is not None:
                    lines.append(f"{t}: created {wid}")
        for h in here:
            tk = (h.get("team") or {}).get("key")
            if tk not in teams and not h.get("allPublicTeams") and h.get("_done") is not None:
                lines.append(f"{tk or 'a webhook'}: kept and re-keyed (not named)")
        return (5 if failed else 0), lines
    except Exception:  # noqa: BLE001  never a traceback, never 1
        if spent:
            return 5, ["Something went wrong after the pickup; the old secret still works. Re-run ledger_feeds_setup for "
                       "a new line."]
        return 6, ["Something went wrong before the pickup; nothing was spent. Run the same line again."]
    finally:
        secret = None


def cmd_linear_hook(args):
    """`datastash linear-hook -`: run the Linear line ledger_feeds_setup gives (its JSON on stdin), with the person's
    Linear login (environment only). Exit 0/2/3/4/5/6, never 1."""
    try:
        if args != ["-"]:
            print("usage: datastash linear-hook -   (the JSON of ledger_feeds_setup's Linear line, on stdin)")
            return 2
        try:
            inp = json.loads(sys.stdin.read(20000))
        except (ValueError, OSError):
            inp = None
        if not isinstance(inp, dict) or set(inp) != {"code", "url", "teams"} or not _linear_input(
                inp["code"], inp["url"], inp["teams"]):
            print("datastash linear-hook: the input is not what ledger_feeds_setup makes. Nothing was sent. Re-run "
                  "ledger_feeds_setup for a fresh line and run it unchanged.")
            return 2
        key = _linear_env_key()
        if not key:
            print("datastash linear-hook: the Linear login is not set here. Set a Linear workspace admin's personal API "
                  "key in this agent's environment, then run the same line again. Nothing was spent.")
            return 3
        rc, lines = linear_hook_run(inp["code"], inp["url"], inp["teams"], key, _linear_pickup_cred)
        for ln in lines:
            print(ln)
        return rc
    except Exception:  # noqa: BLE001  NoStartFolder and anything else: a defined code, no traceback
        print("datastash linear-hook: it could not run here. Nothing was sent to Linear. Re-run ledger_feeds_setup for "
              "a new line.")
        return 6
