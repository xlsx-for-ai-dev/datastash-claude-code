# /datastash:uninstall first asks, verbatim, UNINSTALL_QUESTION (no list, no names). Only the person's own TYPED yes (the
# person gate and the checker, 1.0.75 rules; never a piped, echoed or model-made yes) deletes ALL of the account's datastash:
# every agent and its data and the account's workbooks, tabs and rows, on datastash (its account delete, which signs every
# computer out); then, on this computer, every listener stops, auto-update is put back, the local datastash files go and the
# plugin is uninstalled. The yes is signed by this computer's login itself (agent id = the login's grant id), so an agent
# keyed through the connector never blocks it. Any other answer changes nothing. `datastash remove NAME` (typed) takes one
# agent out, signed the same way.
# Logging as deep as install: one run (its id and a secret only this computer holds, for the server's record after the
# login is gone), each step's start, end and result in its log (beside the plugin's folder, so it outlives it; mode
# 600; no key, email or name) and on datastash's deletion record (counts and times, no content). A run cut short (a crash,
# a hang, a dropped connection, datastash down) is finished by typing /datastash:uninstall and yes again: the same run goes
# on, the delete on datastash is never started twice, and every local step runs again until it is done. doctor names the
# step a run stopped at.
UNINSTALL_QUESTION = ("Do you want to delete everything for all of your agents? If you just want to remove an agent, "
                      "type **dds remove [agent name]**")
UNINSTALL_ALL_PATH = "/api/v1/device/uninstall-all"
UNINSTALL_ALL_RESUME_PATH = "/api/v1/device/uninstall-all/resume"
UNINSTALL_ALL_STATUS_PATH = "/api/v1/device/uninstall-all/status"
UNINSTALL_ALL_STEP_PATH = "/api/v1/device/uninstall-all/step"
AGENT_REMOVE_PATH = "/api/v1/device/agent/remove"
UNINSTALL_ALL_ACTION = "uninstall_all"
AGENT_REMOVE_ACTION = "agent_remove"


def uninstall_log_path():
    """The uninstall's own log, beside the plugin's folder (~/.config/datastash-uninstall.json): it outlives that folder."""
    return CONF.rstrip(os.sep) + "-uninstall.json"


YES_RE = re.compile(r"\s*(yes|y)[.!]?\s*", re.I)  # the server takes exactly these words (x-live YES_FORMS)
NO_RE = re.compile(r"\s*(no|n|nope|cancel|stop|never ?mind|nevermind|don'?t|do not)[.!]?\s*", re.I)
REMOVE_PROMPT_RE = re.compile(r"\s*(?:datastash|dds)\s+remove(?:\s+(.*?))?\s*", re.I | re.S)
UNINSTALL_STEPS = ("server_delete", "stop_listeners", "autoupdate", "mausbot", "local_files", "plugin_remove", "done")
UNINSTALL_STEP_NAMES = {"server_delete": "deleting on datastash", "stop_listeners": "stopping the listeners",
                        "autoupdate": "putting auto-update back", "mausbot": "taking back the MausBot bot settings",
                        "local_files": "removing the local files",
                        "plugin_remove": "uninstalling the plugin", "done": "finishing"}
NOTHING_DELETED_LINE = "Nothing was deleted."
NOTHING_DELETED_AI = (f"{CMD_NOTE}: the person did not answer yes to the uninstall question, so the plugin deleted "
                      "nothing and closed the question; it showed them \"Nothing was deleted.\" Answer their message "
                      "as usual and say nothing more about the uninstall unless they ask.")
DELETING_LINE = "Deleting everything."
UNINSTALL_SIGN_IN_LINE = ("Not done: this computer is not signed in to datastash. Type **dds sync you@email.com**, "
                          "then **/datastash:uninstall** again. Nothing was deleted.")
UNINSTALL_FLEET_LINE = ("Not done: this machine joined with a fleet key, so it can't delete everything. Type "
                        "**/datastash:uninstall** on your own computer. Nothing was deleted.")
UNINSTALL_UNREACHABLE_LINE = ("Not finished: datastash could not be reached, so nothing was deleted yet. Type "
                              "**/datastash:uninstall** again in a minute.")
