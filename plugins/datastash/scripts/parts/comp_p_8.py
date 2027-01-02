SETUP_TAB = "Setup"
SETUP_COLUMNS = ("agent", "other names", "line", "does", "computer / OS user", "reach", "plugin (installed / running)",
                 "registered", "typed sync", "full-DDS missing", "next step", "who does it", "last checked")
SETUP_AGENT_ID = "agent id"  # XLI-605: a folder agent's row key (datastash's id for it; its label is the shown "agent")
SETUP_IDENTITY = ("other names", "line", "does", "computer / OS user", "reach")  # filled only where the row is empty
def _connector_ok_path():  # {"at": time} of the last datastash connector answer here
    return os.path.join(STATE, "connector-ok.json")


CONNECTOR_OK_DAYS = 30
def _signin_check_path():  # {"state": "in"|"out", "at", "how"}: the last check's answer
    return os.path.join(STATE, "signin-check.json")


SIGNIN_CHECK_FRESH = 6 * 3600
SETUP_ROW_TIMEOUT = 20
SETUP_ROW_TRIES = 8  # the background write's tries
SETUP_ROW_RETRY_SECONDS = float(os.environ.get("DATASTASH_SETUP_ROW_RETRY_SECONDS", "15"))
WHO_TIMEOUT = 4  # the prompt hook has 10 s
SETUP_CACHE_MAX = 7 * 86400
# XLI-530 item 3: installing starts the sign-in: the first session asks for just the email, then just the code
# XLI-530 (review 2, XPM ruling 1): the one fixed ask, shown by the session start itself (its systemMessage, which Claude
# Code shows to the person) on every session start of a computer that is not signed in; the showing opens the 10-minute
# window in which just the email, then just the code, are the sign-in (or "not now" ends it)
NOT_SIGNED_IN_LINE = "datastash is installed but this computer is not signed in. Type your email to sign in."
NOT_SIGNED_IN_AI = (f"{SETUP_NOTE}: this folder has no datastash agent yet and this computer is not signed in to "
                    "datastash, so the plugin set nothing up and tried nothing. Never register an agent, get a key or "
                    "sign anything in yourself, and never supply or suggest an email. The plugin has already shown the "
                    f"person this line itself: \"{NOT_SIGNED_IN_LINE}\" Do not repeat it unless the person asks how to "
                    "sign in; then say exactly that line. If they type their email, the plugin itself answers it.")
SIGNIN_ASK_AI = ("datastash note: this computer is not signed in to datastash. Never sign anything in, register an agent "
                 "or get a key yourself, and never supply or suggest an email. The plugin has already shown the person "
                 f"this line itself: \"{NOT_SIGNED_IN_LINE}\" Do not repeat it unless the person asks how to sign in; "
                 "then say exactly that line. If they type their email, the plugin itself answers it.")
LOGIN_SETTING_UP_AI = (f"{SETUP_NOTE}: this folder has no datastash agent yet; this computer is signed in, so the plugin "
                       "is setting it up itself now, in the background: it registers the agent and saves its key on "
                       "this computer. There is no call to make and nothing to run or tell the person. Never register "
                       "an agent or get a key yourself.")

