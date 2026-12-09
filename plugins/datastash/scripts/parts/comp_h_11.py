# Owner 11-24: "we need this to be seamless. if the server goes down or can't be reached stuff needs to get kept at the
# plugin side and sent once its up." While datastash can't be reached (no connection, a timeout, a name that does not
# resolve, or a 5xx answer), every agent write through `datastash api POST` and every message the person sends with
# `datastash send` or `reply` is kept on this computer, in order, in the plugin's own folder (state/outbox-<slug>/, which
# the key-folder guard keeps from every tool call), and the caller is told "saved, will send when the server is back".
# The outbox sends itself once datastash answers again: at the next call, at session start, and from the listener in
# the background. It sends in order, one sender at a time (a lock; a second session finds it held and leaves the work to
# it), and each kept write carries one idempotency_key (or handoff_id) from the moment it was first tried, so a resend
# after a crash mid-send, or after an answer that never arrived, makes no second copy (datastash answers the first,
# replayed: true). Reads are never kept: they say datastash can't be reached and to try again shortly. No caps: the
# outbox keeps every write, however many.
OUTBOX_EVERY = float(os.environ.get("DATASTASH_OUTBOX_SECONDS", "20"))  # the listener's background send: how often
OUTBOX_SAVED = "saved, will send when the server is back"
READ_UNREACHABLE = "datastash can't be reached right now ({why}), so nothing was read. Try again shortly."
API_READ_HINT = ("Reads: GET /api/v1/agent/rows?workbook_id=ID&tab=NAME (a tab's rows, shared tabs too); "
                 "GET /api/v1/agent/tabs?workbook_id=ID (the tabs this agent reaches).")  # XLI-687: after a GET 404
UNREACHABLE_STATUSES = range(500, 600)
# Paths whose POST is a sign-in step, a claim on live work or a beat: kept writes would be stale or unsafe when sent later.
# They fail as before (plainly), never kept. result/check is a read sent as a POST.
OUTBOX_NEVER = re.compile(r"^/api/v1/agent/(pickup|collect|key|register|hello|wake|uninstall(/.*)?|join/.*|job(/.*)?"
                          r"|heartbeat|rows/touch|result/check|handoff/pickup|hooks/pickup)$")