UNINSTALL_STOPPED_LINE = ("Not finished: the uninstall stopped while {step} ({why}). {done}Type **/datastash:uninstall** "
                          "and **yes** again to finish it.")
UNINSTALL_SERVER_DONE = "Everything on datastash is already deleted. "
UNINSTALL_ALL_DONE_LINE = ("Done. Everything in datastash is deleted: {agents}, {workbooks} and {rows}. This computer is "
                       "signed out and the datastash plugin is uninstalled.")
UNINSTALL_RESUME_LINE = "An uninstall stopped while {step}. "
# XLI-511 (1.0.81): a delete that began on datastash but did not finish in one call (not_finished) is never "Nothing
# changed": the person is told how far it got, and the run's own resume is called again, with a short wait before each
# try, until datastash says it is all deleted. Only if it still has not finished: one line to type the uninstall again.
UNINSTALL_FINISHING_LINE = "Not finished yet: {done}; finishing now…"
UNINSTALL_AGAIN_LINE = ("Not finished yet ({done}): datastash could not finish just now. Type **/datastash:uninstall** "
                        "again in a minute to finish it.")
UNINSTALL_NOT_BEGUN_LINE = ("Not finished: datastash could not start deleting just now, so nothing was deleted yet. Type "
                            "**/datastash:uninstall** again in a minute.")
UNINSTALL_RESUME_WAITS = (2, 5, 10, 20)  # seconds before each automatic resume (about 40 s in all)
_un_sleep = time.sleep  # TEST SEAM
REMOVE_USAGE_LINE = "Not done. Type **dds remove NAME** with the agent's name, like **dds remove builder**."
REMOVE_FAILED_LINE = "Not done: datastash could not be reached. Try again in a minute."
REMOVE_SIGN_IN_LINE = ("Not done: this computer is not signed in to datastash. Type **dds sync you@email.com** "
                       "first. Nothing was removed.")
REMOVE_DONE_LINE = "**{name}** is removed from datastash."
UNINSTALL_STEP_KINDS = ("uninstall_all", "agent_remove")

# XLI-987: `dds delete my account EMAIL` deletes the person's datastash account on their own typed proof only. Rule A, the
# same on x-live: ASCII only, whitespace collapsed, A-Z lower-cased (never str.lower or casefold), a strict email.
ACCOUNT_DELETE_PATH = "/api/v1/device/account/delete"
ACCOUNT_DELETE_ACTION = "account_delete"
ACCOUNT_DELETE_PREFIX_RE = re.compile(r"\s*(?:datastash|dds)\s+delete\s+my\s+account(?:\s|$)", re.I | re.A)
ACCOUNT_DELETE_EMAIL_RE = re.compile(r"[a-z0-9._%+-]{1,64}@(?:[a-z0-9-]{1,63}\.)+[a-z]{2,24}")
_ASCII_LOWER = {c: c + 32 for c in range(65, 91)}
# The owner's words (approved 12-13, verbatim): {email} is the person's typed, cleaned email (the example address when
# they typed none that is good); {workbooks} is their count ("12 workbooks", "1 workbook")
ACCOUNT_DELETE_EXAMPLE = "you@email.com"
ACCOUNT_DELETE_W1 = "Permanently deleting {email} and its {workbooks}."
ACCOUNT_DELETE_W2 = "Not deleted. Type **dds delete my account {email}** on your own computer."
ACCOUNT_DELETE_W3 = "Deleted {email}. Every computer is signed out."
ACCOUNT_DELETE_W4 = "Not deleted. Type **dds delete my account {email}**, using the email you sign in with."
ACCOUNT_DELETE_W5 = "Not deleted. Email hello@xlsx-for-ai.dev from your account's email."
ACCOUNT_DELETE_W6 = "Not deleted. Type the email in plain letters."
ACCOUNT_DELETE_W7 = "Couldn't reach datastash. Try again in a minute."
# for the owner (a draft, not in the approved list): the check could not start
ACCOUNT_DELETE_NOT_STARTED_LINE = ("Nothing was deleted, because datastash could not start the delete, so type dds delete my "
                                   "account {email} again in a minute.")