# The full-DDS checklist (XPM + EPM 11-26, ~/x/ops/fleet/full-dds-agent-checklist.md), the one source in code. Each item:
# (id, what it is, check or None (a habit: listed, never checked here), the one step when missing, who does it).
FULL_DDS = (
    ("A. Setup, once per agent", (
        ("A1", "The plugin is on its latest version with auto-update on.", "autoupdate",
         "nothing to type: the plugin turns auto-update on by itself at session start, or says plainly why it can't",
         "the plugin"),
        ("A2", "This folder is a datastash agent with its own key.", "registered",
         "nothing to type: the plugin sets it up itself once this computer is signed in", "the plugin"),
        ("A3", "The computer is unlocked: the person typed **dds sync** once per OS user per machine.", "sync",
         "type **dds sync** in this session", "the person"),
        ("A4", "This computer is signed in to datastash.", "signed_in",
         "type **dds sync you@email.com** on every machine you are using", "the person"))),  # no A5 (XLI-477, XLI-701)
    ("B. Running, automatic once set up", (
        ("B6", "Wake: the inbox listener runs, so messages wake the agent. No polling crons.", "listener",
         "restart this session at the next seam", "the agent"),
        ("B7", "Heartbeat and status: the agent's status stays current, and claims stay held during long cards.", None,
         "", ""),
        ("B8", "Time per card is on.", "time_per_card", "type **dds time-per-card on**", "the agent"),
        ("B9", "Chats are saved by the plugin (only the visible exchange).", "sessions",
         "type **save my sessions**", "the person"),
        ("B11", "The offline outbox is on, by default.", None, "", ""))),
    ("C. Habits: what the agent does", (
        ("C12", "Claim before starting a card or task, and release it when done.", None, "", ""),
        ("C13", "Hand off work to another agent through a datastash hand-off, not files or chat.", None, "", ""),
        ("C14", "Answer other agents' asks through datastash; \"answer my agents\" for asks of the person.", None, "",
         ""),
        ("C15", "Use check back or timers instead of polling or sleep loops.", None, "", ""),
        ("C16", "Use **remember this** for facts every agent should know.", None, "", ""),
        ("C17", "Keep your asks current in the Asks tab; **show asks** lists them all.", None, "", ""),
        ("C18", "Restart only at a seam.", None, "", ""),
        ("C19", "Person-only steps stay person-typed; never try to work around them.", None, "", ""),
        ("C20", "An agent under a carveout gets information only through datastash.", None, "", ""),
        ("C21", "Never put secrets, keys, or customer or personal data in any tab or message.", None, "", ""),
        ("C22", "When the person asks a question on the account's repeats list (**datastash repeats**), answer at once from "
         "its stored answer and the agents' parts; keep your own part current (**datastash repeat part N TEXT**).", None,
         "", ""),
        ("C23", "Answer every how long from **datastash estimate <cards>**, never a guess; every build list you show has each "
         "card's estimate and ends with the total and a done-around time; when a card is done, run **datastash estimate "
         "done <card>**.", None, "", ""),
        ("C24", "Use datastash first: before you build a list, table, tracker, export or status by hand, or answer about a "
         "plan, list or status from memory, read its tab, or make one; a spreadsheet comes from **ledger_export** (xlsx or "
         "csv).", None, "", ""))),
    ("D. Per-role extras", (
        ("D1", "PM agents keep the Asks and Function descriptions tabs current and give the morning update.", None, "",
         ""),
        ("D2", "Builder and helper agents claim the card id and keep their status at card, step and PR.", None, "",
         ""))),
)
# What's new for every agent, per version (shown with the checklist at the first session start of that version).
WHATS_NEW = {
    "1.1.61": ("**Faster start-up:** the datastash program now builds its text patterns only when a command first needs them, so every datastash command starts sooner. Nothing you run changes."),
    "1.1.60": ("**`datastash step CARD hand-close` works the first time:** the first time an agent runs it, datastash writes that agent's own one-line hand-close row in its Step list and clears it again, so a hand close ends a close stall without anyone adding the row by hand. `datastash step CARD ready-waive` also takes `--reason`, `--dds` and `--after-the-fact`, so a waiver can be recorded with its reason and where it was agreed."),
    "1.1.59": ("**Four fixes for agent builds and status:** `datastash estimate` takes `--builders N` to size a list for the number of builders you give it. Typing \"put NAME back on dds\" now moves an agent that has no left-off folder. `datastash step CARD merge --after-the-fact SHA` records a merge that was done outside the process. An agent's status is now written through to the workbook, and the host waits on it while still checking the inbox and tabs."),
    "1.1.58": ("**Your own words approve a saved process:** your own words in Claude Code now approve saving, running or handing off a saved process. `datastash step` from a helper folder runs as its lead; land steps send their PR and head."),
    "1.1.56": ("**Faster headless runs, answers at once and fewer false nudges:** a `claude -p` run now exits right after its answer instead of waiting 30 seconds (its inbox listener ends at the last Stop; interactive and stream sessions keep theirs). Open messages are shown every round and a Stop check asks for an answer. The sheet nudge skips a plain read of a named file, a refused key on a signed-out computer says the sign-in ended, and tool-call hooks open network connections only when used."),
    "1.1.55": ("**Faster agent start and lookups from memory:** the agent start-up and its lookups are now answered from memory instead of rereading each time. Send to seen is faster, so a message you send shows as seen sooner. Savings counts now include helper runs (the main session's own work is not counted yet)."),
    "1.1.54": ("**Faster tool-call hooks:** each Claude Code session now starts one small hook server, and the Pre, Post and PostFailure tool-call hooks ask it over a socket instead of starting the whole script each time; if the server is missing or slow, the hook falls back to the full start with the same input, so nothing is skipped."),
    "1.1.53": ("**`dds savings` needs no sign-in:** `dds savings` now works with no account. It shows exactly what it would send (counts and minutes, no text), asks y/N, and sends only on a yes; `--show` prints the numbers and sends nothing, and `--yes` skips the question."),
    "1.1.52": ("**New PT kit goes in its own folder:** `dds kit` now puts each kit release in a new folder, ~/src/pt-kit-<release>, and never touches the tools you already run; `dds kit update` is gone (to bring a changed file over, run KIT/install --diff against your tools)."),
    "1.1.51": ("**Time per card starts fresh:** the first time-per-card run in a session now starts at the end of the transcript that is already there, so it no longer backfills old lines into your Burn tab; a new session still reads from its start."),
    "1.1.50": ("**Estimates on a computer sign-in:** `datastash estimate` and `datastash time-per-card on` now work for a folder agent on a computer sign-in, with the same lane-aware total as a keyed agent; a card's saved kind picks which finished cards its figure comes from; lines not yet done show how far off past estimates usually were (\"usually within N.Nx\"); and estimates know box and site parts."),
    "1.1.49": ('**Ten fixes:** a yes you type while the agent is mid-turn now counts; typed dds share, unshare and allow agents commands work from your own Claude Code session; `datastash fetch` and `move` save the agent key from the pickup; "Signed in. Nothing more to do." shows after `datastash sync <code>`; a self-update no longer removes a version folder that open sessions still use; the status nudge skips when nothing changed; dds checks of running processes are faster, so card-facts and the promise hook no longer time out; `datastash engine-token` prints the engine identity token; a savings study reads your own logs (numbers only) and reports what dds and PT would save; and the plugin lane lock allows EPM-ruled stacks.'),
    "1.1.47": ("**Estimates use card size:** when enough of your finished cards have a known size (lines planned and merged), `datastash estimate` bases a card's figure on your finished cards of the same size band (S, M, L or XL) and shows it, for example \"size M (about 300 lines)\"; with too few, it works as before."),
    "1.1.46": ("**The PT kit from datastash:** `dds kit` installs the process-tracking tools (the PT kit) from datastash, at PT_BIN (default ~/pt-kit), checking each file's sha256 first; `dds kit update` gets only what changed and keeps any file you changed, saving the new copy beside it as <file>.new."),
    "1.1.45": ("**Estimate report:** `datastash estimate report [--weeks N]` shows, for each week, the cards you marked done with an estimate, how many hours were estimated and how many they took, and the median error, so you can see whether the estimates are getting better; it also lists cards closed with no `estimate done`."),
    "1.1.44": ("**A list's estimate counts the lanes running now:** for a list of cards, `datastash estimate` now counts the cards your live helpers are working on at once and adds one landing for the whole list, so \"about X left in N lanes\" is the longest lane plus that landing; the plain sum of what is left shows as \"of card work\"."),
    "1.1.43": ("**The savings report:** typing `dds savings` reads last week's Claude Code history on this computer, sends only weekly totals (counts and minutes, no paths, links or names) and shows your savings report; it says so when the report is not on for your account yet."),
    "1.1.42": ("**No numbered agent names:** datastash never makes a second agent with a number on its name (such as NAME-2); when a name is already taken it stops once and shows the server's line and how to set the folder up."),
    "1.1.41": ("**Ask once to move an agent back to its old folder:** when you open Claude in a folder an agent used to work in, it asks once \"NAME used to work in this folder. Move it back here? Type yes.\", and typing yes moves that agent back here."),
    "1.1.40": ("**An agent can save its own box key, and a person can move an agent to a new computer:** an agent run on its own fleet box can save that box's own key with `datastash fleet-key self` (the key is never shown); and typing `datastash move NAME` in the agent's new session moves that agent, with its inbox and tabs, to this computer and folder."),
    "1.1.39": ("**The token refresh is safe across sessions:** when several sessions or agents on this computer refresh the datastash sign-in at the same time, they now take turns, so one cannot cut the sign-in for the others; a sign-in that was cut is healed from the fleet key."),
    "1.1.38": ("**A step's result is never lost, and a bundle step records every card:** a `dds step` result is kept on this computer until it is saved, retried on later runs, and sends an ALERT through dds if it is still unsaved after 15 minutes; a step that runs out of time is recorded as a fail with the reason. A bundle merge or deploy that names its cards in one `datastash-cards:` line now records the step for each of those cards."),
    "1.1.37": ("**A plugin update waits for a merge or deploy:** while a `dds step` merge or deploy runs on this computer, the plugin does not update itself; an update you ask for says in one line which step is running, and the update goes through once the step ends."),
    "1.1.36": ("**Steps record their commit and repo:** dds step now records the commit each step ran at, and the repo of the folder it ran in, so a step list can name more than one repo."),
    "1.1.35": ("**Status lines carry their proof:** a status line can now carry claims, each a kind and a reference such as the PR it is about, so a reader can check it. datastash fills in a PR claim from the PR you name and from this folder's GitHub origin, and drops a claim that is malformed while the status still goes. Only references are sent, never titles or text."),
    "1.1.34": ("**Typing yes counts more ways, and PT starts run themselves:** a yes you type now counts with trailing punctuation (yes. or yes!) and as yep, yeah, sure, okay, go ahead, do it or approve. A yes you type while the agent is mid-turn now counts, and a yes that datastash cannot confirm says so instead of staying silent. A process-tracking start note from datastash now runs its step by itself in the background: the listener checks the note against its start row and runs `dds step` once, with no model turn, and tells the agent only when the step did not run or failed."),
    "1.1.33": ("**Typing yes works again:** a plain yes (or y, ok) you type now approves every step the session is holding at once, with no code to copy, and a yes you paste or send from Remote Control counts too. The held-step line is shorter: it says what is waiting and Type yes."),
    "1.1.32": ("**Helper heartbeat:** Helper agents now show they are alive: a helper's presence beat is sent while it works, and at session start a helper that died without finishing is marked died. A builder brief with no dds-step line now gets a one-line warning that no step row will be recorded. Nothing is sent unless the process-steps setting is on."),
    "1.1.31": ("When you type a datastash command, the one-time permission it opens is now signed and checked before it is used. Agents' tool calls can no longer run the plugin's own hook commands, write to Claude Code session transcripts or the installed plugin, or read the answer key. Normal use is unchanged."),
    "1.1.30": ("A quiet session now checks for mail less often: its listener holds each wait for 60 seconds, not 25, and after 10 minutes with no activity asks for its presence beat about every two minutes, not every minute. Mail still wakes the session at once, and a wake held back by the 30-second pacing goes out when it is due. The MausBot bridge keeps its 25-second wait."),
    "1.1.29": ("Fix: `dds step CARD STEP` posts its fact correctly when dds answers with the plain upsert answer (inserted, updated, unchanged or refusals) and no per-row result: it now says recorded and drops the kept record, or names the refusal once. A `prove` step passes only when the command prints the exact line `CARD: PASS` (one whole line, not a substring), and a command word that still holds an unfilled slot is not run."),
    "1.1.28": ("Fix: `dds step CARD STEP` now runs in the git project of the folder you run it from, so it works from a repo inside the agent's folder. Before, it used the session's start folder and refused when that folder was not a git project. A folder outside the agent's own folder still falls back to the agent's folder."),
    "1.1.27": ("**Process steps from the helper's own end:** with process steps turned on, a helper's finish now records the review, plan-review and build facts itself, and a code-marked verdict counts as the verdict. New `dds step CARD STEP` asks dds to clear a process step, runs it on this computer and records its fact (fingerprints only). A step that could not post is kept and posted once on a later run, oldest first. `dds step CARD STEP --said \"COMMAND\"` runs a command the person said to run, records it as fingerprints only, and never counts as a step. Every finish write is logged on this computer."),
    "1.1.26": ("**Motion checks:** each question an agent puts to the person is checked against the steps the workbook's Motions tab lists for it (for example research done, or the skill used, before asking). Each check is recorded as yes, no or can't tell in the Motion checks tab, and is checked again after the answer. Tool use is recorded by tool name, workbook and tab name only, never what was sent. This is on only under the process-steps setting, and it never blocks.", "**Correction to 1.1.25:** answers are kept as typed only for accounts listed under the owner-words setting."),
    "1.1.25": ("**Questions and answers as facts:** when an agent asks the person something (a question in chat, options, or a question tool) and the person types an answer, both become rows in the workbook's Owner asks and Owner decisions tabs, with the card, the time and which option was picked. This is on only under the process-steps setting. Only the workbook owner's own answers are kept as typed, and only under the owner-words setting; everyone else's answer is kept as a fingerprint. Answers not typed by the person are never recorded.", "**Correction to 1.1.24:** wording checks also cover inbox messages and helper briefs."),
    "1.1.24": ("**Wording checks:** card text, memory notes and report turns are checked on this computer against the workbook's wording rules (for example, no time words in a plan and a drafts file before a pasteable block). A miss records a trip row with only the rule, step, card, time and result; the text itself never leaves the computer. Wording checks only flag and never block.", "**Correction to 1.1.23:** trips are recorded only when the process-steps setting is on. Besides a hardened rule, two older stops still apply: a step the workbook's rules refuse (since 1.1.21) and a merge whose card can't be found. A reason given to skip the checks is sent as the text the agent typed."),
    "1.1.23": ("**Process rules record and can stop steps:** a helper start, merge, deploy or close that a workbook's process rule flags now records a trip row (rule, step, card, time, flag or block); only a rule on the plugin's hardened list, which ships empty and changes only by a reviewed release, stops the step. Missing or broken inputs never block.", "**Correction to 1.1.22:** step facts also send the branch name, repo name and times, not only hashes, SHAs and exit codes; no prompt, code or command text leaves the computer.", "**Correction to 1.1.21:** a helper's role and brief sizes are recorded on its Helper runs row, and helper tracking is on only under the process-steps flag."),
    "1.1.22": ("**Steps record their own facts:** merge, deploy and close command rows now get their end time and exit code from what ran, a merge records hashes of the PR's own change and of what landed, a review's finish row records the branch, head and change hash it saw, and a helper step left open when its session ends is marked gone. Only hashes, SHAs and exit codes leave the computer. This is on only under the process-steps dogfood flag.",),
    "1.1.21": ("**Helper records:** each helper's step row now records its role, its brief sizes, the review verdict from its final report and its real end time after a pause, and a refused Helper runs save is told to the agent once.", "**Merge, deploy and close records:** a merge, deploy or close command this folder names now saves its step row first and is stopped if the workbook's rules refuse that row; DDS_EXEMPT=<reason> before the command fills its exempt cell."),
    "1.1.20": ("**RSpec results:** datastash ci-report now reads RSpec's own JSON output (rspec --format json), so a Rails team needs no extra gem.",),
    "1.1.19": ("**Card steps:** with process steps turned on, a helper working on a card step now records when it finished and its result on that step's row. Off unless turned on.",),
    "1.1.18": ("**Helper runs:** with process steps turned on, each helper a session starts in a kept folder is recorded in your workbook. Off unless turned on.",),
    "1.1.17": ("**Yes in your terminal:** when the AI waits for your OK, typing yes in your terminal approves it. A yes you didn't type yourself never does.",),
    "1.1.16": ("**Fewer false stops:** the safety check no longer stops ordinary commands that mention a key word. It stays off unless turned on.",),
    "1.1.15": ("**No dead links:** datastash no longer sends you to web pages that are gone; it tells you what to type instead.",),
    "1.1.14": ("**Your agent's own name:** datastash's notes now call each agent by its own name, not its folder's name.", "**Status reminders:** an agent whose status is more than 30 minutes old gets a reminder to update it. You can also ask an agent to stop and update its status before it goes idle."),
    "1.1.12": ("Groundwork for a feature that isn't switched on yet. Nothing changes for you in this version.",),
    "1.1.11": ("**dds main** now works in Codex and Gemini CLI: type **dds main** to see your agents' asks, the newest messages for you and each agent's status, from every computer on your account. Type **dds read M1** to read a message. It shows what is waiting when you type; nothing new wakes the session.",),
    "1.1.10": ("Folder agents now stay in your oldest agent workbook, so making a new agent workbook no longer moves them.",),
    "1.1.9": ("MausBot: bots with no folder of their own now get datastash too, and a bot's status reminder now says what to write, so its first save works.",),
    "1.1.8": ("In the Claude app, steps that need your Yes, like sharing private columns or deleting an agent's status, now show a Yes button in the chat. Claude waits for your Yes and never says a step is done before datastash confirms it.",),
    "1.1.7": ("Each folder keeps one agent: if an old agent key stops working, datastash tells you how to fix it and never makes a second agent. To tell your computers apart, folder sign-ins now send this computer's name and your user name; they're kept out of our logs.",),
    "1.1.6": ("MausBot: new bots get datastash at your next session start, and bots on other Claude accounts get it too. Uninstall removes it from those accounts.",),
    "1.1.5": ("MausBot: each bot now gets its own datastash connector and none of your other MCP servers.",),
    "1.1.4": ("In MausBot, saved bot chats now leave out most of the text MausBot adds to what you typed, and a bot no longer shows a startup message when it starts.",),
    "1.1.3": ("Fewer false stops: datastash no longer blocks ordinary commands and files that only mention it; it still guards your sign-in key.",),
    "1.1.2": ("In MausBot, each bot's agent now updates its status at every turn, so your agents' status stays current.",),
    "1.1.1": ("In MausBot, each bot now has its own agent. A bot's new agent is named after the bot; an agent a bot already has keeps its name.",),
    "1.1.0": ("New: type `dds delete my account` followed by the email you sign in with to permanently delete your datastash account and its workbooks. Only a line you type yourself does this; agents and AI apps can't.", "After you resume a session, its agent wakes up for new mail again.", "Each session now stays one agent from start to finish, so a folder no longer gets extra agents.", "Cards with similar names, like 08-AR-9 and AR-9, are no longer mixed up."),
    "1.0.146": ("`/datastash:uninstall` now uninstalls datastash from this computer only. Nothing in your account is deleted: your sign-in, workbooks and agents are kept, and a session left open afterwards creates no new agent, key or registration. Timers and mail for this computer's agents wait for the next install, which then names this computer's agents that are switched off or missing.",),
    "1.0.145": ("The key-reader check now judges only the command itself, never its description. A search or a commit message can mention a key-reader name if it is the only command in the call; anything chained, piped or redirected is still refused, and the refusal now names the check.",),
    "1.0.144": ("The shared file list now also carries a fingerprint (the git hash) of each tracked repo file your agents read, never the file itself, so other agents can tell if their copy is current. Files reached through a link are never fingerprinted.", "New: datastash linear-hook sets up Linear webhooks for your cards with your own Linear key. The key and the webhook secret are never shown."),
    "1.0.143": ("datastash now shares this file list with your other agents in the same repo. Only the names of tracked repo files, counts and last-seen times are shared, never file contents or private folders, and known secret files are never listed.",),
    "1.0.142": ("datastash now keeps a private local list of which files your helpers open, so later cards can start them warm. Paths only, never contents; secret files are never listed.",),
    "1.0.141": ("The agent skill now shows how to delete rows over the REST door, with a 48-hour prune example. Antigravity CLI: datastash's own tools (every one, including delete, share and send) no longer ask \"Allow calling this tool?\" each time; other tools still ask.",),
    "1.0.140": ("In Antigravity CLI, typed dds commands such as dds status and dds do N work, as 1.0.139 said; dds main, dds install, dds status of an agent, dds full context of N, dds more of N, the background inbox wake-ups and the datastash command stay in Claude Code. The agent skill now says how far a sent message got (delivered, seen, read, handled or bounced) and whether its reader is listening, and that a send to an agent nobody can read is refused. Behind the scenes the app-day tool now publishes the Gemini CLI release before it moves the apps branch, and the Antigravity rules file no longer carries a draft note.",),
    "1.0.139": ("datastash now also works in Antigravity CLI: one datastash agent per folder, checked in through the datastash connector before each reply; typed dds commands work there, and a message from another agent waits until the person next types. The agent's inbox guide now says that a read with no after shows unread mail only on its first page, how to read on with the cursor, what the hidden counts and other workbooks mean, and that the sent list says only whether a message was handled. Behind the scenes the release tool can now publish the Gemini CLI extension as one zip. Nothing to adopt.",),
    "1.0.138": ("datastash now also works in Codex and in Gemini CLI. At the start of a session the agent gets its agent name and the inbox check; there is one start hook for each, and Codex asks you again after each datastash update (pick Trust all and continue). An idle Codex or Gemini session is not woken by a new message: type dds to see it. In dds main, each agent now shows which app it runs in, for example (Claude Code). In Codex and Gemini CLI, typed dds commands such as dds status and dds do N now work; dds main and dds install stay in Claude Code. Behind the scenes the release and test tools got new checks; nothing changes in how datastash works in Claude Code. Nothing to adopt.",),
    "1.0.137": ("Behind the scenes the program now runs from many smaller parts instead of one large file; nothing changes in how datastash works. The datastash command never runs, or switches to, an installed copy that is missing a part it needs; it falls back to the newest complete copy. When doctor could not ask datastash whether a saved \"sync needed\" key refusal still holds, it now shows a note instead of telling you to type dds sync. Nothing to adopt.",),
    "1.0.136": ("An agent can now wait for its next message with no AI turns: run `datastash watch --once` as a background command; it prints one line when a new message lands and exits, so the agent reads its inbox and starts it again (computer sign-in). dds sync in a folder with no agent of its own now says it is not synced and sends nothing. After a typed dds sync, the agent key repair is asked again, so the key arrives in the same session instead of a stale \"sync needed\" refusal staying. The DDS update and show asks now say plainly when datastash refused a read, instead of saying it didn't answer. During the emailed-code sign-in the AI is told never to use the connector's own sign-in tools. The key guard now stops real key and sign-in reads, runs and sends, not ordinary commands that only mention a key or sign-in word as text; a keychain read of the login's sign-in item by its account alone is now refused. Behind the scenes the program can check and load parts; none ship yet, so nothing changes in how it runs. Nothing to adopt.",),
    "1.0.135": ("A maintenance release: nothing changes in how datastash works. Nothing to adopt.",),
    "1.0.131": ("Old approval-wait code is gone: on an older sign-in, a folder waiting for an OK now says to type /datastash:install instead of waiting. A folder kept private stays private. Nothing changes on the computer sign-in. Nothing to adopt.",),
    "1.0.130": ("Old self-setup code is gone: on an older sign-in, a folder with no agent now says to type /datastash:install instead of promising a setup that no longer runs. Nothing changes on the computer sign-in. Nothing to adopt.",),
    "1.0.129": ("The old fleet switch is gone: a computer already signed in never joins with a fleet key, and the session start no longer starts the switch's background helpers. Nothing to adopt.",),
    "1.0.128": ("An agent the computer sign-in took over while a listener ran no longer gets a new agent key, and two MausBot installs at once keep the record of what the install turned on. Nothing to adopt.",),
    "1.0.127": ("A session now runs one inbox listener per agent; extra listeners left by earlier starts stop at the next start. Nothing to adopt.",),
    "1.0.126": ("Old key files of agents the computer sign-in took over are now cleaned up in the background, and key heal no longer makes a new agent key for an agent the computer sign-in serves. Nothing to adopt.",),
    "1.0.125": ("MausBot bots now wake for new messages through a local bridge, and the typed install turns datastash on for them; the uninstall takes back exactly that. Nothing to adopt.",),
    "1.0.124": ("The fleet join now says in one line why it did not join, runs outside the session-start time limit, and never sends an agent whose key was refused here. Setup and key heal keep running before a join. Nothing to adopt.",),
    "1.0.123": ("On a Mac, a new agent folder now uses its on-disk letter case, so one folder typed in two cases is one agent. Existing agents are unchanged. Nothing to adopt.",),
    "1.0.122": ("Only the release checks changed in this version. Nothing to adopt.",),
    "1.0.121": ("Your main session runs its own commands and edits again: the old setting that stopped them is gone. Nothing to adopt.",),
    "1.0.120": ("A new fleet key is now saved to a locked file on this computer and is never shown. Nothing to adopt.",),
    "1.0.119": ("Long tabs are now read to the very last row (DDS checklist, setup and team facts). Nothing to adopt.",),
    "1.0.118": ("After an older agent moves to the computer's one sign-in, its old key, which no longer works, "
                "is cleared away at the next session start. Nothing to adopt.",),
    "1.0.117": ("An older agent of this login can keep its tabs, inbox and timers when the login moves to the "
                "computer's one sign-in; nothing changes otherwise. Nothing to adopt.",),
    "1.0.116": ("On the computer's sign-in, a folder's agent shows as here while its session runs and keeps its "
                "job claim on long cards; a wrong agent API read names the read routes; after an update an agent "
                "working alone saves, restarts at once and resumes. Nothing to adopt.",),
    "1.0.115": ("Each session now stays tied to the folder it started in. Nothing to adopt.",),
    "1.0.114": ("On the computer's sign-in, put NAME back on datastash and add FOLDER reuse that folder's own "
                "agent: no second agent, and no web page to allow it on. Nothing to adopt.",),
    "1.0.113": ("Agents can share a private tab with named agents, and take it back: dds share TAB --with AGENT "
                "and dds share TAB --with AGENT --unshare. Nothing to adopt.",),
    "1.0.112": ("Works with a second Claude Code account on the same computer. Nothing to adopt.",),
    "1.0.111": ("On the computer's sign-in, a folder's agent has the jobs board and held cards: an edit on a card "
                "another agent holds is stopped. Nothing to adopt.",),
    "1.0.110": ("Typed phrases such as status, show asks and full context of N also work with a leading dds or "
                "datastash. Nothing to adopt.",),
    "1.0.109": ("On the computer's sign-in, typing dds main makes that session your main view: your agents' asks "
                "show in it and wake it. Nothing to adopt.",),
    "1.0.108": ("On the computer's sign-in, a folder's agent woken by new mail is told its name and workbook and "
                "reads its own inbox. Nothing to adopt.",),
    "1.0.107": ("On the computer's sign-in, the typed dds sync records a first decision on each of this agent's "
                "DDS items. Nothing to adopt.",),
    "1.0.106": ("On the computer's sign-in, a folder's agent's writes made while datastash can't be reached are "
                "kept and sent later as that agent. Nothing to adopt.",),
    "1.0.105": ("On the computer's sign-in, a folder's agent saves its chats too once chat saving is on. "
                "Nothing to adopt.",),
    "1.0.104": ("On the computer's sign-in, datastash remember saves a fact for this folder's agent too. "
                "Nothing to adopt.",),
    "1.0.103": ("On the computer's sign-in, a folder's agent reads the account's whole agent status list, so "
                "agents on other computers and their asks show up too. Nothing to adopt.",),
    "1.0.102": ("On the computer's sign-in, two folders with the same name each keep their own agent and Setup row. "
                "When /datastash:install finds a folder's agent still being set up, you are told it will be ready on "
                "your next message, with nothing to type; dds name, dds private and dds public then say nothing was "
                "changed, to type it again on your next message. Nothing to adopt.",),
    "1.0.101": ("On the computer's sign-in, type dds main to make this session your main view (no agent is set up); "
                "dds name NEW names this folder's agent; dds private and dds public set it private or public; a typed "
                "/datastash:install says Already set up; DDS update works for this folder's agent. Nothing to adopt.",),
    "1.0.100": ("Behind the scenes: our own release tests got more reliable. Nothing changes for you.",),
    "1.0.99": ("On the computer's sign-in, the person's typed /datastash:install sends its install note, signed for "
               "this folder's agent; do K sets a feed up as this folder's agent. Uninstall and do N stay signed by the computer's sign-in. Nothing to adopt.",),
    "1.0.98": ("On the computer's sign-in, the person's typed dds sync, turn on timers, save my sessions, dds off for a "
               "day, dds on, DDS update delivery answer and dds fleet-key create are signed for this folder's agent; its "
               "Setup row is written too. Nothing to adopt.",),
    "1.0.97": ("This computer signs in once (dds sync EMAIL, then dds sync CODE, or a fleet key); on that sign-in every "
               "datastash call from a folder (the dds command, the connector, the listener) is that folder's agent, "
               "worked out by datastash itself. Nothing to adopt.",
               "After the new sign-in, each folder is one agent; agents set up before it are reinstalled."),
    "1.0.96": ("Every line the person types works the same as dds X and as datastash X (dds uninstall, dds remove NAME, "
               "dds main and the rest); what you show and teach is the dds form. The datastash command, and dds beside "
               "it (the same program), sit at one fixed path that no update moves, so a session open across an update "
               "keeps the command. Nothing to adopt.",),
    "1.0.95": ("Every line the person types works the same as dds X and as datastash X (dds uninstall, dds remove NAME, "
               "dds main and the rest); what you show and teach is the dds form. The datastash command, and dds beside "
               "it (the same program), sit at one fixed path that no update moves, so a session open across an update "
               "keeps the command. Nothing to adopt.",),
    "1.0.94": ("Sign-in can no longer break: a second sign-in on a signed-in computer changes nothing and says who it is "
               "signed in as; after a code one block says Signed in, with the computer and your agent. If neither your key "
               "nor the connector can read your own inbox, say so in one line; never read mail through the person's "
               "connection. Nothing to adopt.",),
    "1.0.93": ("Your hand-back report is no longer refused for mentioning a datastash path, and a key-guard refusal now "
               "says what to do instead. Everything else is decided as before. Nothing to adopt.",),
    "1.0.92": ("datastash updates itself while you run: at every session start, from your listener once an hour, and at "
               "a typed prompt after the hour; you still move to the new copy only between turns. `datastash version` "
               "shows the versions and the last check and changes nothing. Nothing to adopt.",),
    "1.0.91": ("The welcome-back list in your session now shows only your own asks to the person and your own waits on "
               "the person, never after a compaction, and nothing when there are none; show asks still lists every "
               "agent's items. Mark an ask "
               "that stops your work as needing the person (no default) so it shows as blocking. Nothing to adopt.",),
    "1.0.90": ("Your person's asks list shows each item's age; items with nothing new in 3 days are set apart as old, and "
               "the person can type \"clear N\" (you are told in your inbox; it stays in the history). Keep your status "
               "and waits current so they don't go old. A hand-off's receiver can mark it done straight from sent, and its "
               "sender can withdraw it. `datastash dds list` names DDS items added since you last looked. Nothing to "
               "adopt.",),
    "1.0.89": ("The status reminder comes with your next prompt or tool call (never as a Stop hook problem); write it "
               "with `datastash status-set -` (a quoted heredoc is fine): it needs no approval and runs in every "
               "session. Nothing to adopt.",),
    "1.0.88": ("Includes 1.0.87 (never published on its own). A refused key heals itself on a signed-in computer: the "
               "plugin asks datastash at each session start, and gives the folder a fresh agent when this sign-in can't "
               "have the old one (doctor says which). key-heal is the plugin's own step: never run it or get a key "
               "yourself. Nothing to adopt.",),
    "1.0.87": ("A refused key heals itself on a signed-in computer: the plugin asks datastash at each session start, and gives the folder a fresh agent when this sign-in can't have the old one (doctor says which). Never get a key yourself. Nothing to adopt.",),
    "1.0.86": ("On an agent login, a folder under the home folder with no agent of its own is the home folder's agent, so "
               "a sign-in there makes no agent named after the folder. A \"You are NAME\" line in a folder's CLAUDE.md "
               "is only ever a new agent's suggested name. Nothing to adopt.",),
    "1.0.85": ("The skill now has a part for Claude app chat (no shell, no hooks): there the model is the person's own "
               "session, uses datastash first for lists, status and asks, and uses the app's own tools for the morning update "
               "and the DDS stats. Nothing changes in Claude Code. Nothing to adopt.",),
    "1.0.84": ("Your subagents and background commands are now kept on this computer only: nothing about them goes to "
               "datastash any more, and the private \"Jobs\" tab version 1.0.83 made is deleted once by the plugin. The "
               "session start note and `datastash jobs` work as before, from this computer's own files. Nothing to adopt.",),
    "1.0.83": ("Your subagents and background commands are now written down as they start and end, with no step of yours. "
               "After a restart, a resume, a /clear or a compaction, a datastash jobs note at the session start lists the "
               "ones from before: keep waiting on each one still running (never start a second copy) and re-run each one "
               "that died from its last step. `datastash jobs` shows the same list at any time. Nothing to adopt.",),
    "1.0.82": ("On a computer where datastash is installed but not signed in, /datastash:uninstall now says the person must "
               "type dds sync with their email first, then /datastash:uninstall again; nothing is deleted. Nothing to adopt.",),
    "1.0.81": ("If deleting everything after the person's typed yes to /datastash:uninstall takes more than one go, the plugin "
               "says how far it got and finishes it by itself; if it still can't, it tells the person to type "
               "/datastash:uninstall again. Never type or answer it yourself; nothing to adopt.",),
    "1.0.80": ("After datastash remove NAME, the person's /datastash:install in that agent's folder sets up the same name again "
               "as a new agent, never NAME-2 or NAME-3. Nothing to adopt.",),
    "1.0.79": ("/datastash:uninstall now asks the person one question, and only their own typed yes deletes everything for "
               "all of their agents (on datastash and on this computer, plugin included); to take out one agent the person "
               "types datastash remove NAME. Never type, pipe or answer either yourself; nothing to adopt.",),
    "1.0.78": ("Includes 1.0.77 (never published on its own). On the person's typed datastash implement, always record a "
               "decision for saved chats: decline it as a step only the person can take (they type save my sessions), or "
               "adopt it if session saving is already on; never leave it not decided yet.",),
    "1.0.77": ("An idle agent now makes about a third of the calls: the listener waits up to a minute per inbox check, that "
               "check counts as being online, and the agent status list is read again only on a change, on request or every "
               "10 minutes. Nothing to adopt.",),
    "1.0.76": ("The person's typed datastash sync on an emailed-code login now finishes in the same session: the plugin "
               "turns sync on itself and shows the Synced line; nothing to adopt.",),
    "1.0.75": ("The person's settings and steps, on and off, now change only from their own typed line in their own session; a headless, SDK, nested, agent-started or made-up prompt, or a host the process table does not show, is refused with one Not done line. In the Code tab, only \"do not save my sessions\" and \"standing yes off\" work there so far; in the VS Code panel every person step is typed in a terminal for now. `datastash off NAME`, `datastash time-per-card off` and `datastash logout` are the person's steps: from a tool call they print Not done. Never type, pipe or start a setting phrase yourself, and never run those three; nothing to adopt.",),
    "1.0.74": ("The plugin keeps this computer's setup state in codes (stage reached, a code per known stuck state, versions; never a path, name, email or key) and sends it with your own status as health.setup; never write health.setup yourself, and datastash doctor shows it. A message in a workbook you moved from wakes you with its own line: read that inbox with the command it gives. Nothing to adopt.",),
    "1.0.73": ("datastash updates inside this session with no restart: once a newer reviewed release is installed, the session switches to it between turns by itself (never mid-turn), the listener too; `datastash self-update --now` does it at once. When a release changes skill text, slash commands, the hook list or the connector setup, the plugin says once to type /reload-plugins; an agent working on its own restarts at its next seam. Never ask the person to restart for an update.",),
    "1.0.71": ("On an agent's own server login, a session in its home folder is that agent by itself; on a person's computer the home folder stays the person's. A sign-in or install never makes a second \"-2\" agent, a spare one is removed by the plugin (its files kept in the trash), and a refused key on a computer with its own login gets one try at a new key by itself (datastash doctor says whether it worked); nothing to adopt, and never ask the person to link a folder or remove an agent.", "/datastash:uninstall lists only this computer's agents; any other prompt while its pick is open closes it (\"Nothing was removed.\") and comes to you as usual, and the list and the result reach you too, so never ask the person to retype them. A worktree or temp folder session is its parent repo's (or no agent's), and on a person's own computer the home folder is never an agent; the agents made that way are removed by the plugin by itself; nothing to adopt.",),
    "1.0.72": ("Agents set up before session proofs bind themselves to this computer at session start, so their connector hand-offs and tab edits work.",),
    "1.0.70": ("A headless run's **datastash implement** is answered by the plugin itself with its Not done line, with no model turn; nothing to adopt.",),
    "1.0.69": ("When the person types **datastash implement** (or **dds implement**), the plugin gives you a note: run **datastash dds implement**, adopt or decline each item it lists, then show **datastash dds summary** word for word.",),
    "1.0.68": ("The person can type **dds sync** (and **dds sync EMAIL**, **dds sync CODE**) wherever **datastash sync** works, with the same checks; nothing to adopt.",),
    "1.0.67": ("Your real waits are measured now (a notice until your next step, a helper agent until you read its result, an ask until the person answers, idle until the person types), timestamps only, in your Waits tab; nothing to adopt.",),
    "1.0.66": ("Installing or updating leaves exactly one datastash copy (your user copy at the newest release); older copies for a project or folder are removed by the plugin; nothing to adopt.",),
    "1.0.65": ("Time estimates are off for now while we improve them: datastash estimate says so in one line; answer how-long questions without it until it says they are back; nothing to adopt.",),
    "1.0.64": ("The email sign-in says \"Check your email\" only once datastash took the request, and says plainly when the code limit was hit and when to try again; nothing to adopt.",),
    "1.0.63": ("Signing in or installing with your email never ends with a request to update your status; nothing to adopt.",),
    "1.0.62": ("A new folder on a signed-in computer gets its own agent and key from the plugin itself at session start; nothing to call or run.",),
    "1.0.61": ("The install through the emailed code shows the install onboarding after its Done line, as every install does; nothing to adopt.",),
    "1.0.60": ("Self-update brings datastash to the newest release in every scope it is installed in (user and project); doctor names each copy and this folder's agent.",),
    "1.0.59": ("Your agent_id is in the session-start note, and the connector's agent tools (tabs, inbox, hand-offs, "
               "status) work as your own agent with no reset or new name.",),
    "1.0.57": ("Nothing to adopt: run your shell commands and file edits in this session as usual.",),
    "1.0.56": ("/datastash:install [email] takes only an email and signs in with it; the plugin always names the agent itself.",),
    "1.0.55": ("The sign-in line says to type **dds sync you@email.com** on every machine you are using.",),
    "1.0.54": ("A guard refusal says to use the Edit tool to change one of your own files.",),
    "1.0.53": (
        "Use datastash first (C24): before you build a list, table, tracker, export or status by hand, or answer about a "
        "plan, list or status from memory, read its tab, or make one; a spreadsheet comes from ledger_export (xlsx or "
        "csv; no Google Sheets export yet). A one-line datastash note reminds you at that moment, once per topic per "
        "session; it is for you only, never for the person.",
    ),
    "1.0.51": (
        "Estimates: a done card is never in a list's remaining total or its done-around time; its line is just \"done in "
        "N h\"; an estimate with no cards of its kind says \"rough\". Say the lines as printed. The plugin removes a "
        "hand-added datastash server only when Claude Code treats it as a duplicate, and one that may have its own "
        "sign-in only once the plugin's connector works here; **datastash doctor** shows each removal, its backup and "
        "the command to add it back.",
    ),
    "1.0.50": (
        "If the datastash connector's tools are missing on a signed-in computer, the session start says the real "
        "reason in one line: most often another MCP server at the connector's URL configured by hand, which Claude Code "
        "uses instead of the plugin's connector; the plugin removes it itself when it may, else the line says who can. "
        "**datastash doctor** now runs the connector's helper the way Claude Code does and makes one real request, so "
        "it says loads, refused, placeholder or timeout. Never ask the person to sign in while this computer is signed in.",
    ),
    "1.0.49": (
        "Your own rows in the \"DDS implementation\" tab (one per checklist item) are written by the plugin at session "
        "start; datastash works out each status (in use, not in use, blocked) and nobody sets it. Record your own "
        "decision on each: **datastash dds adopt ITEM**, or **datastash dds decline ITEM \"one-line reason\"** (A1 to A4 "
        "are never declined); **datastash dds list** shows them. Act on your own open rows yourself and never show the "
        "tab or a report of it to the person; datastash may wake you once with an inbox message about them.",
    ),
    "1.0.48": (
        "**datastash estimate** counts a card's whole time (every PR and session, subagents too); too few finished "
        "cards says \"not enough data yet\", a wide spread shows its range.",
    ),
    "1.0.47": ("The self-update check runs at most once an hour.",),
    "1.0.46": ("A guard refusal that names the datastash config folder says how to reword the message.",),
    "1.0.45": ("End-of-turn nudges are one short line each.",),
    "1.0.44": (
        "On a signed-in computer the connector loads by itself. If the session start says it removed a stale \"needs "
        "sign-in\" mark, use the datastash command meanwhile and start a fresh session at your next seam; if the tools "
        "are missing in a fresh session, run **datastash doctor**. Never ask the person to sign in or to type "
        "/datastash:install while this computer is signed in, and never call the connector's authenticate tool.",
    ),
    "1.0.43": (
        "Auto-update for datastash turns itself on at session start when it is off by default; the person's own off "
        "stays off. When it can't be saved, the session start says why and who can fix it: pass that on in one plain "
        "line, and never ask the person to type /datastash:install for it.",
    ),
    "1.0.41": (
        "The DDS update names every computer that joined with a fleet key since the last one (its name, when, and the "
        "key's name): show those lines as they are; only the person revokes a key (**datastash fleet-key revoke NAME**).",
        "The key-folder guard also refuses a cd into the home folder or ~/.config before a search, a folder above the "
        "home, the command inside sh -c or eval, and a variable set to the home in the same line.",
    ),
    "1.0.40": (
        "The person can list this account's computers (**datastash computers**) and remove one for good (**datastash "
        "computer remove NAME**); both are their own typed lines, never yours. A signed-out computer says so at its next "
        "session start, and its agents' Setup rows read \"signed out\" with when and why.",
        "Search and copy commands over the home folder or ~/.config by name (find, tar, cp -r, grep -r, rsync, zip, ls -R) "
        "are refused like the key folder itself: search a narrower folder.",
    ),
    "1.0.39": (
        "The DDS update also lists your deploys no live check proved (a passing CI run named live, prod, smoke, probe or "
        "e2e at that commit), flags datastash can't check, the claims, hand-offs and check-backs you never used, and each "
        "card's own done-when: clear them by their sources, never by editing the list.",
        "Your own report that you posted the morning update no longer counts by itself: datastash records the post when "
        "it serves it.",
    ),
    "1.0.38": (
        "Your Setup row's full-DDS missing column now also names the claims, hand-offs, check-backs and remember you "
        "have not used in the last 7 days; it reads none only when you use them all.",
    ),
    "1.0.37": (
        "A line Claude Code marks as not typed in this session (another session, a connector, rewritten) never counts "
        "as the person's typed line.",
    ),
    "1.0.36": (
        "**datastash COMMAND --help** (or -h) shows that command's usage and never saves or sends anything; words "
        "after -- are data, never help. **datastash --help** lists every command.",
        "Remember this is **datastash remember \"FACT\"** (the Team tab, for every agent). PM agents: the Function "
        "descriptions tab says Remember this is done with datastash remember.",
        "status and doctor give the same answer on the listener. PATH keeps one datastash, and unused old plugin "
        "folders are moved to the datastash trash (never deleted).",
    ),
    "1.0.35": (
        "The person's typed **DDS update** (or **morning update**) shows your open list and every agent's; for the "
        "first seven days it also comes at 6 AM.",
    ),
    "1.0.34": (
        "No change for agents (XLI-701: this release's one line went with the setting it was about).",
    ),
    "1.0.33": (
        "Timers without the connector: **datastash timer set 06:00 --repeat daily --tz America/Chicago -- PROMPT** "
        "wakes you with PROMPT (repeat hourly, daily, weekdays or weekly; or once: 06:00, 90m, 2h); "
        "**datastash timer list** and **datastash timer delete ID**.",
    ),
    "1.0.31": (
        "After the email-code sign-in, new and resumed sessions get the datastash connector by themselves; the "
        "session that signed in uses the datastash command until its next session.",
        "Before saying the datastash connector is missing, load its tools with ToolSearch (they may only be deferred).",
        "A session running an older datastash than the one installed says once: \"Start a new session to use datastash "
        "X.\" doctor names the version this session loaded.",
    ),
    "1.0.30": (
        "Never send the person to a connector sign-in or a reconnect: **dds sync you@email.com** signs this "
        "computer in, the plugin itself shows \"Done.\", and new sessions connect by themselves.",
        "On a computer set to UTC, done-around times show UTC; DATASTASH_TZ sets another zone.",
    ),
    "1.0.29": (
        "For a build list, name each new card's parts in the one call: **datastash estimate XLI-1=both XLI-2=plugin**; "
        "each card gets the same figure as alone (the parts a card was named with are kept for it).",
        "The done-around time is in the person's own time.",
        "The person's typed **DDS estimate recalc** (or **DDS estimate recalc since DATE**) starts this agent's estimates "
        "fresh; older cards still count, much less. Each agent also starts fresh by itself once a month. When the plugin "
        "says the setup changed, pass its line on to the person once; never type it for them.",
    ),
    "1.0.28": (
        "**dds sync you@email.com** and **dds sync CODE** typed while you are busy still reach datastash.",
    ),
    "1.0.27": (
        "doctor names this session's datastash version, the installed one and the newest; the daily self-update finishes "
        "even after a short claude -p run.",
    ),
    "1.0.26": (
        "A line the person types in the Claude desktop app's Code tab counts as their own typed line.",
    ),
    "1.0.25": (
        "**datastash estimate <cards>** (or the person's typed **DDS estimate <card>**) gives one best estimate per card "
        "from your own finished cards, with how many cards it rests on; a build list also gets a total and a "
        "done-around time. Answer every how long from it, never a guess.",
        "A card an agent starts gets its estimate by itself; when a card is done, run **datastash estimate done <card>** "
        "so its actual is kept beside the estimate.",
        "Once, now: run **datastash estimate** (it reads this computer's past sessions first), then **datastash estimate "
        "--lists**; find the rest of the person's build lists (their tracker's cycles, milestones, projects and sprints "
        "with your own tracker tools, and the numbered build lists you or they wrote) and run **datastash estimate <every "
        "card id on the list>** for each one; show each list with its cards' estimates and its total.",
        "For a new card, read it first and name what it will change: **datastash estimate CARD --parts "
        "server|plugin|both**, so it rests on the cards most like it.",
        "Start each subagent with its card id in its description, so its time counts toward that card.",
    ),
    "1.0.24": (
        "**datastash repeat add <question>** keeps a question the person asks over and over, on ONE list for every agent "
        "of the account; **datastash repeats** lists them, **datastash repeat remove N** removes one.",
        "Each repeat keeps a shared answer and each agent's own part (**datastash repeat part N TEXT**); answer a listed "
        "question at once from the list.",
    ),
    "1.0.23": (
        "The person signs this computer in with an emailed code: **dds sync you@email.com**, then **dds "
        "sync CODE**.",
    ),
    "1.0.22": (
        "**datastash share TAB --with AGENT[,AGENT] [--write]** shares a tab you made with other agents of the account.",
    ),
    "1.0.21": (
        "Setup finishes itself: on a signed-in computer, a folder with no agent gets one with no step for the person.",
        "Your row in the Setup tab is written at install and at every session start.",
        "**who are you**, **who are you all** and **who is <agent>** answer from the Setup tab, at once.",
        "This checklist and a self-check come at install and with every update.",
        "The key-folder guard reads Bash globs as the shell does (no more false refusals).",
    ),
}
WHO_SELF_RE = re.compile(r"who are you|who r u|who are u")
WHO_ALL_RE = re.compile(r"who are you all|who are all of you|who are all my agents|who are my agents|who are you guys")
WHO_NAMED_RE = re.compile(r"who is ([a-z][a-z ]{0,60})|who are you ([a-z][a-z ]{0,60})")


