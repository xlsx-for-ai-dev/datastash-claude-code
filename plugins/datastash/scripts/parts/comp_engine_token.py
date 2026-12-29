# XLI-1455: `dds engine-token` / `datastash engine-token`, the folder agent's 5-minute engine identity token from the
# XLI-1448 route (POST /api/v1/agent/engine-token) on the computer's sign-in, as `dds kit` calls its route. The token goes
# to stdout alone and nowhere else (no log, file or stderr); a refusal is one fixed line on stderr and exit 1.
ENGINE_TOKEN_PATH = "/api/v1/agent/engine-token"
ENGINE_TOKEN_JWT = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
ENGINE_TOKEN_WHY = {401: "not signed in to datastash (type dds sync, then try again)",
                    409: "no_email: sign in to datastash with your email first (dds sync), then try again",
                    503: "engine_token_off: engine tokens are not available on datastash right now"}


def _engine_token_no(why):
    sys.stderr.write(f"datastash engine-token: {why}\n")
    return 1


def cmd_engine_token(args):
    """`dds engine-token`: print the folder agent's engine identity token on stdout, nothing else."""
    if args:
        sys.stderr.write("Usage: dds engine-token  (no arguments; capture it: T=$(dds engine-token))\n")
        return 2
    try:
        call = ComputerCall(session_here(), this_session()["sid"])
        r = api_json("POST", ENGINE_TOKEN_PATH, call, body={}, timeout=30)
    except NoStartFolder:
        raise  # run_refusing prints its fixed line
    except ApiError as e:
        err = e.body.get("error") if isinstance(e.body, dict) else None
        return _engine_token_no(ENGINE_TOKEN_WHY.get(e.status) or f"HTTP {e.status} {err or 'no detail'}")
    except (OSError, ValueError):
        return _engine_token_no("no answer from datastash; try again shortly")
    tok = r.get("token") if isinstance(r, dict) else None
    if not isinstance(tok, str) or not ENGINE_TOKEN_JWT.fullmatch(tok):
        return _engine_token_no("datastash sent no token")
    sys.stdout.write(tok + "\n")
    return 0