# the server's refusal codes that have an approved line of their own (it sends the example address, never the email)
ACCOUNT_DELETE_CODE_LINES = {"fleet_login": ACCOUNT_DELETE_W2, "bad_email": ACCOUNT_DELETE_W4,
                             "not_this_account": ACCOUNT_DELETE_W4, "needs_sign_in": ACCOUNT_DELETE_W5,
                             "not_finished": ACCOUNT_DELETE_W7}


def account_delete_line(line, email=None, workbooks=None):
    """An approved line with the person's typed email filled in (the example address when there is no good one)."""
    good = isinstance(email, str) and len(email) <= 254 and ACCOUNT_DELETE_EMAIL_RE.fullmatch(email)
    return line.format(email=email if good else ACCOUNT_DELETE_EXAMPLE, workbooks=workbooks)


def account_delete_parse(text):
    """The person's whole prompt `dds|datastash delete my account EMAIL` (rule A): None when it is not that phrase, else
    (why, cleaned line, email): why is "ok", "ascii" (a letter that is not plain ASCII) or "email" (none, or a bad one)."""
    if not isinstance(text, str) or len(text) > 600 or not ACCOUNT_DELETE_PREFIX_RE.match(text):
        return None
    if not text.isascii():
        return "ascii", None, None
    clean = re.sub(r"[ \t\n\r\f\v]+", " ", text.strip(" \t\n\r\f\v")).translate(_ASCII_LOWER)
    words = clean.split(" ")
    if len(words) == 5 and len(words[4]) <= 254 and ACCOUNT_DELETE_EMAIL_RE.fullmatch(words[4]):
        return "ok", clean, words[4]
    return "email", None, None


def account_delete_refusal(e, email):
    """The line for a refusal datastash answered to the account delete: the approved line for a code that has one (with
    the typed email filled in; a running job, not_finished, is W7), else its own words when it gave them, else its code."""
    body = e.body if isinstance(e.body, dict) else {}
    parts = refusal_parts(body)
    if e.status >= 500 or parts is None:
        return ACCOUNT_DELETE_W7
    code, msg = parts
    if code in ACCOUNT_DELETE_CODE_LINES:
        return account_delete_line(ACCOUNT_DELETE_CODE_LINES[code], email)
    if msg and e.status in (400, 403, 404, 409):
        return _plain_line(body["message"])  # the server's own words, whole
    return server_refused(body, ACCOUNT_DELETE_W7)


def yes_answer(text):
    return isinstance(text, str) and len(text) <= 20 and YES_RE.fullmatch(text) is not None


def remove_name_of(text):
    """The agent name in the person's whole prompt `datastash remove NAME` (brackets or quotes around it dropped), "usage"
    for one with no usable name, else None."""
    m = REMOVE_PROMPT_RE.fullmatch(text) if isinstance(text, str) and len(text) <= 200 else None
    if not m:
        return None
    name = (m.group(1) or "").strip()
    while len(name) >= 2 and name[0] + name[-1] in ('[]', '""', "''", "<>", "“”", "``"):
        name = name[1:-1].strip()
    if not name or len(name) > 64 or "\n" in name or any(unicodedata.category(ch)[0] == "C" for ch in name) \
            or name.lower() in ("agent name", "name", "agent"):
        return "usage"
    return name


def uninstall_log():
    """The last uninstall run on this computer ({run_id, secret, state, steps, ...}), or None. Never printed whole."""
    rec = read_json(uninstall_log_path(), None)
    if not isinstance(rec, dict) or not isinstance(rec.get("run_id"), str) \
            or not re.fullmatch(GRANT_ID_RE, rec["run_id"]) or not isinstance(rec.get("steps"), list):
        return None
    return rec


def unfinished_uninstall():
    """The run a crash, hang or refusal stopped (the person finishes it by answering yes again), or None."""
    rec = uninstall_log()
    return rec if rec is not None and rec.get("state") != "done" else None


def _un_save(run):
    run["updated"] = int(time.time())
    try:
        write_private(uninstall_log_path(), json.dumps(run))
    except OSError as e:
        log("uninstall", f"run {run.get('run_id')}: log not written ({type(e).__name__})")