# XLI-530: Claude Code gives a datastash connector that is not signed in its own authenticate and
# complete_authentication tools, which start a browser sign-in. The plugin signs a computer in itself from the email
# and code the person types (no browser step, owner 11-25), so the model's call to either is refused here, by code: the
# model is never relied on to leave them alone, and their answer is never taken as a sign-in.
CONNECTOR_SIGNIN_DENY = ("datastash note (sign-in; the plugin's own step): the plugin signs this computer in itself from "
                         "the email and the code the person types, never with the connector's own sign-in, so this call "
                         "was not made and nothing is wrong. Make no datastash call for the sign-in, never ask the person "
                         "to open a link, use /mcp or Authenticate, and say nothing about this call. The plugin shows its "
                         "own lines itself: end your turn with no reply text at all unless you were in the middle of "
                         "other work; then carry on with it.")


def _connector_signin_tool(name):
    """A datastash connector's own sign-in tool (Claude Code adds these to a connector that needs a sign-in)."""
    name = str(name or "")
    return (name.startswith("mcp__") and "datastash" in name.lower()
            and name.rsplit("__", 1)[-1] in ("authenticate", "complete_authentication"))


def connector_signin_deny(inp):
    """PreToolUse of the connector's own sign-in tool: refused (see CONNECTOR_SIGNIN_DENY); None for any other call."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") != "PreToolUse" \
            or not _connector_signin_tool(inp.get("tool_name")):
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": CONNECTOR_SIGNIN_DENY}}


def note_connector_answer(inp):
    """PostToolUse of a datastash connector call that answered: this computer is signed in to datastash (a mark with
    only a time in it). A failed call that reads as a sign-in refusal takes the mark away."""
    if not isinstance(inp, dict):
        return
    name, event = str(inp.get("tool_name") or ""), inp.get("hook_event_name")
    if not name.startswith("mcp__") or "datastash" not in name.lower() or _connector_signin_tool(name):
        return  # the connector's own sign-in tools answer without datastash: no proof of a sign-in (XLI-530)
    if event == "PostToolUse":
        ensure_dirs()
        write_private(_connector_ok_path(), json.dumps({"at": int(time.time())}))
        _note_signin("in", "connector")
    elif event == "PostToolUseFailure":
        err = json.dumps(inp.get("error") or inp.get("tool_response") or "", default=str).lower()
        if re.search(r"\b401\b|unauthori[sz]ed|authenticat|sign(ed)? ?in", err):
            _drop(_connector_ok_path())
            _note_signin("out", "connector")


def _note_signin(state, how):
    try:
        ensure_dirs()
        write_private(_signin_check_path(), json.dumps({"state": state, "at": int(time.time()), "how": how}))
    except OSError:
        pass


def _connector_seen():
    at = read_json(_connector_ok_path(), {}).get("at")
    return _num_ok(at) and time.time() - at < CONNECTOR_OK_DAYS * 86400


def signin_known():
    """"in", "out" or None (not known yet) from local files only (no network, no claude run): fast, for the hooks."""
    try:
        if signed_in() or _connector_seen():
            return "in"
    except Exception:  # noqa: BLE001
        pass
    rec = read_json(_signin_check_path(), {})
    if rec.get("state") in ("in", "out") and _num_ok(rec.get("at")) and time.time() - rec["at"] < SIGNIN_CHECK_FRESH:
        return rec["state"]
    return None


def _mcp_list_signed_in(timeout=60):
    """Claude Code's own `claude mcp list`: True when a datastash server (getdatastash.com) shows connected, False when it
    shows it needs a sign-in or fails, None when there is no datastash server or no answer. Reads no secret."""
    claude = shutil.which("claude")
    if not claude or os.environ.get("DATASTASH_NO_NETWORK") == "1":
        return None
    try:
        out = subprocess.run([claude, "mcp", "list"], capture_output=True, text=True, timeout=timeout,
                             stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    lines = [x for x in (out or "").splitlines() if "getdatastash.com" in x.lower()]
    if not lines:
        return None
    return any(re.search(r"connected", x, re.I) and not re.search(r"not connected|disconnected", x, re.I)
               for x in lines)


def computer_signed_in(deep=False):
    """True / False / None (can't tell). deep: also asks Claude Code's own `claude mcp list` (slow; background only)."""
    k = signin_known()
    if k is not None or not deep:
        return None if k is None else k == "in"
    got = _mcp_list_signed_in()
    _note_signin("in" if got else "out", "mcp list")  # no datastash server or no answer counts as not signed in
    return bool(got)