def _un_report(run, step, event, result=None):
    """The step on datastash's record of this run, once datastash has one (best effort: a failure is logged here only)."""
    if not run.get("server"):
        return
    body = {"run_id": run["run_id"], "secret": run["secret"], "step": step, "event": event}
    if result is not None:
        body["result"] = result
    try:
        api_json("POST", UNINSTALL_ALL_STEP_PATH, None, body=body, timeout=10)
    except (ApiError, ValueError, urllib.error.URLError, httpclient.HTTPException, OSError) as e:
        log("uninstall", f"run {run['run_id']}: {step} {event} not on datastash's record ({type(e).__name__})")


def _un_step(run, step, fn):
    """One logged step: its start, end and result here (and on datastash's record), then the result code."""
    row = {"step": step, "start": int(time.time())}
    run["steps"].append(row)
    run["at_step"] = step
    _un_save(run)
    log("uninstall", f"run {run['run_id']}: {step} start")
    _un_report(run, step, "start")
    try:
        result = fn()
    except Exception as e:  # noqa: BLE001  a step that broke is a stopped run, never a traceback
        result = "error_" + re.sub(r"[^a-z0-9_]", "", type(e).__name__.lower())[:30]
    row["end"], row["result"] = int(time.time()), result
    _un_save(run)
    log("uninstall", f"run {run['run_id']}: {step} end {result}")
    _un_report(run, step, "end", result if re.fullmatch(r"[a-z0-9_]{1,48}", result) else "failed")
    return result


def _un_counts(run, body):
    c = body.get("counts") if isinstance(body, dict) else None
    if isinstance(c, dict):
        run["counts"] = {k: int(v) for k, v in c.items() if k in ("agents", "workbooks", "tabs", "rows", "computers",
                                                                     "skills") and isinstance(v, int)}


def _un_so_far(body, before=None):
    """How much of the delete datastash says is done ("2 workbooks deleted so far"), from its not_finished answer; else
    what an earlier answer said; else "still deleting"."""
    msg = body.get("message") if isinstance(body, dict) and isinstance(body.get("message"), str) else ""
    m = re.search(r"\b(\d{1,9}) workbooks? (?:was|were) deleted so far", msg)
    if m:
        n = int(m.group(1))
        return f"{n} workbook{'' if n == 1 else 's'} deleted so far"
    return before or "still deleting"


def _un_finish(run, body):
    """XLI-511 (1.0.81): datastash began the delete (the account is closing) but answered not_finished: the run's own
    resume (its secret, no login: the closing account's login no longer works) is called again after a short wait, a few
    times, until datastash says everything is deleted. "ok", or a code with run["why"] set."""
    run["finishing"] = _un_so_far(body)
    _un_save(run)
    for wait in UNINSTALL_RESUME_WAITS:
        _un_sleep(wait)
        log("uninstall", f"run {run['run_id']}: resume after {wait}s")
        try:
            got = api_json("POST", UNINSTALL_ALL_RESUME_PATH, None,
                           body={"run_id": run["run_id"], "secret": run["secret"]}, timeout=120)
        except ApiError as e:
            b = e.body if isinstance(e.body, dict) else {}
            code = b.get("code") or b.get("error")
            if code == "not_finished" or e.status >= 500 or e.status == 429:
                run["finishing"] = _un_so_far(b, run["finishing"])
                continue
            if code == "not_resumable":  # datastash never began this delete (nothing was deleted): no "finishing" line
                run.pop("finishing", None)
                run["why"] = UNINSTALL_NOT_BEGUN_LINE
                return code
            run["why"] = server_refused(b, UNINSTALL_UNREACHABLE_LINE)  # called off on datastash (a payment arrived)
            return code if isinstance(code, str) and re.fullmatch(r"[a-z0-9_]{1,48}", code) else "refused"
        except (ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
            continue
        if isinstance(got, dict) and got.get("deleted") is True:
            run["server"] = "deleted"
            _un_counts(run, got)
            return "ok"
    run["why"] = UNINSTALL_AGAIN_LINE.format(done=run["finishing"])
    return "not_finished"
