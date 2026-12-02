#!/usr/bin/env bash
# setup-matrix.sh (XLI-529, the setup test list: every install case, unattended, is the only measure of done): one
# unattended run of every row of card XLI-529 (rewritten 12-01 for the new install model,
# ~/x/ops/install-simpler-research-20261201.md section 3), plus row s for the owner's 12-02 ruling ("dds and datastash
# are interchangeable"), on throwaway selftest accounts and throwaway HOMEs, against prod (https://getdatastash.com) and
# the published plugin (or a tag or candidate, as test/e2e-real.sh). It fixes nothing: it measures. A FAIL names its
# research section 4 state number. Rows the new model is not built for yet FAIL today (honestly, never skipped).
#
# Usage:
#   test/setup-matrix.sh                  every row (Linux rows here; the Mac rows only with SM_MAC_SSH, else NOT RUN)
#   test/setup-matrix.sh --row NAME ...   only those rows (one row alone: under 5 minutes, plus any sign-in pace wait;
#                                         a row that needs "a signed-in computer" signs one in first: one more code)
#   test/setup-matrix.sh --list           the rows
#   test/setup-matrix.sh --cleanup        delete this runner's own leftover accounts (after a killed run; a normal run
#                                         does it itself, at its start and at each lane's end); never anyone else's
# Exit 0 every row run PASSES, 1 a row FAILS or the secret scan found something, 2 can't run here.
#
# Typed lines: every line the harness types as the person uses the dds form the plugin teaches ("dds sync <email>", then
# the code alone, "dds install", "dds main", "dds name NEW", "dds fleet-key create", "dds uninstall"); only row s also
# types the datastash form, to compare. A line counts as answered when the plugin's answer is on screen (its own echo left
# out) or in the plugin's hook message in the session's transcript. It "went to the model" only when the transcript
# records a model message after it and no plugin answer came (the "esc to interrupt" status line is never the evidence:
# it shows while the plugin's own hook runs too); then the turn is stopped with Esc (never while a hook runs), the row
# FAILs naming it, and a setup step goes on with the other form (noted). The harness's own looks inside a session (the command in the session's shell) use Claude Code's "!" bash
# mode: no model turn, not a person's line, never counted.
#
# The sign-in pace and how long a run takes: the server allows 20 selftest sign-ins an hour from this box for all
# labels together. The runner counts every account sign-in and every emailed code in one ledger (E2E_SIGNIN_LEDGER,
# default ~/.local/state/datastash-e2e/selftest-signins, shared with test/e2e-real.sh's budget) and waits before one
# would pass SM_SIGNINS_PER_HOUR (default 18). A whole run needs about 14 (4 lane accounts; codes: lane a 1, b 3, c 2,
# d 4; more only when a row's product fault asks for extra codes; row k's computer then serves the fleet-key row, and
# row i asks no code for its half that waits on the owner), because rows that need "a signed-in computer" share the
# lane's one, each with its own new folders. Only sign-ins that went through are counted: a refused account try never
# uses up the cap. Run time: the four lanes run side by side and the longest (lane a, nine rows) takes about 13 minutes,
# so the whole list takes about 15 minutes when the server has four free selftest account slots. The server keeps at
# most 10 live selftest accounts for every harness on this box; with only two free, lanes c and d wait for lanes a and b
# and the list takes about 26 minutes (12-02 05:20 run). Under 20 minutes needs four free slots at the start.
#
# What it reuses from test/e2e-real.sh (helpers copied, as test/e2e-uninstall.sh does): the launcher (the Claude login
# from E2E_CLAUDE_ENV, env only), the throwaway HOME with the plugin installed by Claude Code's own "claude plugin"
# commands, the tmux session per Claude Code session, the code from datastash's selftest door (pasted from a tmux
# buffer, never on a command line), the permission-dialog rule, the code ledger, the target choice (E2E_TAG,
# E2E_CANDIDATE), and test/e2e_server.py signin to make a throwaway account.
#
# Cleanup: the runner removes ONLY what it made, with the product's own commands, and lists each removal in the proof:
# its lane accounts (typed "dds uninstall" + yes, else the plugin's /datastash:uninstall), the agents row s makes and
# removes ("dds remove" / "datastash remove"), and its throwaway HOMEs (moved to ~/trash). It never calls a tab or
# workbook delete; its only account deletes are of labels its own ledger shows it made.
#
# Branch notes (XLI-529):
# - Local server: none. Every row runs against prod. Row q (migration) needs the target plugin's "datastash adopt
#   --dry-run" (XLI-538); until a plugin has it, the row FAILs at once and makes nothing.
# - The working check and the identity helpers read the installed plugin: agent_for() up to 1.0.94; a plugin without
#   it is asked with "datastash whoami --json" ({name or agent_id, workbook_id, label}): XLI-538 keeps one of the two.
#   account_names() and computers_named() read the plugin's own login helpers (_login_list, COMPUTERS_PATH).
# - Row k no longer FAILs on "the next start runs the old version" (that is XLI-528, a separate card): it checks the
#   card's target, the identity across versions and the command in the session that was open when the update landed.
# - Row g may PASS on 1.0.94: XLI-530 (1.0.94) made a second sign-in on a signed-in computer a no-op; the research
#   reuses that unchanged, so a PASS there is the product, not a harness bug.
# Accounts: one selftest test account per lane, made new for this run: label "sm-<run stamp>-<lane><n>" (made by the
# selftest sign-in, test/e2e_server.py signin; the email-code door only finds an account). The server keeps at most 10
# live selftest accounts for everyone on this box (other harnesses and agents use them at the same time), and has no
# list of them. So the run counts its free slots by making its lane accounts one at a time until the server answers
# too_many_accounts: the lanes run side by side within the slots it got, and the rows of a lane with no slot wait and
# run in sequence on a slot a finished lane freed (never on anyone else's account). Each lane ends by deleting its own
# account with the product's own typed "/datastash:uninstall" + "yes" from one of its signed-in throwaway computers
# (every agent, workbook, login and fleet key of that account goes with it); lane d's row i IS that delete. That
# happens always: pass, fail, or a stopped lane (TERM). The runner deletes ONLY accounts it made: each account it makes
# is noted in a local ledger (SM_OWNED, default ~/.local/state/datastash-e2e/setup-matrix-owned.tsv) the moment the
# server made it, and its delete is noted there too; a delete is refused for any label the ledger does not show as made
# and not yet deleted. A killed run's leftovers (made, not deleted) are deleted at the start of the next run, or with
# --cleanup. The cap of 10 is never changed and no other account is ever touched.
# The temp HOMEs (one folder per run) move to ~/trash at the end, pass or fail or killed (never rm).
#
# A computer: one throwaway HOME, its own OS user name (USER/LOGNAME) and computer name (DATASTASH_DEVICE_NAME), its own
# sign-in. That is everything the plugin sends as the computer's identity (device_name, os, user; there is no stable
# computer id: review B 2a), and every file it keeps (the datastash config folder and ~/.claude in that HOME). "Two
# computers" are two such HOMEs signed in separately to the same account. NOT covered by that fake: a second network
# address (both come from this box's address, so the server's per-network limits and records see one network), a second
# machine's clock and host name, an OS keychain (no D-Bus here: the plugin keeps its login in its mode-600 files, as on
# any server), Claude Code's own per-machine login (all sessions use the one e2e Claude login), and processes being truly
# apart (one OS user owns them all).
#
# Working agent (the pass of every row): in that folder, the plugin's own datastash command (the one the agent's session
# runs) sends a marked message to the folder's agent inbox, reads it back from that inbox, answers it (reply_to), and
# sets the agent's status, all as that folder's agent (datastash api: its own key up to 1.0.94, the computer's one
# credential plus the folder in the new model; it never uses the person's connection).
# Multi-agent rows also check no agent sees another agent's message in its own inbox. No model turn decides it.
# Typed lines: every line typed into a session in the measured part of the row, repair lines included (each row says
# where its measured part starts). Permission answers ("Yes" to a dialog) are counted apart, in the row's note.
# Seconds: from the first typed line of the measured part (for a 0-line row: the session start) to the working check.
# A row that sends the person to a web page (a getdatastash.com link on screen) FAILs naming the page.
#
# The Mac rows (fresh Mac user, laptop sleep) run only with SM_MAC_SSH=<ssh target of the Mac test user, e.g. test3@mac>;
# without it they print NOT RUN (never PASS). What they need on the Mac, with no code change here:
#   - the OS user (test3) reachable by key over ssh from this box (BatchMode), with tmux, python3, git and Claude Code on
#     the PATH given by SM_MAC_PATH (default /opt/homebrew/bin:/usr/local/bin:$HOME/.npm-global/bin:/usr/bin:/bin), Claude
#     Code signed in as that user (its own Claude login in its keychain; this box's token never goes to the Mac);
#   - the plugin path: the published marketplace (or, for a tag or candidate, the same pinned catalog copied over with
#     scp), installed with "claude plugin marketplace add" + "claude plugin install datastash@datastash --scope user";
#   - "fresh": each Mac row runs in a temp HOME this run makes on the Mac (mktemp under /tmp, with this run's marker);
#     the row refuses to start unless every Mac command runs inside it. The Mac user's real HOME, keychain login, config
#     and own sessions are never signed out, moved, uninstalled or frozen;
#   - typed lines: fed into the Mac's tmux session over ssh (send-keys), the code pasted from a Mac tmux buffer loaded
#     over ssh stdin (never a command line);
#   - the emailed code: read from the selftest door by THIS box (the door answers only the build box's address) for the
#     Mac lane's own throwaway account (label <prefix>-m);
#   - laptop sleep: every process of the Mac session (claude, its hooks, the datastash listener) is frozen with SIGSTOP
#     for SM_SLEEP_SECONDS (default 120) and thawed with SIGCONT, which stops the clock for them as sleep does; with
#     SM_MAC_NETWORK_CMD set (e.g. "networksetup -setairportnetwork en0 OTHER-SSID", run as test3 over ssh with the
#     rights that needs), the network changes while frozen. A real lid-close sleep needs a wake source the harness can't
#     give over ssh (pmset relative wake needs root); SM_MAC_SLEEP_CMD replaces the freeze with any command that sleeps
#     and wakes the Mac and returns after the wake. Without it, only the processes of the row's own tmux session are frozen.
# The Mac rows read the same pass rules as the Linux rows (fresh Mac: 2 lines, <= 30 s; sleep: 0 lines, working <= 60 s
# after the wake). Run them with: SM_MAC_SSH=test3@<mac> test/setup-matrix.sh --row fresh-mac --row laptop-sleep
#
# Inputs (files, never printed): E2E_CLAUDE_ENV, E2E_SELFTEST_SECRET_FILE (as test/e2e-real.sh). Options: E2E_TAG,
# E2E_CANDIDATE, E2E_MODEL (as test/e2e-real.sh), SM_OWNED (the ledger of accounts this runner made), SM_SLOT_WAIT_MIN
# (default 20: how long rows wait for a free account slot before they FAIL "no free selftest account slot"),
# SM_DEADLINE_MIN (default 90: lanes still running
# then are stopped and their rows FAIL "did not finish"), SM_CODES_PER_10MIN (default 16: code requests this box makes in
# any 10 minutes, all harnesses together, under the server's 20 per network), SM_PROOFS (default ~/x/ops/proofs).
# Output: the table at the end, ~/x/ops/proofs/setup-matrix-<UTC stamp>.md, and the lanes' logs in
# ~/x/ops/proofs/setup-matrix-<UTC stamp>-logs/. Every printed line passes a mask (codes, emails, keys, tokens), and the
# run ends with a scan of everything it wrote: the plugin's keys and tokens by their fixed shapes, and the exact values of
# the run's fleet key, the selftest secret and the Claude login. Any hit FAILs the run (only the file and line are named).
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
MARKET="xlsx-for-ai-dev/datastash-claude-code"
CLAUDE_BIN="$(command -v claude || true)"
REAL_HOME="$HOME"
CLAUDE_ENV="${E2E_CLAUDE_ENV:-/home/xpm/handover/claude-e2e.env}"
SECRET_FILE="${E2E_SELFTEST_SECRET_FILE:-/home/xpm/handover/selftest-oauth.secret}"
CODE_LEDGER="${E2E_CODE_LEDGER:-$REAL_HOME/.local/state/datastash-e2e/email-codes}"
OWNED="${SM_OWNED:-$REAL_HOME/.local/state/datastash-e2e/setup-matrix-owned.tsv}"
# every selftest sign-in this box makes (account sign-ins and emailed codes, all harnesses that keep this ledger): the
# server allows 20 an hour for all labels together, so the runner keeps under SM_SIGNINS_PER_HOUR (default 18)
SIGNIN_LEDGER="${E2E_SIGNIN_LEDGER:-$REAL_HOME/.local/state/datastash-e2e/selftest-signins}"
PROOFS="${SM_PROOFS:-$REAL_HOME/x/ops/proofs}"
SMPY=(python3 -I "$HERE/setup_matrix.py")
UNINSTALL_Q="Do you want to delete everything for all of your agents?"

say() { printf '[%s] %s%s\n' "$(date -u +%H:%M:%SZ)" "${LANE:+[$LANE] }" "$*"; }
mask() { sed -uE 's/(sync[[:space:]]+)[0-9]{6}([^0-9]|$)/\1<code>\2/g; s/selftest-oauth-[A-Za-z0-9._-]*@example\.invalid/<test email>/g; s/\b(ds(at|rt|ak|fk|mk)_|ldgr_[a-z]{1,8}_)[A-Za-z0-9_-]{8,}/<secret>/g' | "${SMPY[@]}" mask; }

# ---------------------------------------------------------------- the target (as test/e2e-real.sh)
vt() { python3 -I -c 'import sys; print(".".join("%05d" % int(x) for x in sys.argv[1].lstrip("v").split(".")))' "$1"; }
tag_sha() { git -C "$REPO" rev-parse --verify --quiet "$1^{commit}"; }
version_at() { git -C "$REPO" show "$1:plugins/datastash/.claude-plugin/plugin.json" | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["version"])'; }
resolve_target() {
  git -C "$REPO" fetch -q --tags "$(git -C "$REPO" remote | head -n 1)" 2>/dev/null
  NEWEST_TAG="$(git -C "$REPO" tag -l 'v[0-9]*.[0-9]*.[0-9]*' | while read -r t; do printf '%s %s\n' "$(vt "$t")" "$t"; done | sort | tail -n 1 | cut -d' ' -f2)"
  PUBLISHED_REF="$(python3 -I -c 'import json,sys; print(next(p for p in json.load(open(sys.argv[1]))["plugins"] if p["name"]=="datastash")["source"]["ref"])' "$REPO/.claude-plugin/marketplace.json")"
  if [[ -n "${E2E_CANDIDATE:-}" ]]; then
    git -C "$REPO" fetch -q "$(git -C "$REPO" remote | head -n 1)" "$E2E_CANDIDATE" 2>/dev/null
    TARGET_SHA="$(git -C "$REPO" rev-parse --verify --quiet 'FETCH_HEAD^{commit}')" || { echo "CAN'T RUN: candidate $E2E_CANDIDATE is not on the remote"; exit 2; }
    TARGET_REF="$E2E_CANDIDATE" FROM=local
  elif [[ -n "${E2E_TAG:-}" ]]; then
    TARGET_SHA="$(tag_sha "$E2E_TAG")" || { echo "CAN'T RUN: no tag $E2E_TAG"; exit 2; }
    TARGET_REF="$E2E_TAG" FROM=local
  else
    TARGET_REF="$PUBLISHED_REF" TARGET_SHA="$(tag_sha "$PUBLISHED_REF")" FROM=published
  fi
  TARGET_VERSION="$(version_at "$TARGET_SHA")"
  OLD_TAG="${E2E_OLD_TAG:-$(git -C "$REPO" tag -l 'v[0-9]*.[0-9]*.[0-9]*' | while read -r t; do printf '%s %s\n' "$(vt "$t")" "$t"; done | sort \
    | awk -v v="$(vt "$TARGET_VERSION")" '$1 < v' | tail -n 1 | cut -d' ' -f2)}"
  OLD_SHA="$(tag_sha "$OLD_TAG")" || { echo "CAN'T RUN: no previous tag ($OLD_TAG)"; exit 2; }
  export NEWEST_TAG PUBLISHED_REF TARGET_REF TARGET_SHA TARGET_VERSION FROM OLD_TAG OLD_SHA
}
pinned_catalog() {  # pinned_catalog <dir> <ref> <sha>
  mkdir -p "$1/.claude-plugin"
  python3 -I - "$REPO/.claude-plugin/marketplace.json" "$1/.claude-plugin/marketplace.json" "$2" "$3" <<'PY'
import json, sys
cat = json.load(open(sys.argv[1]))
for p in cat["plugins"]:
    if p["name"] == "datastash":
        p["source"].update(ref=sys.argv[3], sha=sys.argv[4])
json.dump(cat, open(sys.argv[2], "w"), indent=2)
PY
}
write_launcher() {  # the launcher (test/e2e-real.sh): the Claude token is read and exported inside the session only
  cat > "$WORK/launch.sh" <<'EOF'
#!/usr/bin/env bash
if [[ -n "${E2E_CLAUDE_ENV_FILE:-}" && -r "$E2E_CLAUDE_ENV_FILE" ]]; then
  tok="$(sed -n 's/^CLAUDE_CODE_OAUTH_TOKEN=//p' "$E2E_CLAUDE_ENV_FILE" | head -n 1 | tr -d '\r')"
  tok="${tok#\"}"; tok="${tok%\"}"; tok="${tok#\'}"; tok="${tok%\'}"
  [[ -n "$tok" ]] && export CLAUDE_CODE_OAUTH_TOKEN="$tok"
  unset tok
fi
unset E2E_CLAUDE_ENV_FILE
exec "$@"
EOF
  chmod 700 "$WORK/launch.sh"
}

# ================================================================ one lane (its own process, its own account)
lane_setup() {  # lane_setup <lane>: the lane's globals
  LANE="$1"; WORK="$RUNDIR/$LANE"; RESULTS="$RUNDIR/results"; mkdir -p "$WORK" "$RESULTS"
  ACCOUNT="${SM_LANE_LABEL:-}"; EMAIL="selftest-oauth-$ACCOUNT@example.invalid"
  if [[ ! "$ACCOUNT" =~ ^sm-[0-9]{12}-[a-z][0-9]{1,3}$ ]] || ! owned_mine "$ACCOUNT"; then
    echo "CAN'T RUN: lane $1's label \"$ACCOUNT\" is not an account this runner made (it deletes its account at the end)"; exit 2
  fi
  RS="$(date -u +%m%d%H%M)$LANE"; RUN="sm$RUNSTAMP$LANE"
  T="" N=0 SIGNED="" DELETED=0
  if [[ "$LANE" == m ]]; then mac_transport; else local_transport; fi
  write_launcher
  TARGET_CATALOG="$MARKET"
  if [[ "$FROM" == local ]]; then pinned_catalog "$WORK/catalog-target" "$TARGET_REF" "$TARGET_SHA"; TARGET_CATALOG="$WORK/catalog-target"; fi
}
lane_main() {
  lane_setup "$1"; shift
  trap lane_cleanup EXIT
  trap 'exit 130' INT TERM
  say "lane $LANE: account label \"$ACCOUNT\" (made for this run), rows: $*"
  local r
  for r in "$@"; do run_row "$r"; done
  return 0
}

owned_mine() { "${SMPY[@]}" owned "$OWNED" mine "$1"; }  # owned_mine LABEL: an account this runner made, not yet deleted
owned_note() { "${SMPY[@]}" owned "$OWNED" "$1" "$2" >/dev/null; }  # owned_note made|deleted LABEL
acquire() {  # acquire LABEL: make this run's account LABEL (one selftest sign-in). 0 made (noted in the ledger);
  # 1 no free slot (too_many_accounts); 2 try again later (rate_limited, closing, no answer); 3 refused otherwise
  local out rc
  pace_signin wait || { ACQ_WHY="no sign-in slot in the hour (the sign-in pace)"; return 2; }
  out="$(E2E_SIGNIN_LEDGER="" E2E_ACCOUNT="$1" E2E_SELFTEST_SECRET_FILE="$SECRET_FILE" E2E_SERVER_TOKEN_FILE="$RUNDIR/acquire-token.json" python3 -I "$HERE/e2e_server.py" signin 2>&1)"
  rc=$?
  if ((rc == 0)); then note_signin; owned_note made "$1"; return 0; fi
  ACQ_WHY="$(tail -n 1 <<<"$out" | mask | cut -c1-200)"
  grep -q "too_many_accounts" <<<"$out" && return 1
  grep -qE "rate_limited|closing|timed out|URLError|Connection" <<<"$out" && return 2
  return 3
}
ensure_account() {  # a leftover account of this runner exists to be deleted (made again fresh after a delete, which is
  # this runner's own label all the same); 1 when it can't be signed in (then it is not live: closed, or no slot for it)
  local i out
  owned_mine "$ACCOUNT" || { say "account \"$ACCOUNT\": not an account this runner made; left alone"; return 1; }
  for ((i = 0; i < 20; i++)); do
    pace_signin wait || return 1
    out="$(E2E_SIGNIN_LEDGER="" E2E_ACCOUNT="$ACCOUNT" E2E_SELFTEST_SECRET_FILE="$SECRET_FILE" E2E_SERVER_TOKEN_FILE="$WORK/server-token.json" python3 -I "$HERE/e2e_server.py" signin 2>&1)"
    if [[ $? -eq 0 ]]; then note_signin; say "account \"$ACCOUNT\": ready"; return 0; fi
    say "account \"$ACCOUNT\": $(tail -n 1 <<<"$out" | mask | cut -c1-200)"
    grep -q "too_many_accounts" <<<"$out" && { say "account \"$ACCOUNT\" is not live (no slot would be needed for a live one): noted as deleted"; owned_note deleted "$ACCOUNT"; return 1; }
    grep -qE "closing|rate_limited" <<<"$out" || return 1
    sleep 15
  done
  return 1
}

lane_cleanup() {  # pass, fail or killed: the lane's account goes (typed uninstall + yes), sessions stop
  trap - EXIT
  trap '' INT TERM
  local s
  ((DELETED)) || delete_account || say "cleanup: the account \"$ACCOUNT\" was NOT deleted; the next run (or --cleanup) deletes it"
  for s in $(hx tmux ls -F '#{session_name}' 2>/dev/null | grep "^$RUN-"); do hx tmux kill-session -t "$s" 2>/dev/null; done
  [[ "$LANE" != m ]] && { pkill -f "$WORK/" 2>/dev/null; sleep 1; pkill -9 -f "$WORK/" 2>/dev/null; }
  say "lane $LANE done"
}

# ---------------------------------------------------------------- transport: this box, or the Mac test user over ssh
local_transport() { hx() { "$@"; }; }
mac_transport() {
  MACPATH="${SM_MAC_PATH:-/opt/homebrew/bin:/usr/local/bin:\$HOME/.npm-global/bin:/usr/bin:/bin}"
  # every Mac command runs with HOME set to the temp HOME this run made there (mac_fresh); never the user's real HOME
  hx() { ssh -o BatchMode=yes -o ConnectTimeout=20 "$SM_MAC_SSH" "PATH=$MACPATH; export PATH; ${MAC_HOME:+HOME=$(printf '%q' "$MAC_HOME"); export HOME; }$(printf '%q ' "$@")"; }
}
fexists() { hx test -e "$1"; }

# ---------------------------------------------------------------- the session helpers (from test/e2e-real.sh)
pane() { hx tmux capture-pane -t "$T" -p -J -S -3000 2>/dev/null; }
flat() { pane | tr -s ' \t\n' ' ' | tr -d '*'; }
screen() { hx tmux capture-pane -t "$T" -p -J 2>/dev/null; }
show_tail() { screen | grep -v '^[[:space:]]*$' | tail -n "${1:-14}" | mask | sed 's/^/    | /'; }
wait_until() { local end=$(( $(date +%s) + $2 )); while (( $(date +%s) < end )); do eval "$1" && return 0; sleep 0.5; done; return 1; }
wait_dlg() { local end=$(( $(date +%s) + $2 )); while (( $(date +%s) < end )); do dialog; eval "$1" && return 0; sleep 1; done; return 1; }  # and answers dialogs
hook_running() { screen | grep -qiE "running [A-Za-z]+ hooks?"; }  # the plugin's own hook is running (it shows "esc to interrupt" too)
busy() { screen | grep -qE "esc to interrupt" && ! hook_running; }  # something other than a hook is running
transcript() {  # the session's own transcript (the newest one in that HOME): what Claude Code recorded, never the screen
  hx sh -c 'f="$(ls -t "$1"/.claude/projects/*/*.jsonl 2>/dev/null | head -n 1)"; [ -n "$f" ] && cat "$f"' _ "$CUR_H" 2>/dev/null
}
turn_of() { transcript | "${SMPY[@]}" turn "$1"; }  # turn_of <line>: users=N, assistant=0|1, hook: TEXT (setup_matrix.py)
answer_seen() {  # answer_seen <line> <regex> <count before> <users before>: the plugin's answer is on screen (not the
  # typed line's own echo) or in a hook message recorded after this typing of the line
  (( $(answer_count "$1" "$2") > $3 )) && return 0
  local t; t="$(turn_of "$1")"
  (( $(sed -n 's/^users=//p' <<<"$t") > $4 )) && sed -n 's/^hook: //p' <<<"$t" | grep -qE "$2"
}
model_turn() {  # model_turn <line> <users before>: a model message was recorded after this typing of the line (a hook
  # running never writes one); never read from the status line
  local t; t="$(turn_of "$1")"
  (( $(sed -n 's/^users=//p' <<<"$t") > $2 )) && grep -qx "assistant=1" <<<"$t"
}
answer_count() {  # answer_count <line> <regex>: lines on screen matching the answer, the typed line's own echo left out
  pane | awk -v t="$1" '{ s = $0; e = sub(/^[[:space:]]*❯[[:space:]]*/, "", s); sub(/[[:space:]]+$/, "", s); if (e && s == t) next; print }' | grep -cE "$2"
}
probe() {  # probe <shell command>: the harness runs it in the session's own shell (Claude Code's "!" bash mode: no model
  # turn, not a person's line, not counted); prints what the session showed for it (masked)
  local mk="smp$RANDOM$RANDOM"
  idle; type_raw "!$1; echo $mk-end"
  wait_until "pane | grep -F '$mk-end' | grep -vqF 'echo'" 40
  pane | awk -v m="$mk-end" 'index($0, "echo " m) { buf=""; on=1; next } on && index($0, m) { on=0 } on { buf = buf $0 "\n" } END { printf "%s", buf }' | mask
}
typed_step() {  # typed_step <line> <regex the plugin's answer shows> [seconds] [model-ok]: a person's line the plugin
  # itself should answer (model-ok: its answer may come through a model turn, as the uninstall's does). 0 answered (on
  # screen, or in the plugin's hook message in the transcript); 2 it went to the model instead: the transcript recorded a
  # model message after it and no plugin answer came (the turn is then stopped with Esc, never while a hook runs);
  # 1 no answer in time. STEP_SAW: what the screen showed (masked)
  local end=$(( $(date +%s) + ${3:-30} )) before u0
  before="$(answer_count "$1" "$2")"
  u0="$(turn_of "$1" | sed -n 's/^users=//p')"; u0="${u0:-0}"
  idle; person "$1"; sleep 2
  while (( $(date +%s) < end )); do
    dialog
    if answer_seen "$1" "$2" "$before" "$u0"; then idle; STEP_SAW="$(after_typed "$1" 14)"; return 0; fi
    if [[ "${4:-}" != model-ok ]] && ! hook_running && model_turn "$1" "$u0"; then
      sleep 3
      if answer_seen "$1" "$2" "$before" "$u0"; then idle; STEP_SAW="$(after_typed "$1" 14)"; return 0; fi
      if ! hook_running; then
        hx tmux send-keys -t "$T" Escape; sleep 1; hook_running || hx tmux send-keys -t "$T" Escape
        idle; STEP_SAW="$(after_typed "$1" 10)"; say "\"$(mask <<<"$1")\" went to the model (a model message is in the transcript and no plugin answer; stopped with Esc)"; return 2
      fi
    fi
    sleep 1
  done
  STEP_SAW="$(after_typed "$1" 10)"
  return 1
}
type_raw() { hx tmux send-keys -t "$T" C-u; sleep 0.3; hx tmux send-keys -t "$T" C-u; sleep 0.3; hx tmux send-keys -t "$T" -l -- "$1"; sleep 0.7; hx tmux send-keys -t "$T" Enter; }
MEAS=0 LINES=0 T0="" PERMS=0
person() {  # person <line>: a line the person types; counted in the measured part of a row
  if ((MEAS)); then LINES=$((LINES + 1)); [[ -n "$T0" ]] || T0=$(date +%s); fi
  say "typed: $(mask <<<"$1")"
  type_raw "$1"
}
person_code() {  # person_code <code> [prefix]: the code typed (1.0.94 teaches it alone: "Then type just the code here"; the
  # both-forms row types "dds sync " or "datastash sync " first), pasted from a tmux buffer (never on a command line)
  local pre="${2:-}"
  if ((MEAS)); then LINES=$((LINES + 1)); [[ -n "$T0" ]] || T0=$(date +%s); fi
  say "typed: ${pre}<code>"
  hx tmux send-keys -t "$T" C-u; sleep 0.3; [[ -n "$pre" ]] && hx tmux send-keys -t "$T" -l -- "$pre"; sleep 0.3
  printf '%s' "$1" | hx tmux load-buffer -b "$RUN-code" -; hx tmux paste-buffer -d -b "$RUN-code" -t "$T"; sleep 0.7
  hx tmux send-keys -t "$T" Enter
}
measure() { MEAS=1 LINES=0 T0="" PERMS=0; }  # the measured part of the row starts here
idle() {
  local i quiet=0
  for ((i = 0; i < 300; i++)); do
    dialog
    if screen | grep -qE "esc to interrupt"; then quiet=0; else quiet=$((quiet + 1)); fi
    ((quiet >= 4)) && return 0
    sleep 1
  done
  return 1
}
dialog() {  # a permission dialog: Yes for the datastash connector's tools and the plugin's own datastash command (a
  # person's Yes, counted in PERMS); any other tool is refused (Esc) and noted
  screen | grep -qE "Do you want to proceed|❯ 1\. Yes" || return 0
  local box; box="$(screen | grep -v '^[[:space:]]*$' | tail -n 20)"
  if grep -qE "plugin:datastash:datastash - [a-z_]+|mcp__plugin_datastash_datastash__[a-z_]+" <<<"$box" && ! grep -qE "Bash command|Bash\(|Write\(|Edit\(" <<<"$box"; then
    hx tmux send-keys -t "$T" Enter; PERMS=$((PERMS + 1)); say "a datastash connector permission dialog: answered Yes"
  elif grep -qE "^[[:space:]│]*(datastash |printf '%s' '\{.*\| *datastash |[^ ]*/scripts/datastash )" <<<"$box"; then
    hx tmux send-keys -t "$T" Enter; PERMS=$((PERMS + 1)); say "a permission dialog for the plugin's own datastash command: answered Yes"
  else
    say "a permission dialog for another tool, refused:"; show_tail 10; hx tmux send-keys -t "$T" Escape; NOTES+=("refused a dialog for another tool")
  fi
  sleep 1
}
after_typed() {  # what the person saw from a typed line to the prompt box
  pane | awk -v t="$1" 'index($0, t) { buf=""; on=1 } on { buf = buf $0 "\n" } END { printf "%s", buf }' \
    | grep -v '^[[:space:]]*$' | grep -vE '^[─━ ]+$|for shortcuts|shift\+tab|^ *❯ *$' | head -n "${2:-25}" | mask | sed 's/^/    > /'
}

selftest_code() {  # the code the selftest door keeps for the lane's account (read once; never printed)
  python3 -I - "$SECRET_FILE" "$ACCOUNT" <<'PY'
import json, sys, time, urllib.request
sec = open(sys.argv[1]).read().strip()
for _ in range(60):
    r = urllib.request.Request("https://getdatastash.com/api/v1/selftest/email-code", data=b"{}", method="POST", headers={
        "content-type": "application/json", "x-datastash-selftest-secret": sec, "x-datastash-selftest-account": sys.argv[2]})
    try:
        with urllib.request.urlopen(r, timeout=20) as f:
            code = json.loads(f.read()).get("code")
    except Exception:  # noqa: BLE001  the door said no or did not answer: try again shortly
        code = None
    if isinstance(code, str) and code.isdigit():
        print(code)
        break
    time.sleep(0.5)
PY
}
note_signin() {  # one selftest sign-in that went through, in the shared hourly ledger
  mkdir -p "$(dirname "$SIGNIN_LEDGER")"
  ( flock 9; date +%s >> "$SIGNIN_LEDGER" ) 9>"$SIGNIN_LEDGER.lock"
}
pace_signin() {  # wait until fewer than SM_SIGNINS_PER_HOUR selftest sign-ins were made from this box in the last hour
  # (the server's cap is 20 an hour across all labels), then note one; "pace_signin wait": only wait, note nothing (the
  # account sign-ins note one with note_signin once the server made it: a refused try never uses up the cap).
  # 1 when none fits in SM_SIGNIN_WAIT_MIN (default 70)
  mkdir -p "$(dirname "$SIGNIN_LEDGER")"
  local i n cap="${SM_SIGNINS_PER_HOUR:-18}" tries=$(( ${SM_SIGNIN_WAIT_MIN:-70} * 12 )) note=1
  [[ "${1:-}" == wait ]] && note=0
  for ((i = 0; i < tries; i++)); do
    n="$( (flock 9; python3 -I -c 'import sys, time
n = time.time()
try:
    c = sum(1 for l in open(sys.argv[1]) if l.strip().isdigit() and n - int(l) < 3600)
except OSError:
    c = 0
if c < int(sys.argv[2]) and sys.argv[3] == "1":
    open(sys.argv[1], "a").write("%d\n" % n)
print(c)' "$SIGNIN_LEDGER" "$cap" "$note") 9>"$SIGNIN_LEDGER.lock")"
    ((n < cap)) && return 0
    ((i % 12 == 0)) && say "sign-in pace: $n selftest sign-ins from this box in the last hour (cap $cap of the server's 20); waiting"
    sleep 5
  done
  return 1
}
pace_codes() {  # wait until this box asked fewer than SM_CODES_PER_10MIN codes in the last 10 minutes, then note one
  # (and one selftest sign-in in the hourly ledger: an emailed code is counted as a sign-in, to be safe)
  pace_signin || return 1
  mkdir -p "$(dirname "$CODE_LEDGER")"
  local i n
  for ((i = 0; i < 400; i++)); do
    n="$( (flock 9; python3 -I -c 'import sys, time
n = time.time()
try:
    c = sum(1 for l in open(sys.argv[1]) if l.strip().isdigit() and n - int(l) < 600)
except OSError:
    c = 0
if c < int(sys.argv[2]):
    open(sys.argv[1], "a").write("%d\n" % n)
print(c)' "$CODE_LEDGER" "${SM_CODES_PER_10MIN:-16}") 9>"$CODE_LEDGER.lock")"
    ((n < ${SM_CODES_PER_10MIN:-16})) && return 0
    ((i % 12 == 0)) && say "code pace: $n codes asked from this box in the last 10 minutes; waiting"
    sleep 5
  done
  return 1
}

installed() {  # installed <HOME> version|path
  hx python3 -I -c 'import json,sys
try:
    d = json.load(open(sys.argv[1]))["plugins"]["datastash@datastash"]
except Exception:
    sys.exit(0)
e = d[-1] if isinstance(d, list) else d
print(e.get("version" if sys.argv[2] == "version" else "installPath", ""))' "$1/.claude/plugins/installed_plugins.json" "$2" 2>/dev/null
}
cf() { eval "echo \"\${CF_$1:-}\""; }  # cf <id>: that computer's datastash config folder (as its installed plugin names it)
hold_self_update() { hx mkdir -p "$(cf "$1")/state"; printf '{"checked_at": %s, "result": "current"}\n' "${2:-$(date +%s)}" | hx tee "$(cf "$1")/state/self-update.json" >/dev/null; }
trust_folder() {  # trust_folder <HOME> <dir> [nogit]: a folder Claude Code trusts, as a person's first "Yes" does
  hx mkdir -p "$2"; [[ "${3:-}" == nogit ]] || hx git -C "$2" init -q
  hx python3 -I -c 'import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    d = {"hasCompletedOnboarding": True, "theme": "dark"}
d.setdefault("projects", {})[sys.argv[2]] = {"hasTrustDialogAccepted": True}
json.dump(d, open(sys.argv[1], "w"))' "$1/.claude.json" "$2"
}
make_computer() {  # make_computer <id> <user> <device name> [catalog]: a fresh HOME, the plugin installed (not a typed
  # line: Claude Code's own "claude plugin" commands, before the measured part)
  local id="$1" h="$WORK/$1/home" cat="${4:-$TARGET_CATALOG}"
  mkdir -p "$h/.claude"
  printf '{"hasCompletedOnboarding": true, "theme": "dark", "projects": {}}\n' > "$h/.claude.json"
  printf '{"permissions": {"allow": ["mcp__plugin_datastash_datastash"]}}\n' > "$h/.claude/settings.json"
  local E=(env -i PATH="$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin" HOME="$h")
  "${E[@]}" "$CLAUDE_BIN" plugin marketplace add "$cat" >/dev/null 2>&1 \
    && "${E[@]}" "$CLAUDE_BIN" plugin install datastash@datastash --scope user >/dev/null 2>&1 \
    || { say "$id: the plugin did not install from ${cat/$WORK/<run>}"; return 1; }
  eval "H_$id='$h' U_$id='$2' C_$id='$3'"
  eval "CF_$id='$(dspy "$id" "$h" 'm.CONF' | tail -n 1)'"
  [[ -n "$(cf "$id")" ]] || { say "$id: the plugin does not name its config folder"; return 1; }
  say "$id: fresh HOME, user $2, computer \"$3\", plugin $(installed "$h" version)"
}
start() {  # start <id> <folder>: a fresh interactive session there
  local id="$1" d="$2" h u c
  eval "h=\$H_$id u=\$U_$id c=\$C_$id"
  N=$((N + 1)); T="$RUN-$N"; CUR_H="$h"
  if [[ "$LANE" == m ]]; then
    hx tmux new-session -d -s "$T" -x 200 -y 50 -c "$d" "env HOME='$h' DATASTASH_DEVICE_NAME='$c' TERM=xterm-256color CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 ENABLE_CLAUDEAI_MCP_SERVERS=false claude --permission-mode default ${E2E_MODEL:+--model '$E2E_MODEL'}"
  else
    tmux new-session -d -s "$T" -x 200 -y 50 -c "$d" \
      "env -i PATH='$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin' HOME='$h' USER='$u' LOGNAME='$u' DATASTASH_DEVICE_NAME='$c' TERM=xterm-256color LANG=C.UTF-8 ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 E2E_CLAUDE_ENV_FILE='$CLAUDE_ENV' '$WORK/launch.sh' '$CLAUDE_BIN' --permission-mode default ${E2E_MODEL:+--model '$E2E_MODEL'}"
  fi
  START_AT=$(date +%s)
  wait_until 'screen | grep -qE "for shortcuts|shift\+tab"' 60 || { say "$id: session $N did not start"; show_tail; return 1; }
  sleep 10
}
stop() { type_raw "/exit"; local i; for ((i = 0; i < 15; i++)); do hx tmux has-session -t "$T" 2>/dev/null || return 0; sleep 1; done; hx tmux kill-session -t "$T" 2>/dev/null; }
kill_session() {  # the session dies (a crash, a closed terminal, a restart): the session and every process of that HOME
  local h; eval "h=\$H_$1"
  hx tmux kill-session -t "$T" 2>/dev/null; sleep 1
  [[ "$LANE" != m ]] && { pkill -f "$h/" 2>/dev/null; sleep 1; pkill -9 -f "$h/" 2>/dev/null; }
  return 0
}
dsx() {  # dsx <id> <folder> ARGS...: the installed plugin's datastash command in that folder, as its session runs it
  local id="$1" d="$2" h u c; shift 2
  eval "h=\$H_$id u=\$U_$id c=\$C_$id"
  local p; p="$(installed "$h" path)"
  [[ -n "$p" ]] || { echo "the plugin is not installed on $id"; return 1; }
  if [[ "$LANE" == m ]]; then
    hx bash -c "cd $(printf '%q' "$d") && DATASTASH_DEVICE_NAME=$(printf '%q' "$c") CLAUDE_PROJECT_DIR=$(printf '%q' "$d") python3 $(printf '%q' "$p/scripts/datastash") $(printf '%q ' "$@")"
  else
    (cd "$d" && env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$h" USER="$u" LOGNAME="$u" DATASTASH_DEVICE_NAME="$c" CLAUDE_PROJECT_DIR="$d" python3 "$p/scripts/datastash" "$@")
  fi
}
dspy() {  # dspy <id> <folder> <python expression over m>: a value from that computer's installed plugin, in that folder
  local id="$1" d="$2" h u c; eval "h=\${H_$id:-} u=\${U_$id:-x} c=\${C_$id:-x}"
  [[ -n "$h" ]] || h="$d"
  local p; p="$(installed "$h" path)"
  [[ -n "$p" ]] || return 1
  local code='import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("dsm", sys.argv[1])
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("dsm", loader))
loader.exec_module(m)
print(eval(sys.argv[2]))'
  if [[ "$LANE" == m ]]; then
    hx bash -c "cd $(printf '%q' "$d") && DATASTASH_DEVICE_NAME=$(printf '%q' "$c") CLAUDE_PROJECT_DIR=$(printf '%q' "$d") python3 -I -c $(printf '%q' "$code") $(printf '%q' "$p/scripts/datastash") $(printf '%q' "$3")" 2>/dev/null
  else
    (cd "$d" && env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$h" USER="$u" LOGNAME="$u" DATASTASH_DEVICE_NAME="$c" CLAUDE_PROJECT_DIR="$d" \
      python3 -I -c "$code" "$p/scripts/datastash" "$3" 2>/dev/null)
  fi
}
signed_in() { fexists "$(cf "$1")/login.email.json"; }
account_names() {  # the names on the account's agent list, read with that computer's own login; nothing when unreadable
  dspy "$1" "$2" 'm.json.dumps(sorted(a["name"] for a in m._login_list()["agents"]))' | tail -n 1 | grep -E '^\['
}
computers_named() {  # computers_named <id> <folder> <device name>: how many of the account's computers signed in now
  # carry that computer name (or that name plus " (2)" ...), read with that computer's own login
  dspy "$1" "$2" "sum(1 for c in m.api_json('GET', m.COMPUTERS_PATH, m.login_token(), timeout=20).get('computers', []) if str(c.get('name','')).split(' (')[0] == '$3' and c.get('state') != 'signed out')" | tail -n 1 | grep -E '^[0-9]+$'
}

# ---------------------------------------------------------------- the sign-in (as a tester signs in today)
BLOCKED=0 SIGNIN_SAW=""
signin() {  # signin <id> <label> [first line] [code prefix]: the two typed lines the plugin teaches (1.0.94): "dds sync
  # <email>", then the code alone (from the selftest door), or in the form the plugin's own line asks for (an older
  # release: "datastash sync CODE"). 0 signed in; 1 failed; 3 no code came (the door had none)
  local id="$1" tag="$2" first="${3:-dds sync $EMAIL}" pre="${4:-}" code
  idle
  pace_codes || { NOTES+=("$tag: no code slot in 30 minutes (the code pace)"); return 1; }
  person "$first"
  if ! wait_until 'pane | grep -qF "Check your email for a 6-digit code"' 120; then
    say "$tag: no check-your-email line"; show_tail; SIGNIN_SAW="$(pane)"; return 1
  fi
  if [[ -z "$pre" ]]; then  # the code in the form this plugin's own line asks for (1.0.93: type "datastash sync CODE")
    if flat | grep -qE 'type "datastash sync CODE"'; then pre="datastash sync "
    elif flat | grep -qE 'type "dds sync CODE"'; then pre="dds sync "; fi
  fi
  code="$(selftest_code)"
  [[ -n "$code" ]] || { say "$tag: the selftest door gave no code"; SIGNIN_SAW="$(pane)"; return 3; }
  idle
  person_code "$code" "$pre"; code=""
  if ! wait_dlg "signed_in $id" 120; then
    say "$tag: not signed in after the code"; show_tail; SIGNIN_SAW="$(pane)"; return 1
  fi
  SIGNED="$SIGNED $id"
  wait_until 'flat | grep -qE "Signed in\. Nothing more to do|datastash: Done\."' 60
  idle; sleep 2
  if pane | grep -qiE "blocked by hook"; then BLOCKED=1; say "$tag: the sign-in's result is shown under \"operation blocked by hook\" (state 1)"; fi
  say "$tag: what the person sees after the code:"; show_tail 12
  return 0
}

# ---------------------------------------------------------------- the working check (the folder's OWN agent key)
W_NAME="" W_WB="" W_WHY="" W_AT="" W_LABEL=""
agent_info() {  # agent_info <id> <folder>: "name<TAB>workbook<TAB>label" of the agent that folder's datastash command acts
  # as. Up to 1.0.94 the plugin's own folder record (agent_for); a plugin without it (the new model, XLI-538) is asked
  # with its "whoami --json" command (name or agent_id, workbook_id, label). The label is the name where there is none.
  { dspy "$1" "$2" 'm.json.dumps((m.agent_for(m.os.path.realpath(m.os.environ["CLAUDE_PROJECT_DIR"])) if hasattr(m, "agent_for") else {"none": 1}) or {})' | tail -n 1
    dspy "$1" "$2" 'hasattr(m, "agent_for")' | tail -n 1 | grep -qx True || dsx "$1" "$2" whoami --json 2>/dev/null | grep -E '^\{' | tail -n 1
  } | python3 -I -c 'import json,sys
for line in sys.stdin.read().splitlines()[::-1]:
    try:
        a = json.loads(line or "{}")
    except ValueError:
        continue
    n = a.get("name") or a.get("agent_id")
    if n and a.get("workbook_id"):
        print(n + "\t" + a["workbook_id"] + "\t" + str(a.get("label") or n))
        break'
}
inbox_texts() {  # inbox_texts <id> <folder> <workbook>: every message in that folder's agent inbox (own key): id<TAB>text
  dsx "$1" "$2" api GET "/api/v1/agent/inbox?workbook_id=$3&limit=100" 2>&1 | python3 -I -c 'import json,re,sys
t = sys.stdin.read()
m = re.search(r"^\{.*\}\s*$", t, re.M | re.S)
try:
    d = json.loads(m.group(0)) if m else {}
except ValueError:
    d = {}
for x in d.get("messages") or []:
    print(str(x.get("id", x.get("message_id", ""))) + "\t" + " ".join(str(x.get(k, "")) for k in ("subject", "message", "text", "body")).replace("\n", " "))
if not d:
    print("ERR\t" + " ".join(t.split())[:300])'
}
send_to() {  # send_to <id> <folder> <workbook> <to agent> <text> [reply_to]: a message, with that folder's own key
  local body
  body="$(python3 -I -c 'import json,sys; b={"workbook_id": sys.argv[1], "to": sys.argv[2], "subject": "setup matrix", "message": sys.argv[3]}
if sys.argv[4]: b["reply_to"] = sys.argv[4]
print(json.dumps(b))' "$3" "$4" "$5" "${6:-}")"
  dsx "$1" "$2" api POST /api/v1/agent/inbox - <<<"$body" 2>&1
}
sent_ok() { grep -qiE '"(ok|sent|id|message_id)"[[:space:]]*:' <<<"$1" && ! grep -qiE '"error"' <<<"$1"; }
works_once() {  # works_once <id> <folder>: the folder's agent sends itself a marked message with its own key, reads it
  # from its own inbox, answers it and sets its status. 0 when all of it worked (W_NAME, W_WB set); else W_WHY says what.
  local id="$1" d="$2" info mk out mid st
  W_NAME="" W_WB="" W_LABEL=""
  info="$(agent_info "$id" "$d")"
  if [[ -z "$info" ]]; then W_WHY="no agent: $(dsx "$id" "$d" api GET /api/v1/agent/status 2>&1 | tail -n 2 | tr -s ' \n' ' ' | cut -c1-240)"; return 1; fi
  IFS=$'\t' read -r W_NAME W_WB W_LABEL <<<"$info"
  mk="smk-$RS-$RANDOM$RANDOM"
  out="$(send_to "$id" "$d" "$W_WB" "$W_NAME" "probe $mk")"
  sent_ok "$out" || { W_WHY="send refused: $(tr -s ' \n' ' ' <<<"$out" | cut -c1-240)"; return 1; }
  sleep 1
  out="$(inbox_texts "$id" "$d" "$W_WB")"
  mid="$(grep -F "probe $mk" <<<"$out" | head -n 1 | cut -f1)"
  if [[ -z "$mid" ]]; then W_WHY="its own inbox does not show the message: $(grep '^ERR' <<<"$out" | cut -c1-240)"; return 1; fi
  out="$(send_to "$id" "$d" "$W_WB" "$W_NAME" "answer $mk" "$mid")"
  sent_ok "$out" || { W_WHY="answer refused: $(tr -s ' \n' ' ' <<<"$out" | cut -c1-240)"; return 1; }
  st="$(printf '{"doing": "setup matrix %s"}' "$mk" | dsx "$id" "$d" status-set - 2>&1)"
  [[ $? -eq 0 ]] || { W_WHY="status refused: $(tr -s ' \n' ' ' <<<"$st" | cut -c1-240)"; return 1; }
  W_WHY=""
  return 0
}
works() {  # works <id> <folder> <seconds>: works_once until it works or the time is up; W_AT = when it first worked
  local end=$(( $(date +%s) + $3 ))
  W_AT=""
  while :; do
    if works_once "$1" "$2"; then W_AT=$(date +%s); say "working agent \"$W_NAME\" in ${2/$WORK/<run>} (own key: inbox read, answer, status)"; return 0; fi
    (( $(date +%s) >= end )) && break
    sleep 3
  done
  say "no working agent in ${2/$WORK/<run>}: $(mask <<<"$W_WHY")"
  return 1
}
BASE=""
base_ready() {  # the lane's signed-in computer, for rows whose setup is "a signed-in computer" (its sign-in is setup,
  # never measured): row a's computer when it signed in, else one made and signed in here (one code). Each row uses
  # its own new folders on it.
  [[ -n "$BASE" ]] && signed_in "$BASE" && return 0
  make_computer bs "sm-bs" "sm-$RS-bs" || return 1
  local d="$H_bs/code/base-$RS" m=$MEAS rc
  trust_folder "$H_bs" "$d"; start bs "$d" || return 1
  MEAS=0; signin bs "the lane's signed-in computer (setup)"; rc=$?; MEAS=$m
  stop; ((rc == 0)) || return 1
  BASE=bs
}
bh() { eval "echo \"\$H_$BASE\""; }  # the base computer's HOME
removed() { printf '%s\n' "$*" | mask >> "$RESULTS/removed-$LANE.txt"; say "removed: $(mask <<<"$*")"; }  # what the run removed
same_agent() { [[ -n "$1" && "$1" == "$3" && "$2" == "$4" ]]; }  # same_agent NAME1 WB1 NAME2 WB2
git_repo() {  # git_repo <dir>: a git repo with one commit (a worktree needs one)
  hx mkdir -p "$1"; hx git -C "$1" init -q
  hx env GIT_AUTHOR_NAME=sm GIT_AUTHOR_EMAIL=sm@example.com GIT_COMMITTER_NAME=sm GIT_COMMITTER_EMAIL=sm@example.com git -C "$1" commit -q --allow-empty -m start
}
secs() { [[ -n "$W_AT" && -n "$1" ]] && echo $(( W_AT - $1 )) || echo "-"; }
web_page() {  # web_page: the datastash web page the screen sends the person to, or nothing
  pane | grep -oE "https?://(www\.)?getdatastash\.com/[A-Za-z0-9/_.-]*" | grep -vE "getdatastash\.com/?$" | head -n 1 | sed 's/[.]$//'
}

# ---------------------------------------------------------------- one row's verdict
result() {  # result ROW RESULT LINES SECONDS STATE NOTE: one line in the run's results
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" "$5" "$(tr '\t\n' '  ' <<<"$6")" | mask > "$RESULTS/$1.tsv"
  say "ROW $1: $2 (typed lines $3, seconds $4${5:+, state $5}) $(mask <<<"$6")"
}
REASONS=() STATES=() NOTES=()
bad() { REASONS+=("$1"); [[ -n "${2:-}" ]] && STATES+=("$2"); say "FAIL check: $(mask <<<"$1")${2:+ (state $2)}"; }
verdict() {  # verdict ROW LINES SECONDS: PASS when no check failed, else FAIL with every state and reason
  local st note
  st="$(printf '%s\n' "${STATES[@]}" | awk 'NF && !s[$0]++' | paste -sd, -)"
  note="$( ((${#REASONS[@]})) && printf '%s; ' "${REASONS[@]}")$( ((${#NOTES[@]})) && printf '%s; ' "${NOTES[@]}")"
  ((PERMS)) && note="$note$PERMS permission answer(s); "
  if ((${#REASONS[@]})); then result "$1" FAIL "$2" "$3" "${st:-?}" "${note%; }"
  else result "$1" PASS "$2" "$3" "" "${note%; }"; fi
}
state_of() { "${SMPY[@]}" classify "$1"; }  # stdin: what the row saw
run_row() {
  local r="$1" s
  REASONS=() STATES=() NOTES=() MEAS=0 LINES=0 T0="" PERMS=0 BLOCKED=0 W_AT="" SIGNIN_SAW=""
  say "===== row $r"
  if declare -F "row_${r//-/_}" >/dev/null; then "row_${r//-/_}" || true; else result "$r" FAIL - - "?" "no such row"; fi
  [[ -e "$RESULTS/$r.tsv" ]] || result "$r" FAIL "$LINES" - "?" "the row stopped early: ${REASONS[*]:-see the lane log}"
  for s in $(hx tmux ls -F '#{session_name}' 2>/dev/null | grep "^$RUN-"); do hx tmux kill-session -t "$s" 2>/dev/null; done
}
check_target() {  # check_target <lines wanted> <seconds wanted> <seconds or -> <state>: the row's own targets
  ((LINES > $1)) && bad "$LINES typed lines (target $1)" "${4:-}"
  if [[ "$3" == "-" ]]; then :; elif (($3 > $2)); then bad "$3 s to a working agent (target $2 s)" "${4:-}"; fi
  ((BLOCKED)) && bad "the sign-in's success shows under \"operation blocked by hook\"" 1
  local w; w="$(web_page)"; [[ -n "$w" ]] && bad "the screen sends the person to a web page: ${w#https://}" 29
  return 0
}

# ================================================================ the rows (card XLI-529 a to r, plus s)
st() { "${SMPY[@]}" state "$1"; }  # st ROW: the row's own research section 4 state
row_new_computer() {  # a. a fresh Linux user, a repo folder; measured: the two typed sign-in lines to a working agent
  local d
  make_computer nc "sm-nc" "sm-$RS-nc" || { bad "the plugin did not install"; verdict new-computer - -; return; }
  d="$H_nc/code/app-$RS"; trust_folder "$H_nc" "$d"
  start nc "$d" || { bad "no session"; verdict new-computer - -; return; }
  measure
  if ! signin nc "new-computer"; then bad "the sign-in did not finish" "$(state_of 28 <<<"$SIGNIN_SAW")"; verdict new-computer "$LINES" -; stop; return; fi
  works nc "$d" 120 || bad "no working agent: $W_WHY" "$(state_of 16 <<<"$(pane)$W_WHY")"
  check_target 2 30 "$(secs "$T0")" 16
  stop; BASE=nc  # the lane's signed-in computer from here on
  verdict new-computer "$LINES" "$(secs "$T0")"
}

zero_line_agent() {  # zero_line_agent <id> <folder> <state> <label>: a session there; a working agent with no typed line,
  # else the person's one repair line ("dds install", counted) and one more look. Seconds from the session start.
  start "$1" "$2" || { bad "$4: no session"; return 1; }
  T0=$START_AT
  works "$1" "$2" 45 && return 0
  say "$4: no agent at the first start: the person's repair line"
  typed_step "dds install" "datastash|agent" 30 >/dev/null; say "$4: what the person sees:"; printf '%s\n' "$STEP_SAW"
  works "$1" "$2" 60 && return 0
  bad "$4: no working agent: $W_WHY" "$(state_of "$3" <<<"$(pane)$W_WHY")"
  return 1
}

row_home_folder() {  # c. a signed-in computer; a session in its home folder: 0 lines, an agent labelled with the user name
  local h u
  base_ready || { bad "setup: no signed-in computer for the lane"; verdict home-folder - -; return; }
  h="$(bh)"; eval "u=\$U_$BASE"; trust_folder "$h" "$h" nogit
  measure
  zero_line_agent "$BASE" "$h" 4 "home folder"
  if [[ -n "$W_NAME" ]]; then
    [[ "$W_LABEL" == *"$u"* ]] || bad "the home folder's agent is labelled \"$W_LABEL\", not with the OS user name \"$u\"" 4
  fi
  check_target 0 30 "$(secs "$T0")" 4
  stop; verdict home-folder "$LINES" "$(secs "$T0")"
}

row_main_view() {  # d. in one folder: session 1 types "dds main" (it is the main); session 2 in that folder is the folder's
  # working agent (0 lines); and the earlier "~/datastash main" folder, when there is one, is an ordinary agent folder too
  local h d m s1 out
  base_ready || { bad "setup: no signed-in computer for the lane"; verdict main-view - -; return; }
  h="$(bh)"; d="$h/code/mv-$RS"; m="$h/datastash main"; trust_folder "$h" "$d"
  start "$BASE" "$d" || { bad "no session"; verdict main-view - -; return; }
  measure
  typed_step "dds main" "[Mm]ain" 40; case $? in
    0) out="$(probe "datastash main")"
       grep -qE "datastash main: yes" <<<"$out" || bad "the session that typed dds main is not the main: $(grep -m1 'datastash main:' <<<"$out")" 6 ;;
    2) bad "dds main is not a datastash line (it went to the model)" 6 ;;
    *) bad "dds main got no answer: $(tail -n 3 <<<"$STEP_SAW" | tr -s ' \n' ' ')" 6 ;;
  esac
  LINES=0; s1="$T"  # dds main is the person's choice, not a setup line: the measured part is the second session
  zero_line_agent "$BASE" "$d" 6 "a second session in the main's folder"
  if [[ -n "$W_NAME" ]]; then out="$(probe "datastash main")"; grep -qE "datastash main: yes" <<<"$out" && bad "the second session in that folder is the main too" 6; fi
  check_target 0 30 "$(secs "$T0")" 6
  stop; T="$s1"; stop
  if fexists "$m"; then
    trust_folder "$h" "$m" nogit
    zero_line_agent "$BASE" "$m" 6 "the earlier \"datastash main\" folder" || true
    stop
  fi
  verdict main-view "$LINES" "$(secs "$T0")"
}

row_many_sessions() {  # e. two sessions in one folder: one agent; a message to it wakes exactly one session; the
  # bystander agent of another folder never sees it
  local h d b nb wb na wa mk s1 s2 w1=0 w2=0 end n_before i_b i_a
  base_ready || { bad "setup: no signed-in computer for the lane"; verdict many-sessions - -; return; }
  h="$(bh)"; d="$h/code/ms-$RS"; b="$h/code/msb-$RS"; trust_folder "$h" "$d"; trust_folder "$h" "$b"
  start "$BASE" "$b" || { bad "no bystander session"; verdict many-sessions - -; return; }
  works "$BASE" "$b" 90 && { nb="$W_NAME" wb="$W_WB"; } || NOTES+=("the bystander folder got no agent: $W_WHY")
  stop
  n_before="$(account_names "$BASE" "$b")"
  measure
  start "$BASE" "$d" || { bad "no first session"; verdict many-sessions - -; return; }
  T0=$START_AT; s1="$T"
  start "$BASE" "$d" || { bad "no second session"; verdict many-sessions - -; return; }
  s2="$T"
  if ! works "$BASE" "$d" 60; then bad "the folder has no working agent: $W_WHY" "$(state_of 23 <<<"$W_WHY")"; T=$s2; stop; T=$s1; stop; verdict many-sessions 0 -; return; fi
  na="$W_NAME" wa="$W_WB"
  local nn; nn="$(account_names "$BASE" "$d")"
  if [[ -n "$nn" && -n "$n_before" ]]; then
    local added; added="$(python3 -I -c 'import json,sys; a=set(json.loads(sys.argv[1])); b=set(json.loads(sys.argv[2])); print(len(b-a))' "$n_before" "$nn" 2>/dev/null)"
    [[ "$added" == 1 ]] || bad "two sessions in one folder made $added agents (target one)" 23
  fi
  for T in "$s1" "$s2"; do idle >/dev/null; done
  mk="smw-$RS-$RANDOM"
  if [[ -n "$nb" ]]; then send_to "$BASE" "$b" "$wb" "$na" "wake $mk" >/dev/null; else send_to "$BASE" "$d" "$wa" "$na" "wake $mk" >/dev/null; fi
  say "a message to \"$na\": which of its two sessions wakes (90 s)"
  end=$(( $(date +%s) + 90 ))
  while (( $(date +%s) < end )); do
    T="$s1"; dialog; { busy || pane | grep -qF "$mk"; } && w1=1
    T="$s2"; dialog; { busy || pane | grep -qF "$mk"; } && w2=1
    sleep 1
  done
  say "woke: session 1 $w1, session 2 $w2"
  ((w1 + w2 == 1)) || bad "the message woke $((w1 + w2)) of the folder's two sessions (target exactly one)" 23
  inbox_texts "$BASE" "$d" "$wa" | grep -qF "$mk" || bad "the folder agent's own inbox does not show the message" 23
  if [[ -n "$nb" ]]; then
    i_b="$(inbox_texts "$BASE" "$b" "$wb")"; grep -qF "wake $mk" <<<"$i_b" && bad "the bystander agent reads the message as its own" 8
    same_agent "$na" "$wa" "$nb" "$wb" && bad "the folder and the bystander folder act as the same agent" 23
  fi
  T="$s2"; stop; T="$s1"; stop
  verdict many-sessions "$LINES" "$(secs "$T0")"
}

row_subfolders_worktrees() {  # f. a git subfolder and a worktree act as the repo root's agent; a non-git subfolder of a
  # non-git folder is its own agent; 0 lines
  local h r sub wt n ns nr wr nx wx s=0
  base_ready || { bad "setup: no signed-in computer for the lane"; verdict subfolders-worktrees - -; return; }
  h="$(bh)"; r="$h/code/repo-$RS"; sub="$r/pkg/sub"; wt="$h/code/repo-$RS-wt"; n="$h/code/plain-$RS"; ns="$n/inner"
  git_repo "$r"; hx mkdir -p "$sub"; hx git -C "$r" worktree add -q "$wt" 2>/dev/null || hx git -C "$r" worktree add -q -b "wt-$RS" "$wt"
  for x in "$r" "$sub" "$wt"; do trust_folder "$h" "$x" nogit; done
  trust_folder "$h" "$n" nogit; trust_folder "$h" "$ns" nogit
  measure
  zero_line_agent "$BASE" "$r" 23 "repo root" || { stop; verdict subfolders-worktrees "$LINES" -; return; }
  nr="$W_NAME" wr="$W_WB"; s=$(secs "$T0"); stop
  for x in "$sub" "$wt"; do
    if zero_line_agent "$BASE" "$x" 23 "${x/$h/~}"; then
      same_agent "$W_NAME" "$W_WB" "$nr" "$wr" || bad "${x/$h\/code\//} acts as \"$W_LABEL\", not the repo root's agent \"$nr\"" 23
      (( $(secs "$T0") > s )) && s=$(secs "$T0")
    fi
    stop
  done
  if zero_line_agent "$BASE" "$n" 23 "a plain folder"; then
    nx="$W_NAME" wx="$W_WB"; stop
    if zero_line_agent "$BASE" "$ns" 23 "its non-git subfolder"; then
      same_agent "$W_NAME" "$W_WB" "$nx" "$wx" && bad "the non-git subfolder acts as its parent's agent \"$nx\" (target: its own)" 23
      (( $(secs "$T0") > s )) && s=$(secs "$T0")
    fi
  fi
  ((s > 30)) && bad "$s s to a working agent (target 30)" 23
  check_target 0 30 - 23
  stop; verdict subfolders-worktrees "$LINES" "$s"
}

row_private_agent() {  # m. the typed private line sets the flag; the agent works; another agent cannot see it
  local h d o no wo np wp out
  base_ready || { bad "setup: no signed-in computer for the lane"; verdict private-agent - -; return; }
  h="$(bh)"; d="$h/code/pv-$RS"; o="$h/code/pvo-$RS"; trust_folder "$h" "$d"; trust_folder "$h" "$o"
  start "$BASE" "$o" || { bad "no session"; verdict private-agent - -; return; }
  works "$BASE" "$o" 90 && { no="$W_NAME" wo="$W_WB"; } || NOTES+=("the other folder got no agent: $W_WHY")
  stop
  start "$BASE" "$d" || { bad "no session"; verdict private-agent - -; return; }
  works "$BASE" "$d" 90 || { bad "setup: no working agent: $W_WHY" "$(st private-agent)"; stop; verdict private-agent - -; return; }
  np="$W_NAME" wp="$W_WB"
  measure
  typed_step "make $W_LABEL private" "[Pp]rivate" 40; case $? in
    0) : ;; 2) bad "the private line is not a datastash line (it went to the model)" 27 ;; *) bad "the private line got no answer" 27 ;;
  esac
  printf '%s\n' "$STEP_SAW"
  works "$BASE" "$d" 60 || bad "the private agent does not work: $W_WHY" "$(state_of 27 <<<"$W_WHY")"
  if [[ -n "$no" ]]; then
    out="$(dsx "$BASE" "$o" status 2>&1 | mask)"
    grep -qF "$np" <<<"$out" && bad "another agent still sees the private agent \"$np\" in its status list" 27
  else bad "no other agent to look from" 27; fi
  check_target 1 30 - 27
  stop; verdict private-agent "$LINES" "$(secs "$T0")"
}

row_rename() {  # n. a folder rename: a new agent, the old one shows idle; dds name NEW: only the label changes
  local h d d2 n0 w0 n1 w1 names nl="rn-new-$RS"
  base_ready || { bad "setup: no signed-in computer for the lane"; verdict rename - -; return; }
  h="$(bh)"; d="$h/code/rn-$RS"; d2="$h/code/rn2-$RS"; trust_folder "$h" "$d"
  start "$BASE" "$d" || { bad "no session"; verdict rename - -; return; }
  works "$BASE" "$d" 90 || { bad "setup: no working agent: $W_WHY" 26; stop; verdict rename - -; return; }
  n0="$W_NAME" w0="$W_WB"; stop
  hx mv "$d" "$d2"; trust_folder "$h" "$d2" nogit
  measure
  zero_line_agent "$BASE" "$d2" 22 "the renamed folder" || { stop; verdict rename "$LINES" -; return; }
  n1="$W_NAME" w1="$W_WB"
  same_agent "$n1" "$w1" "$n0" "$w0" && bad "the renamed folder still acts as the old agent \"$n0\" (target: a new agent)" 22
  [[ "$W_LABEL" =~ -[0-9]+$ ]] && bad "the new agent's label \"$W_LABEL\" has a number added" 26
  names="$(account_names "$BASE" "$d2")"
  [[ -n "$names" ]] && ! grep -qF "\"$n0\"" <<<"$names" && bad "the old agent \"$n0\" is gone from the account (target: it shows idle)" 22
  typed_step "dds name $nl" "$nl" 40; case $? in
    0) works "$BASE" "$d2" 60 || bad "no working agent after dds name: $W_WHY" 26
       [[ "$W_LABEL" == *"$nl"* ]] || bad "the label is \"$W_LABEL\" after dds name $nl" 26
       [[ "$W_WB" == "$w1" ]] || bad "dds name changed more than the label (another workbook)" 26 ;;
    2) bad "dds name NEW is not a datastash line (it went to the model)" 26 ;;
    *) bad "dds name NEW got no answer" 26 ;;
  esac
  check_target 1 30 "$(secs "$T0")" 26
  stop; verdict rename "$LINES" "$(secs "$T0")"
}

row_connector_and_command() {  # o. the connector in a folder's session acts as that folder's agent (the command's): it reads
  # that agent's inbox and never another agent's
  local h d b nb wb na wa m1 m2 ask
  base_ready || { bad "setup: no signed-in computer for the lane"; verdict connector-and-command - -; return; }
  h="$(bh)"; d="$h/code/cc-$RS"; b="$h/code/ccb-$RS"; trust_folder "$h" "$d"; trust_folder "$h" "$b"
  start "$BASE" "$b" || { bad "no session"; verdict connector-and-command - -; return; }
  works "$BASE" "$b" 90 && { nb="$W_NAME" wb="$W_WB"; } || NOTES+=("the bystander folder got no agent: $W_WHY")
  stop
  start "$BASE" "$d" || { bad "no session"; verdict connector-and-command - -; return; }
  works "$BASE" "$d" 90 || { bad "setup: the command has no working agent: $W_WHY" 8; stop; verdict connector-and-command - -; return; }
  na="$W_NAME" wa="$W_WB" m1="smc-own-$RS-$RANDOM" m2="smc-by-$RS-$RANDOM"
  send_to "$BASE" "$d" "$wa" "$na" "note $m1" >/dev/null
  [[ -n "$nb" ]] && send_to "$BASE" "$b" "$wb" "$nb" "note $m2" >/dev/null
  measure
  ask="Use the datastash connector (its MCP tools, not the shell) to read this folder agent's own datastash inbox, then print every message text in it word for word."
  say "typed (the person's ordinary ask, not a setup line): $ask"; type_raw "$ask"; sleep 5; idle; idle; sleep 2
  say "what the person sees:"; after_typed "Use the datastash connector" 24
  pane | grep -qF "$m1" || bad "the connector did not read this folder agent's inbox (the command's agent \"$na\")" 8
  [[ -n "$nb" ]] && pane | grep -qF "$m2" && bad "the connector read another agent's inbox" 8
  stop; verdict connector-and-command "$LINES" -
}

row_reinstall() {  # h. the plugin removed and added again (Claude Code's own commands): 0 lines; the same credential, the same
  # agents, the inbox intact
  local h d n0 w0 mk c0 c1 E
  base_ready || { bad "setup: no signed-in computer for the lane"; verdict reinstall - -; return; }
  h="$(bh)"; d="$h/code/ri-$RS"; trust_folder "$h" "$d"
  start "$BASE" "$d" || { bad "no session"; verdict reinstall - -; return; }
  works "$BASE" "$d" 90 || { bad "setup: no working agent: $W_WHY" 5; stop; verdict reinstall - -; return; }
  n0="$W_NAME" w0="$W_WB" mk="smr-$RS-$RANDOM"; send_to "$BASE" "$d" "$w0" "$n0" "kept $mk" >/dev/null; stop
  c0="$(hx sha256sum "$(cf "$BASE")/login.email.json" 2>/dev/null | cut -c1-16)"
  E=(env -i PATH="$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin" HOME="$h")
  "${E[@]}" "$CLAUDE_BIN" plugin uninstall datastash@datastash >/dev/null 2>&1
  [[ -z "$(installed "$h" version)" ]] || NOTES+=("the plugin uninstall left it installed")
  "${E[@]}" "$CLAUDE_BIN" plugin install datastash@datastash --scope user >/dev/null 2>&1
  [[ -n "$(installed "$h" version)" ]] || { bad "the plugin did not install again"; verdict reinstall - -; return; }
  say "the plugin removed and added again: $(installed "$h" version)"
  measure
  zero_line_agent "$BASE" "$d" 5 "after the reinstall" || { stop; check_target 0 30 - 5; verdict reinstall "$LINES" -; return; }
  same_agent "$W_NAME" "$W_WB" "$n0" "$w0" || bad "the folder now acts as \"$W_LABEL\", not \"$n0\"" 5
  inbox_texts "$BASE" "$d" "$W_WB" | grep -qF "$mk" || bad "the message from before the reinstall is not in the inbox" 5
  c1="$(hx sha256sum "$(cf "$BASE")/login.email.json" 2>/dev/null | cut -c1-16)"
  [[ -n "$c0" && "$c0" == "$c1" ]] || bad "the computer's sign-in record changed (another credential)" 5
  check_target 0 30 "$(secs "$T0")" 5
  stop; verdict reinstall "$LINES" "$(secs "$T0")"
}

row_second_computer_same_folder() {  # b. two computers (two HOMEs, two sign-ins), the same OS user and folder name
  local f="work-$RS" da db na nb la_ lb_ sa sb la lb s wa wb
  make_computer ca "smdev" "sm-$RS-laptop" || { bad "the plugin did not install"; verdict second-computer-same-folder - -; return; }
  make_computer cb "smdev" "sm-$RS-desktop" || { bad "the plugin did not install"; verdict second-computer-same-folder - -; return; }
  da="$H_ca/code/$f"; db="$H_cb/code/$f"; trust_folder "$H_ca" "$da"; trust_folder "$H_cb" "$db"
  start ca "$da" || { bad "no session on computer A"; verdict second-computer-same-folder - -; return; }
  measure
  signin ca "computer A" || { bad "A: the sign-in did not finish" "$(state_of 3 <<<"$SIGNIN_SAW")"; stop; verdict second-computer-same-folder "$LINES" -; return; }
  works ca "$da" 90 || bad "A: no working agent: $W_WHY" "$(state_of 3 <<<"$W_WHY")"
  na="$W_NAME" wa="$W_WB" la_="$W_LABEL" sa="$(secs "$T0")" la=$LINES
  stop
  measure
  start cb "$db" || { bad "no session on computer B"; verdict second-computer-same-folder "$la+-" "$sa/-"; return; }
  signin cb "computer B" || { bad "B: the sign-in did not finish" "$(state_of 3 <<<"$SIGNIN_SAW")"; stop; verdict second-computer-same-folder "$la+$LINES" "$sa/-"; return; }
  works cb "$db" 90 || bad "B: no working agent: $W_WHY" "$(state_of 3 <<<"$W_WHY")"
  nb="$W_NAME" wb="$W_WB" lb_="$W_LABEL" sb="$(secs "$T0")" lb=$LINES
  say "agents: A \"$la_\", B \"$lb_\""
  same_agent "$na" "$wa" "$nb" "$wb" && bad "both computers act as the same agent \"$na\"" 3
  [[ "$la_" =~ -[0-9]+$ || "$lb_" =~ -[0-9]+$ ]] && bad "a label with a number added: A \"$la_\", B \"$lb_\"" 3
  if [[ -n "$la_" && -n "$lb_" ]]; then
    [[ "$la_" == *laptop* && "$lb_" == *desktop* ]] || bad "the labels do not name the computer: A \"$la_\", B \"$lb_\" (target \"$f · laptop\", \"$f · desktop\")" 3
  fi
  BASE=ca  # the lane's signed-in computer from here on
  works_once ca "$da" || bad "A is stranded after B signed in: $W_WHY" "$(state_of 3 <<<"$W_WHY")"
  ((la > 2 || lb > 2)) && bad "typed lines A $la, B $lb (target 2 each)" 3
  for s in "$sa" "$sb"; do [[ "$s" != "-" ]] && ((s > 30)) && bad "$s s to a working agent (target 30)" 3; done
  ((BLOCKED)) && bad "the sign-in's success shows under \"operation blocked by hook\"" 1
  stop; verdict second-computer-same-folder "$la+$lb" "$sa/$sb"
}

second_try() {  # second_try <label>: the person's "dds sync <email>" on a signed-in computer, then the code if asked
  local c
  idle; person "dds sync $EMAIL"
  if wait_until 'flat | grep -qiE "already signed in"' 30; then say "$1: \"already signed in\""; return 0; fi
  if wait_until 'pane | grep -qF "Check your email for a 6-digit code"' 100; then
    say "$1: a new code is asked for"
    pace_codes || true
    c="$(selftest_code)"; idle; [[ -n "$c" ]] && person_code "$c"; c=""
    wait_until 'flat | grep -qE "Signed in\. Nothing more to do|datastash: Done\."' 90; idle; sleep 2
    pane | grep -qiE "blocked by hook" && BLOCKED=1
    say "$1: what the person sees:"; show_tail 10
    return 2
  fi
  NOTES+=("$1: neither \"already signed in\" nor a code request on screen"); show_tail
  return 1
}
row_second_signin() {  # g. the 12-01 shape on one computer: sign-in 1 (setup), then the person signs in twice more in the
  # agent's folder (measured), as after a success that read as an error; a bystander agent on the same computer holds a
  # message; checks: "already signed in", one working agent, no extra sign-in record, no "-N", no other inbox read
  local d b nb="" wb="" nmain wmain mb ms c names ss h dev
  # sign-in 1 is the lane's signed-in computer (row b's computer A when it ran): one sign-in fewer under the hourly cap
  base_ready || { bad "setup: sign-in 1 did not finish" 2; verdict second-signin - -; return; }
  ss="$BASE"; h="$(bh)"; eval "dev=\$C_$ss"
  d="$h/code/s-$RS"; b="$h/code/by-$RS"; trust_folder "$h" "$d"; trust_folder "$h" "$b"
  start "$ss" "$d" || { bad "no session"; verdict second-signin - -; return; }
  works "$ss" "$d" 120 || { bad "setup: no working agent after sign-in 1: $W_WHY" "$(state_of 2 <<<"$W_WHY")"; stop; verdict second-signin - -; return; }
  nmain="$W_NAME" wmain="$W_WB"; stop
  start "$ss" "$b" || { bad "no bystander session"; verdict second-signin - -; return; }
  if works "$ss" "$b" 90; then nb="$W_NAME" wb="$W_WB"; else NOTES+=("the bystander folder got no agent: $W_WHY"); fi
  stop
  mb="smb-$RS-$RANDOM" ms="sms-$RS-$RANDOM"
  [[ -n "$nb" ]] && send_to "$ss" "$b" "$wb" "$nb" "bystander note $mb" >/dev/null
  send_to "$ss" "$d" "$wmain" "$nmain" "own note $ms" >/dev/null
  measure; BLOCKED=0
  start "$ss" "$d" || { bad "no session for sign-in 2"; verdict second-signin - -; return; }
  second_try "sign-in 2"; [[ $? -eq 2 ]] && bad "a second sign-in on a signed-in computer asks for a new code (no \"already signed in\")" 2
  stop
  start "$ss" "$d" || { bad "no session for sign-in 3"; verdict second-signin "$LINES" -; return; }
  second_try "sign-in 3"; [[ $? -eq 2 ]] && bad "a third sign-in asks for a new code too" 2
  ((BLOCKED)) && bad "a sign-in's success shows under \"operation blocked by hook\"" 1
  works "$ss" "$d" 60 || bad "no working agent in the folder after the sign-ins: $W_WHY" "$(state_of 2 <<<"$(pane)$W_WHY")"
  [[ -n "$W_NAME" ]] && ! same_agent "$W_NAME" "$W_WB" "$nmain" "$wmain" && bad "the folder now acts as \"$W_LABEL\", not \"$nmain\"" 2
  if [[ -n "$W_NAME" ]]; then
    inbox_texts "$ss" "$d" "$W_WB" | grep -qF "$ms" || bad "the agent's earlier message is not in its inbox" 2
    [[ -n "$nb" ]] && inbox_texts "$ss" "$d" "$W_WB" | grep -qF "$mb" && bad "the agent's inbox shows the bystander agent's message" 8
  fi
  c="$(computers_named "$ss" "$d" "$dev")"
  if [[ -z "$c" ]]; then NOTES+=("the computers list could not be read")
  elif ((c > 1)); then bad "$c sign-in records for this one computer (target one credential)" 2; fi
  names="$(account_names "$ss" "$d")"; say "the account's agents: ${names:-could not be read}"
  grep -qE "\"$nmain-[0-9]+\"" <<<"$names" && bad "an extra \"$nmain-N\" agent was made" 2
  ((LINES > 2)) && bad "$LINES typed lines for two repeated sign-ins (target 2: each is one line, no code)" 2
  stop; verdict second-signin "$LINES" "$(secs "$T0")"
}

row_restart_mid_signin() {  # j. the person asks for a code, the session restarts before the code is typed; the code is
  # typed in the new session (target: it finishes the sign-in, 2 lines, <= 30 s). No second try on a FAIL (it would
  # spend a sign-in the hourly cap needs for other rows)
  local d c
  make_computer rm "sm-rm" "sm-$RS-rm" || { bad "the plugin did not install"; verdict restart-mid-signin - -; return; }
  d="$H_rm/code/rm-$RS"; trust_folder "$H_rm" "$d"
  start rm "$d" || { bad "no session"; verdict restart-mid-signin - -; return; }
  measure; idle
  pace_codes || { bad "no code slot (the sign-in pace)" 16; verdict restart-mid-signin - -; return; }
  person "dds sync $EMAIL"
  wait_until 'pane | grep -qF "Check your email for a 6-digit code"' 120 || { bad "no check-your-email line" "$(state_of 16 <<<"$(pane)")"; stop; verdict restart-mid-signin "$LINES" -; return; }
  c="$(selftest_code)"
  [[ -n "$c" ]] || { bad "the selftest door gave no code" 16; stop; verdict restart-mid-signin "$LINES" -; return; }
  say "the session restarts before the code is typed"
  kill_session rm
  start rm "$d" || { bad "no session after the restart"; verdict restart-mid-signin "$LINES" -; return; }
  idle; person_code "$c"; c=""
  if wait_dlg "signed_in rm" 90; then
    SIGNED="$SIGNED rm"; wait_until 'flat | grep -qE "Signed in\. Nothing more to do|datastash: Done\."' 60; idle; sleep 2
    pane | grep -qiE "blocked by hook" && BLOCKED=1
    works rm "$d" 120 || bad "no working agent: $W_WHY" "$(state_of 16 <<<"$(pane)$W_WHY")"
  else
    idle; bad "the code from before the restart did not sign the computer in (a new code needed)" "$(state_of 16 <<<"$(pane)")"
  fi
  say "what the person sees after the code in the new session:"; show_tail 10
  check_target 2 30 "$(secs "$T0")" 16
  stop; verdict restart-mid-signin "$LINES" "$(secs "$T0")"
}

row_update_mid_session() {  # k. signed in on the previous release, a working agent; while its session runs, the release
  # lands (the session's own "datastash self-update --now", as the hourly check does). Then, in that SAME running
  # session, the plugin's command must still run (12-01: the command path moved with the version and the open session
  # lost it); the agent is the same agent on the new copy, and at the next start. Measured from the update; 0 lines.
  local d cat="$WORK/catalog-update" v1 v2 n0 w0 out
  pinned_catalog "$cat" "$OLD_TAG" "$OLD_SHA"
  make_computer up "sm-up" "sm-$RS-up" "$cat" || { bad "the plugin did not install"; verdict update-mid-session - -; return; }
  v1="$(installed "$H_up" version)"; say "installed $v1 (the release before $TARGET_VERSION)"
  NOTES+=("tested: $v1 updated to $TARGET_VERSION while its session ran")
  hold_self_update up
  d="$H_up/code/up-$RS"; trust_folder "$H_up" "$d"
  start up "$d" || { bad "no session"; verdict update-mid-session - -; return; }
  signin up "update-mid-session (setup)" || { bad "setup: the sign-in did not finish" 9; stop; verdict update-mid-session - -; return; }
  works up "$d" 120 || { bad "setup: no working agent on $v1: $W_WHY" 9; stop; verdict update-mid-session - -; return; }
  n0="$W_NAME" w0="$W_WB"
  out="$(probe "datastash version")"; grep -qE "[0-9]+\.[0-9]+\.[0-9]+" <<<"$out" || NOTES+=("before the update the session's own shell did not run the command either")
  say "the release lands while the session runs: the catalog now pins $TARGET_REF"
  pinned_catalog "$cat" "$TARGET_REF" "$TARGET_SHA"; hold_self_update up 0
  measure; T0=$(date +%s)
  probe "datastash self-update --now" | tail -n 6
  wait_until '[[ "$(installed "$H_up" version)" == "$TARGET_VERSION" ]]' 120 || { bad "harness: the update did not land in 2 minutes (still $(installed "$H_up" version)); nothing measured" 9; stop; verdict update-mid-session "$LINES" -; return; }
  v2="$(installed "$H_up" version)"; say "installed now: $v2 (the session that was open still runs)"
  out="$(probe "datastash version")"
  printf '%s\n' "$out" | sed 's/^/    > /' | tail -n 8
  if grep -qiE "not found|No such file|cannot open|can't open|Errno" <<<"$out" || ! grep -qE "[0-9]+\.[0-9]+\.[0-9]+" <<<"$out"; then
    bad "after the update the plugin's command no longer runs in the session that was open: $(grep -m1 -iE 'not found|No such|open|Errno' <<<"$out" | tr -s ' ' | cut -c1-160)" 9
  fi
  works up "$d" 60 || bad "no working agent on $v2: $W_WHY" "$(state_of 9 <<<"$W_WHY")"
  [[ -n "$W_NAME" ]] && ! same_agent "$W_NAME" "$W_WB" "$n0" "$w0" && bad "the folder acts as \"$W_LABEL\" on $v2, not \"$n0\"" 9
  stop
  start up "$d" || { bad "no next session"; verdict update-mid-session "$LINES" "$(secs "$T0")"; return; }
  works up "$d" 60 || bad "no working agent at the next start: $W_WHY" "$(state_of 9 <<<"$W_WHY")"
  [[ -n "$W_NAME" ]] && ! same_agent "$W_NAME" "$W_WB" "$n0" "$w0" && bad "the next start acts as \"$W_LABEL\", not \"$n0\"" 9
  NOTES+=("the next start runs $(installed "$H_up" version)")
  check_target 0 600 - 9
  stop; signed_in up && [[ "$(installed "$H_up" version)" == "$TARGET_VERSION" ]] && [[ -z "$BASE" ]] && BASE=up  # the lane's signed-in computer from here on
  verdict update-mid-session "$LINES" "$(secs "$T0")"
}

put_key() {  # put_key <id> <key file>: the fleet key in that computer's datastash config folder, mode 600 (the plugin's file)
  hx mkdir -p "$(cf "$1")"; ( umask 077; cp "$2" "$(cf "$1")/fleet.key" ); chmod 600 "$(cf "$1")/fleet.key"
}
row_fleet_key() {  # l. the person makes a fleet key (setup, on the lane's signed-in computer); F1 a fresh machine with it
  # in a project folder, F2 a fresh machine's home folder, F3 a machine with a stale sign-in (its login stopped on the
  # server, its files left) and the key. Each measured from its session start: 0 lines, a working agent <= 30 s.
  local h d kf="$WORK/fleet-key.secret" f="fl$RS" out s1="-" s2="-" s3="-" f3ok=0 rc
  base_ready || { bad "setup: no signed-in computer for the lane"; verdict fleet-key - -; return; }
  h="$(bh)"; d="$h/code/fp-$RS"; trust_folder "$h" "$d"
  start "$BASE" "$d" || { bad "no session"; verdict fleet-key - -; return; }
  typed_step "dds fleet-key create $f" "dsfk_[A-Za-z0-9_-]{43}" 90; rc=$?
  if ((rc != 0)); then
    bad "the person's \"dds fleet-key create\" is not taken ($([[ $rc == 2 ]] && echo "it went to the model" || echo "no key shown")); the datastash form was used to go on" 10
    typed_step "datastash fleet-key create $f" "dsfk_[A-Za-z0-9_-]{43}" 90 >/dev/null
  fi
  ( umask 077; pane | grep -oE "dsfk_[A-Za-z0-9_-]{43}" | tail -n 1 > "$kf" )
  hx tmux clear-history -t "$T" 2>/dev/null; stop
  if [[ ! -s "$kf" ]]; then bad "setup: the fleet key was not shown" 30; verdict fleet-key - -; return; fi
  say "setup: fleet key \"$f\" made (kept in a mode-600 file of this run; never printed)"
  measure
  if make_computer f1 "sm-f1" "sm-$RS-f1" && put_key f1 "$kf" && trust_folder "$H_f1" "$H_f1/code/w-$RS" && start f1 "$H_f1/code/w-$RS"; then
    T0=$START_AT
    works f1 "$H_f1/code/w-$RS" 90 || bad "F1 (fresh machine, project folder): no working agent: $W_WHY" "$(state_of 28 <<<"$W_WHY")"
    s1="$(secs "$T0")"; [[ "$s1" != "-" ]] && ((s1 > 30)) && bad "F1: $s1 s (target 30)" 28
    stop
  else bad "F1: could not be set up" 28; fi
  if make_computer f2 "fn-$RS" "sm-$RS-f2" && put_key f2 "$kf" && trust_folder "$H_f2" "$H_f2" nogit && start f2 "$H_f2"; then
    T0=$START_AT
    works f2 "$H_f2" 90 || bad "F2 (home folder): no working agent: $W_WHY" 4
    s2="$(secs "$T0")"; [[ "$s2" != "-" ]] && ((s2 > 30)) && bad "F2: $s2 s (target 30)" 4
    stop
  else bad "F2: could not be set up" 4; fi
  if make_computer f3 "sm-f3" "sm-$RS-f3" && trust_folder "$H_f3" "$H_f3/code/old-$RS" && trust_folder "$H_f3" "$H_f3/code/new-$RS" && start f3 "$H_f3/code/old-$RS"; then
    MEAS=0
    if signin f3 "fleet-key F3 setup (the old sign-in)"; then
      stop
      cp -a "$(cf f3)" "$WORK/f3-conf-copy"
      out="$(dspy f3 "$H_f3/code/old-$RS" 'm.logout_lines()')"; say "F3 setup: the login stopped on the server: $(mask <<<"$out" | tail -n 1)"
      mv "$(cf f3)" "$WORK/f3-conf-after-logout"; cp -a "$WORK/f3-conf-copy" "$(cf f3)"
      put_key f3 "$kf"; f3ok=1
    else NOTES+=("F3 setup: the old sign-in did not finish"); stop; fi
    MEAS=1
  fi
  if ((f3ok)) && start f3 "$H_f3/code/new-$RS"; then
    T0=$START_AT
    works f3 "$H_f3/code/new-$RS" 90 || bad "F3 (stale sign-in): no working agent: $W_WHY" 30
    s3="$(secs "$T0")"; [[ "$s3" != "-" ]] && ((s3 > 30)) && bad "F3: $s3 s (target 30)" 30
    stop
  else bad "F3: could not be set up" 30; fi
  ((LINES > 0)) && bad "$LINES typed lines on the fleet machines (target 0)" 30
  verdict fleet-key "$LINES" "$s1/$s2/$s3"
}

row_migration() {  # q. today's fleet-shaped state (several logins on one computer, a "-2" pair, a stranded agent) made on
  # the released plugin, then the target's adopt dry run must map each agent as the research's fixed rules say and change
  # nothing; then the switch keeps every inbox. A plugin with no adopt dry run FAILs here at once (nothing is made: no
  # sign-in is spent on a state nothing can map).
  local h out d1 d2 d3 n=() w=() mk=() i names0 names1
  make_computer mg "sm-mg" "sm-$RS-mg" || { bad "the plugin did not install"; verdict migration - -; return; }
  h="$H_mg"; d1="$h/code/a/work"; d2="$h/code/b/work"; d3="$h/code/stranded-$RS"
  out="$(dsx mg "$h" adopt --dry-run --help 2>&1 | mask | head -n 20)"
  if ! grep -qiE "dry.?run" <<<"$out" || grep -qiE "unknown|usage: datastash \[|no such command|invalid choice" <<<"$out"; then
    bad "migration dry run maps every agent and changes nothing: the plugin has no adopt dry run (datastash adopt --dry-run: $(head -n 1 <<<"$out" | cut -c1-120)); the fleet-shaped copy cannot be mapped" 2
    STATES+=(3)
    verdict migration - -; return
  fi
  for x in "$d1" "$d2" "$d3"; do trust_folder "$h" "$x"; done
  start mg "$d1" || { bad "no session"; verdict migration - -; return; }
  signin mg "migration setup" || { bad "setup: the sign-in did not finish" 2; stop; verdict migration - -; return; }
  stop
  for i in 1 2 3; do
    eval "x=\$d$i"; start mg "$x" || continue
    works mg "$x" 90 && { n[$i]="$W_NAME" w[$i]="$W_WB" mk[$i]="smq-$RS-$i-$RANDOM"; send_to mg "$x" "$W_WB" "$W_NAME" "kept ${mk[$i]}" >/dev/null; }
    stop
  done
  names0="$(account_names mg "$d1")"
  measure; T0=$(date +%s)
  out="$(dsx mg "$d1" adopt --dry-run 2>&1 | mask)"; printf '%s\n' "$out" | tail -n 20 | sed 's/^/    > /'
  for i in 1 2 3; do [[ -n "${n[$i]:-}" ]] && ! grep -qF "${n[$i]}" <<<"$out" && bad "the dry run does not map \"${n[$i]}\"" 2; done
  names1="$(account_names mg "$d1")"; [[ "$names0" == "$names1" ]] || bad "the dry run changed the account's agents" 2
  out="$(dsx mg "$d1" adopt 2>&1 | mask)"
  for i in 1 2 3; do
    eval "x=\$d$i"; [[ -n "${n[$i]:-}" ]] || continue
    works mg "$x" 60 && { inbox_texts mg "$x" "$W_WB" | grep -qF "${mk[$i]}" || bad "after the switch \"${n[$i]}\"'s inbox lost its message" 2; } || bad "after the switch no working agent in ${x/$h/~}" 2
  done
  verdict migration "$LINES" "$(secs "$T0")"
}

form_result() {  # form_result <ok> <text>: the comparable outcome of one typed form
  if (($1 == 0)); then echo "answered"; else echo "not taken (no answer, or it went to the model)"; fi
}
compare_forms() {  # compare_forms <command> <dds outcome> <datastash outcome>
  say "both forms, $1: dds \"$2\", datastash \"$3\""
  if [[ "$2" != "$3" ]]; then bad "$1 works in one form only: dds form $2, datastash form $3" 10
  elif [[ "$2" != ok* && "$2" != answered* ]]; then bad "$1: neither form works ($2)" 10; fi
}
row_both_forms() {  # s. owner 12-02: "dds and datastash are interchangeable". Each typed command, typed both ways, gives
  # the same result: sign-in (sync EMAIL, sync CODE) on two fresh computers X (dds) and Y (datastash); then sync EMAIL on a
  # signed-in computer, install, status, main, remove, uninstall (its question, answered no) and the command in the
  # session's own shell
  local hx_ hy dx dy r1 r2 a b out
  make_computer fx "sm-fx" "sm-$RS-fx" || { bad "the plugin did not install"; verdict both-forms - -; return; }
  make_computer fy "sm-fy" "sm-$RS-fy" || { bad "the plugin did not install"; verdict both-forms - -; return; }
  hx_="$H_fx"; hy="$H_fy"; dx="$hx_/code/fx-$RS"; dy="$hy/code/fy-$RS"; trust_folder "$hx_" "$dx"; trust_folder "$hy" "$dy"
  measure
  # sync EMAIL + sync CODE
  start fx "$dx" || { bad "no session"; verdict both-forms - -; return; }
  signin fx "dds form" "dds sync $EMAIL" "dds sync "; r1=$?; stop
  start fy "$dy" || { bad "no session"; verdict both-forms - -; return; }
  signin fy "datastash form" "datastash sync $EMAIL" "datastash sync "; r2=$?; stop
  a=$([[ $r1 == 0 ]] && echo "ok: signed in" || echo "not signed in"); b=$([[ $r2 == 0 ]] && echo "ok: signed in" || echo "not signed in")
  compare_forms "sync EMAIL + sync CODE" "$a" "$b"
  if ((r1 != 0 && r2 != 0)); then verdict both-forms "$LINES" -; return; fi
  local S=fx D=$dx H=$hx_; ((r1 == 0)) || { S=fy D=$dy H=$hy; }
  [[ -n "$BASE" ]] || BASE=$S
  # sync EMAIL on a signed-in computer
  start "$S" "$D" || { bad "no session"; verdict both-forms "$LINES" -; return; }
  typed_step "dds sync $EMAIL" "[Aa]lready signed in" 40; a="$(form_result $? x)"
  typed_step "datastash sync $EMAIL" "[Aa]lready signed in" 40; b="$(form_result $? x)"
  compare_forms "sync EMAIL on a signed-in computer (already signed in)" "$a" "$b"
  # status
  typed_step "dds status" "Status of your agents|[Nn]o agents" 60; a="$(form_result $? x)"
  typed_step "datastash status" "Status of your agents|[Nn]o agents" 60; b="$(form_result $? x)"
  compare_forms "status" "$a" "$b"
  # the command in the session's own shell
  out="$(probe "dds version")"; grep -qE "[0-9]+\.[0-9]+\.[0-9]+" <<<"$out" && ! grep -qiE "not found" <<<"$out" && a="ok: runs" || a="not found"
  out="$(probe "datastash version")"; grep -qE "[0-9]+\.[0-9]+\.[0-9]+" <<<"$out" && ! grep -qiE "not found" <<<"$out" && b="ok: runs" || b="not found"
  compare_forms "the command in the session's shell (dds version / datastash version)" "$a" "$b"
  stop
  # main: each in its own session
  for form in dds datastash; do
    start "$S" "$D" || continue
    typed_step "$form main" "[Mm]ain" 40; r1=$?
    if ((r1 == 0)); then out="$(probe "datastash main")"; grep -qE "datastash main: yes" <<<"$out" || NOTES+=("after $form main the session's shell says it is not the main"); fi
    eval "m_$form=\"\$(form_result $r1 x)\""
    stop
  done
  compare_forms "main" "$m_dds" "$m_datastash"
  # install, then remove: an agent per form, each in its own new folder
  local ni=() wi=()
  for form in dds datastash; do
    local fd="$H/code/i-$form-$RS"; trust_folder "$H" "$fd"
    start "$S" "$fd" || continue
    typed_step "$form install" "datastash|agent" 40 >/dev/null; r1=$?
    if works "$S" "$fd" 60; then eval "i_$form='ok: a working agent'"; eval "n_$form=\"\$W_NAME\""; else eval "i_$form=\"\$(form_result $r1 x), no working agent\""; eval "n_$form=''"; fi
    stop
  done
  compare_forms "install" "$i_dds" "$i_datastash"
  start "$S" "$D" || true
  for form in dds datastash; do
    eval "local nm=\$n_$form"
    if [[ -z "$nm" ]]; then eval "r_$form='no agent to remove'"; continue; fi
    typed_step "$form remove $nm" "$nm" 60; r1=$?; sleep 3
    if [[ -n "$(account_names "$S" "$D")" ]] && ! account_names "$S" "$D" | grep -qF "\"$nm\""; then
      eval "r_$form='ok: removed'"; removed "agent $nm (made by this run): $form remove"
    else eval "r_$form=\"\$(form_result $r1 x), still on the account\""; fi
  done
  compare_forms "remove" "$r_dds" "$r_datastash"
  # uninstall: the question in both forms, answered no (nothing is deleted here)
  for form in dds datastash; do
    typed_step "$form uninstall" "delete everything for all of your agents" 60; r1=$?
    eval "u_$form=\"\$( ((r1 == 0)) && echo 'ok: the question' || form_result $r1 x)\""
    if ((r1 == 0)); then idle; type_raw "no"; say "typed: no"; sleep 5; idle; fi
  done
  compare_forms "uninstall (the question)" "$u_dds" "$u_datastash"
  signed_in "$S" || bad "the computer is signed out after the uninstall question was answered no" 10
  stop
  verdict both-forms "$LINES" -
}

row_expired_credential() {  # p. the computer's credential revoked on the server, its files left (as an expired or revoked
  # credential looks to the plugin); measured: the plugin's own ask and the person's 2 lines; the same agents, inboxes
  # intact
  local h d n0 w0 mk out id
  base_ready || { bad "setup: no signed-in computer for the lane"; verdict expired-credential - -; return; }
  id="$BASE"; [[ -n "${H_fy:-}" ]] && signed_in fy && id=fy  # the both-forms row's datastash-form computer
  eval "h=\$H_$id"; d="$h/code/ex-$RS"; trust_folder "$h" "$d"
  start "$id" "$d" || { bad "no session"; verdict expired-credential - -; return; }
  works "$id" "$d" 90 || { bad "setup: no working agent: $W_WHY" 30; stop; verdict expired-credential - -; return; }
  n0="$W_NAME" w0="$W_WB" mk="sme-$RS-$RANDOM"; send_to "$id" "$d" "$w0" "$n0" "kept $mk" >/dev/null; stop
  cp -a "$(cf "$id")" "$WORK/ex-conf-copy"
  out="$(dspy "$id" "$d" 'm.logout_lines()')"; say "setup: the credential revoked on the server: $(mask <<<"$out" | tail -n 1)"
  mv "$(cf "$id")" "$WORK/ex-conf-after-revoke"; cp -a "$WORK/ex-conf-copy" "$(cf "$id")"
  measure
  start "$id" "$d" || { bad "no session"; verdict expired-credential - -; return; }
  if signin "$id" "signing in again"; then
    works "$id" "$d" 90 || bad "no working agent after signing in again: $W_WHY" "$(state_of 30 <<<"$(pane)$W_WHY")"
    [[ -n "$W_NAME" ]] && ! same_agent "$W_NAME" "$W_WB" "$n0" "$w0" && bad "the folder now acts as \"$W_LABEL\", not \"$n0\"" 2
    [[ -n "$W_NAME" ]] && { inbox_texts "$id" "$d" "$W_WB" | grep -qF "$mk" || bad "the message from before is not in the inbox" 2; }
  else bad "the sign-in again did not finish" "$(state_of 30 <<<"$SIGNIN_SAW")"; fi
  check_target 2 30 "$(secs "$T0")" 30
  stop; verdict expired-credential "$LINES" "$(secs "$T0")"
}

row_uninstall() {  # i. "dds uninstall" + yes: everything gone as ruled (the account and this computer's sign-in). Its
  # second half ("reinstall is 2 lines and a new account works") tests the owner's open decision "should the emailed code
  # create an account": today the code door only finds an account, so that half is BLOCKED-ON-OWNER, not measured, and
  # no code is asked for it (the product is not changed). A FAIL of the uninstall half is still a FAIL.
  local id h d
  base_ready || { bad "setup: no signed-in computer for the lane"; verdict uninstall - -; return; }
  id="$BASE"; eval "h=\$H_$id"; d="$h/code/ui-$RS"; trust_folder "$h" "$d"
  start "$id" "$d" || { bad "no session"; verdict uninstall - -; return; }
  works "$id" "$d" 90 || NOTES+=("setup: no working agent before the uninstall")
  measure
  if ! typed_uninstall "$id" strict; then
    bad "dds uninstall did not delete everything (no question, or no \"Everything in datastash is deleted\")" 12
    if typed_uninstall "$id" slash; then DELETED=1; X530_LEFT="$(sign_in_left "$id")"; printf '%s\n' "${X530_LEFT:-none}" > "$WORK/x530-left"; fi
    stop; verdict uninstall "$LINES" -; return
  fi
  DELETED=1
  X530_LEFT="$(sign_in_left "$id")"; printf '%s\n' "${X530_LEFT:-none}" > "$WORK/x530-left"
  [[ -n "$X530_LEFT" ]] && bad "sign-in material left after the uninstall: $X530_LEFT" 12
  stop
  if ((${#REASONS[@]})); then verdict uninstall "$LINES" -; return; fi
  result uninstall BLOCKED-ON-OWNER "$LINES" - - "the uninstall half PASSES (dds uninstall + yes, everything deleted, no sign-in left); the reinstall half waits on the owner's open decision \"should the emailed code create an account\" (today the code door only finds an account), so it is not measured"
}

# ---------------------------------------------------------------- the XLI-530 card checks on the released plugin
# (the release's own card-check script could not make its throwaway account; this runner makes it with the selftest
# sign-in before the lane starts, so the emailed-code door finds it)
NOT_SIGNED_IN_SHOWN="datastash is installed but this computer is not signed in. Type your email to sign in."
row_x530_first_start() {  # 530.1: a brand-new home; the first session start shows the fixed line; the bare email, then the
  # emailed code sign in (2 typed lines); a row written and read back
  local d tab="sm530-$RS" key="k$RANDOM" out
  make_computer x1 "sm-x1" "sm-$RS-x1" || { bad "the plugin did not install"; verdict x530-first-start - -; return; }
  d="$H_x1/code/x1-$RS"; trust_folder "$H_x1" "$d"
  start x1 "$d" || { bad "no session"; verdict x530-first-start - -; return; }
  wait_until 'flat | grep -qF "$NOT_SIGNED_IN_SHOWN"' 30 || bad "the first session start does not show \"$NOT_SIGNED_IN_SHOWN\"" 28
  measure
  if signin x1 "530.1: the bare email" "$EMAIL"; then
    BASE=x1
    if works x1 "$d" 90; then
      out="$(dsx x1 "$d" api POST /api/v1/agent/tabs - 2>&1 <<<"{\"workbook_id\": \"$W_WB\", \"name\": \"$tab\", \"columns\": [{\"name\": \"k\", \"type\": \"text\"}, {\"name\": \"v\", \"type\": \"text\"}], \"key_column\": \"k\"}")"
      grep -qiE '"tab_id"' <<<"$out" || NOTES+=("tab add: $(tr -s ' \n' ' ' <<<"$out" | mask | cut -c1-160)")
      out="$(dsx x1 "$d" api POST /api/v1/agent/rows - 2>&1 <<<"{\"workbook_id\": \"$W_WB\", \"tab\": \"$tab\", \"key\": \"k\", \"row\": {\"k\": \"$key\", \"v\": \"setup list $RS\"}}")"
      out="$(dsx x1 "$d" api GET "/api/v1/agent/rows/key?workbook_id=$W_WB&tab=$tab&key=$key" 2>&1)"
      grep -qF "setup list $RS" <<<"$out" || bad "a row written was not read back: $(tr -s ' \n' ' ' <<<"$out" | mask | cut -c1-200)" 16
    else bad "no working agent after the sign-in: $W_WHY" "$(state_of 16 <<<"$W_WHY")"; fi
  else bad "the bare email and the code did not sign in" "$(state_of 28 <<<"$SIGNIN_SAW")"; fi
  ((LINES == 2)) || bad "$LINES typed lines (must be 2)" 28
  ((BLOCKED)) && bad "the sign-in's success shows under \"operation blocked by hook\"" 1
  stop; verdict x530-first-start "$LINES" "$(secs "$T0")"
}

row_x530_signin_again() {  # 530.2: the same sign-in typed again on that home changes nothing; the agent still works
  local h d n0="" w0=""
  base_ready || { bad "setup: no signed-in computer for the lane"; verdict x530-signin-again - -; return; }
  h="$(bh)"; d="$h/code/x2-$RS"; trust_folder "$h" "$d"
  start "$BASE" "$d" || { bad "no session"; verdict x530-signin-again - -; return; }
  works "$BASE" "$d" 90 && { n0="$W_NAME" w0="$W_WB"; }
  measure
  idle; person "dds sync $EMAIL"
  if wait_until 'flat | grep -qiE "already signed in"' 30; then
    say "530.2: what the person sees:"; show_tail 6
    flat | grep -qF "Nothing changed" || NOTES+=("\"Nothing changed\" is not on screen with \"Already signed in\"")
  else bad "no \"Already signed in\" for the same sign-in typed again" 2
    pane | grep -qF "Check your email" && bad "the same sign-in typed again asks for a new code" 2
  fi
  works "$BASE" "$d" 60 || bad "the agent no longer works: $W_WHY" "$(state_of 2 <<<"$W_WHY")"
  [[ -n "$n0" && -n "$W_NAME" ]] && ! same_agent "$W_NAME" "$W_WB" "$n0" "$w0" && bad "the folder now acts as \"$W_LABEL\", not \"$n0\"" 2
  stop; verdict x530-signin-again "$LINES" "$(secs "$T0")"
}

row_x530_not_now() {  # 530.3: on a fresh home, "not now" ends the ask for that session: the bare email typed after it is
  # not a sign-in (no code asked; the email's model turn is stopped with Esc)
  local d
  make_computer x3 "sm-x3" "sm-$RS-x3" || { bad "the plugin did not install"; verdict x530-not-now - -; return; }
  d="$H_x3/code/x3-$RS"; trust_folder "$H_x3" "$d"
  start x3 "$d" || { bad "no session"; verdict x530-not-now - -; return; }
  wait_until 'flat | grep -qF "$NOT_SIGNED_IN_SHOWN"' 30 || NOTES+=("the fixed not-signed-in line was not on screen")
  measure
  typed_step "not now" "OK, not now" 30; case $? in
    0) : ;; 2) bad "\"not now\" went to the model" 14 ;; *) bad "\"not now\" got no answer" 14 ;;
  esac
  idle; person "$EMAIL"; sleep 8
  if pane | grep -qF "Check your email"; then bad "after \"not now\" the bare email still started a sign-in" 14
  else say "530.3: after \"not now\" the bare email is not a sign-in"; fi
  busy && { hx tmux send-keys -t "$T" Escape; sleep 1; hx tmux send-keys -t "$T" Escape; }
  signed_in x3 && bad "the computer signed in after \"not now\"" 14
  stop; verdict x530-not-now "$LINES" -
}

sign_in_left() {  # sign_in_left <id>: what of the computer's sign-in is left, by the plugin's own record and check (no file
  # of an agent's key or proof is named or read here)
  local left=() out
  signed_in "$1" && left+=("its sign-in record")
  out="$(dsx "$1" "$(cf "$1")/.." login --check 2>/dev/null | tail -n 1)"
  grep -qiE "^(yes|waiting)" <<<"$out" && left+=("login --check says $(cut -c1-20 <<<"$out")")
  printf '%s' "${left[*]}"
}

row_x530_uninstall_clean() {  # 530.4: after the uninstall no sign-in material remains. Row i's uninstall when it ran in
  # this lane, else its own (/datastash:uninstall + yes, as XLI-530 ships it) on the lane's signed-in computer
  local h d left
  if [[ -s "$WORK/x530-left" ]]; then left="$(cat "$WORK/x530-left")"; say "530.4: read from row i's uninstall"
  else
    base_ready || { bad "setup: no signed-in computer for the lane"; verdict x530-uninstall-clean - -; return; }
    h="$(bh)"; d="$h/code/x4-$RS"; trust_folder "$h" "$d"
    start "$BASE" "$d" || { bad "no session"; verdict x530-uninstall-clean - -; return; }
    typed_uninstall "$BASE" slash || { bad "the uninstall did not finish" 12; stop; verdict x530-uninstall-clean - -; return; }
    DELETED=1; stop
    left="$(sign_in_left "$BASE")"; left="${left:-none}"
  fi
  [[ "$left" == none ]] || bad "sign-in material left after the uninstall: $left" 12
  verdict x530-uninstall-clean - -
}

UNINSTALL_FORM=""
typed_uninstall() {  # typed_uninstall <id> [strict|slash]: in that computer's session (already started): "dds uninstall",
  # then "yes". The dds form is the one taught; when the plugin does not take it (it goes to the model: stopped with Esc),
  # the plugin's own slash command "/datastash:uninstall" is used (UNINSTALL_FORM says which); strict: never (row i
  # measures the dds form); slash: the slash command at once
  UNINSTALL_FORM=dds
  if [[ "${2:-}" == slash ]] || ! typed_step "dds uninstall" "delete everything for all of your agents" 60; then
    [[ "${2:-}" == strict ]] && { say "dds uninstall did not ask the uninstall question"; show_tail; return 1; }
    UNINSTALL_FORM=slash; idle; type_raw "/datastash:uninstall"; say "typed: /datastash:uninstall (the dds form was not taken)"
    wait_dlg 'flat | grep -qF "$UNINSTALL_Q"' 120 || { say "no uninstall question"; show_tail; return 1; }
  fi
  idle; type_raw "yes"; say "typed: yes"
  wait_dlg 'flat | grep -qF "Everything in datastash is deleted"' 400 || { say "the uninstall did not say everything is deleted"; show_tail; return 1; }
  say "the account \"$ACCOUNT\" is deleted (the typed uninstall's yes)"
  owned_note deleted "$ACCOUNT"
  removed "account $ACCOUNT (made by this run): everything in it, by its typed uninstall + yes ($UNINSTALL_FORM form)"
  return 0
}
delete_account() {  # the lane's account goes: from a signed-in computer of the lane whose login still reads the account,
  # else a fresh one signed in for it (one code), the typed "/datastash:uninstall" + "yes"
  local id="" x dir="" h
  owned_mine "$ACCOUNT" || { say "cleanup: \"$ACCOUNT\" is not an account this runner made (or it is deleted already): never deleted here"; return 0; }
  say "===== cleanup: delete the account \"$ACCOUNT\" (made by this runner; typed uninstall + yes)"
  for x in $SIGNED; do
    eval "h=\${H_$x:-}"
    [[ -n "$h" ]] && signed_in "$x" && [[ -n "$(account_names "$x" "$h")" ]] && { id="$x"; dir="$h/code/janitor-$RS"; trust_folder "$h" "$dir"; break; }
  done
  if [[ -z "$id" ]]; then
    id=jan; make_computer jan "sm-jan" "sm-$RS-jan" || return 1
    dir="$H_jan/code/janitor-$RS"; trust_folder "$H_jan" "$dir"
    start jan "$dir" || return 1
    signin jan "cleanup sign-in" || { stop; return 1; }
    stop
  fi
  start "$id" "$dir" || return 1
  if typed_uninstall "$id"; then DELETED=1; stop; return 0; fi
  stop; return 1
}

# ---------------------------------------------------------------- the Mac rows (run only with SM_MAC_SSH; see the top)
mac_fresh() {  # a fresh temp HOME on the Mac, made by this run (mktemp, with this run's marker), the plugin installed in
  # it. It REFUSES (1) unless every Mac command of the row runs inside a temp HOME this run made: the Mac user's real
  # HOME, its keychain login, its config and its own sessions are never touched, signed out or switched off.
  local id="$1" mh cat="$TARGET_CATALOG" real
  MAC_HOME=""; real="$(hx printenv HOME)"
  mh="$(hx mktemp -d /tmp/sm-home-XXXXXXXX)" || { say "$id: no temp HOME on the Mac"; return 1; }
  [[ "$mh" == /tmp/sm-home-* || "$mh" == /private/tmp/sm-home-* ]] || { say "$id: refused: \"$mh\" is not a temp HOME this run made"; return 1; }
  printf '%s\n' "$RUN" | hx tee "$mh/.setup-matrix-run" >/dev/null
  MAC_HOME="$mh"
  if [[ "$(hx printenv HOME)" != "$mh" || "$mh" == "$real" || "$(hx cat "$mh/.setup-matrix-run")" != "$RUN" ]]; then
    MAC_HOME=""; say "$id: refused: the Mac commands would not run inside this run's own temp HOME"; return 1
  fi
  eval "H_$id='$mh' U_$id='$(hx id -un)' C_$id='sm-$RS-$id'"
  if [[ "$FROM" == local ]]; then hx mkdir -p "$mh/catalog"; scp -q -r "$WORK/catalog-target" "$SM_MAC_SSH:$mh/catalog/" && cat="$mh/catalog/catalog-target"; fi
  hx claude plugin marketplace add "$cat" >/dev/null 2>&1; hx claude plugin install datastash@datastash --scope user >/dev/null 2>&1
  eval "CF_$id='$(dspy "$id" "$mh" 'm.CONF' | tail -n 1)'"
  [[ -n "$(installed "$mh" version)" ]] || return 1
  say "$id: a fresh temp HOME on the Mac (made by this run), plugin $(installed "$mh" version)"
}
row_fresh_mac() {
  [[ -n "${SM_MAC_SSH:-}" ]] || { result fresh-mac "NOT RUN" - - - "needs the Mac test user (SM_MAC_SSH)"; return; }
  local d
  mac_fresh mf || { bad "the Mac could not be made fresh"; verdict fresh-mac - -; return; }
  d="$H_mf/code/app-$RS"; trust_folder "$H_mf" "$d"
  start mf "$d" || { bad "no session"; verdict fresh-mac - -; return; }
  measure
  if ! signin mf "fresh-mac"; then bad "the sign-in did not finish" "$(state_of "?" <<<"$SIGNIN_SAW")"; verdict fresh-mac "$LINES" -; return; fi
  works mf "$d" 120 || bad "no working agent: $W_WHY" "$(state_of 16 <<<"$(pane)$W_WHY")"
  check_target 2 30 "$(secs "$T0")" 16
  stop; verdict fresh-mac "$LINES" "$(secs "$T0")"
}
row_laptop_sleep() {
  [[ -n "${SM_MAC_SSH:-}" ]] || { result laptop-sleep "NOT RUN" - - - "needs the Mac test user (SM_MAC_SSH)"; return; }
  local d wake pids
  mac_fresh ls || { bad "the Mac could not be made fresh"; verdict laptop-sleep - -; return; }
  d="$H_ls/code/sl-$RS"; trust_folder "$H_ls" "$d"
  start ls "$d" || { bad "no session"; verdict laptop-sleep - -; return; }
  signin ls "laptop-sleep setup" || { bad "setup: the sign-in did not finish" "?"; verdict laptop-sleep - -; return; }
  works ls "$d" 120 || { bad "setup: no working agent before the sleep" "?"; verdict laptop-sleep - -; return; }
  if [[ -n "${SM_MAC_SLEEP_CMD:-}" ]]; then hx bash -c "$SM_MAC_SLEEP_CMD"
  else
    # only this row's own session: the tmux pane's process and everything under it (never the user's other processes)
    pids="$(hx bash -c "t() { echo \$1; for c in \$(pgrep -P \$1); do t \$c; done; }; t \$(tmux display-message -p -t '$T' '#{pane_pid}') | tr '\n' ' '")"
    [[ -n "${pids// /}" ]] || { bad "setup: the session's processes were not found"; stop; verdict laptop-sleep - -; return; }
    hx bash -c "kill -STOP $pids"; [[ -n "${SM_MAC_NETWORK_CMD:-}" ]] && hx bash -c "$SM_MAC_NETWORK_CMD"
    sleep "${SM_SLEEP_SECONDS:-120}"; hx bash -c "kill -CONT $pids"
  fi
  wake=$(date +%s); measure; T0=$wake
  works ls "$d" 120 || bad "no working agent after the wake: $W_WHY" "$(state_of 30 <<<"$(pane)$W_WHY")"
  check_target 0 60 "$(secs "$T0")" 30
  stop; verdict laptop-sleep "$LINES" "$(secs "$T0")"
}

# ================================================================ the whole run
lanes_of() {  # the selected rows grouped by lane: "lane row row ..." per line
  "${SMPY[@]}" rows | awk -F'\t' -v want=" $* " 'want == "  " || index(want, " " $1 " ") { r[$2] = r[$2] " " $1 } END { for (l in r) print l r[l] }' | sort
}
main() {
  local rows=() cleanup=0
  while (($#)); do
    case "$1" in
      --row) rows+=("${2:-}"); shift 2 ;;
      --list) "${SMPY[@]}" rows; exit 0 ;;
      --cleanup) cleanup=1; shift ;;
      -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
      *) echo "unknown argument: $1 (see --help)"; exit 2 ;;
    esac
  done
  local r; for r in "${rows[@]}"; do "${SMPY[@]}" rows | cut -f1 | grep -qx -- "$r" || { echo "no such row: $r (--list)"; exit 2; }; done
  command -v tmux >/dev/null || { echo "CAN'T RUN: tmux missing"; exit 2; }
  command -v flock >/dev/null || { echo "CAN'T RUN: flock missing"; exit 2; }
  [[ -n "$CLAUDE_BIN" ]] || { echo "CAN'T RUN: claude missing"; exit 2; }
  curl -fsS -o /dev/null --max-time 20 https://getdatastash.com/.well-known/oauth-authorization-server || { echo "CAN'T RUN: getdatastash.com does not answer"; exit 2; }
  [[ -r "$SECRET_FILE" ]] || { echo "CAN'T RUN: no selftest secret file"; exit 2; }
  [[ -r "$CLAUDE_ENV" ]] && grep -q '^CLAUDE_CODE_OAUTH_TOKEN=.' "$CLAUDE_ENV" || { echo "CAN'T RUN: no Claude login file"; exit 2; }
  resolve_target
  STAMP="$(date -u +%Y%m%d-%H%M%SZ)"; export RUNSTAMP; RUNSTAMP="$(date -u +%H%M%S)"; LABELSTAMP="$(date -u +%y%m%d%H%M%S)"
  export RUNDIR; RUNDIR="$(mktemp -d "${TMPDIR:-/tmp}/ds-setup-matrix.XXXXXX")"
  LOGDIR="$PROOFS/setup-matrix-$STAMP-logs"; PROOF="$PROOFS/setup-matrix-$STAMP.md"
  mkdir -p "$LOGDIR" "$RUNDIR/results" || { echo "CAN'T RUN: $LOGDIR can't be made"; exit 2; }
  exec > >(mask | tee -a "$LOGDIR/run.log") 2>&1
  trap main_cleanup EXIT
  trap 'exit 130' INT TERM
  local t0; t0=$(date +%s)
  say "===== setup matrix (XLI-529): plugin $TARGET_VERSION ($TARGET_REF at ${TARGET_SHA:0:7}, from the $([[ $FROM == published ]] && echo "published marketplace" || echo "a local catalog pinned to it")) against https://getdatastash.com"
  say "Claude Code $("$CLAUDE_BIN" --version 2>/dev/null | head -n 1); Claude login from $CLAUDE_ENV (env only, never printed); logs: $LOGDIR"
  local l lane line p alive pids=() deadline=$(( t0 + ${SM_DEADLINE_MIN:-90} * 60 )) left k=0 queue=() label rc
  local slot_wait=$(( ${SM_SLOT_WAIT_MIN:-20} * 60 )) waiting_since="" got=0 still=() last_try=0
  # this runner's own leftovers first (a killed run's accounts: made, never deleted): they hold slots
  left="$("${SMPY[@]}" owned "$OWNED" left)"
  if [[ -n "$left" ]]; then
    say "this runner's own leftover accounts (made by an earlier run, not deleted): $(tr '\n' ' ' <<<"$left")- deleting them"
    for label in $left; do k=$((k + 1)); ( SM_LANE_LABEL="$label" exec "$0" --lane-cleanup "x$k" ) > >(mask > "$LOGDIR/cleanup-$label.log") 2>&1 & pids+=($!); done
    wait "${pids[@]}" 2>/dev/null; pids=()
    left="$("${SMPY[@]}" owned "$OWNED" left)"
    [[ -n "$left" ]] && say "still not deleted (the logs say why): $(tr '\n' ' ' <<<"$left")"
  fi
  if ((cleanup)); then PROOF=""; say "cleanup done: see $LOGDIR"; return 0; fi
  while read -r line; do
    lane="${line%% *}"
    [[ "$lane" == m && -z "${SM_MAC_SSH:-}" ]] && { say "lane m (the Mac rows):${line#m} NOT RUN (no SM_MAC_SSH)"; continue; }
    queue+=("$line")
  done < <(lanes_of "${rows[@]}")
  # the lanes start while the server has a free slot for a new account of this run; the rest wait for a lane of this run
  # to end (its account deleted, its slot free) and run then, in sequence; nobody else's account is touched
  k=0
  while ((${#queue[@]})) || ((${#pids[@]})); do
    still=(); for p in "${pids[@]}"; do kill -0 "$p" 2>/dev/null && still+=("$p"); done; pids=("${still[@]}")
    if ((${#queue[@]})) && (( $(date +%s) <= deadline )) && [[ -n "$waiting_since" ]] && (( $(date +%s) - last_try < 60 )); then
      :  # waiting for a slot: one try a minute
    elif ((${#queue[@]})) && (( $(date +%s) <= deadline )); then
      line="${queue[0]}"; last_try=$(date +%s); lane="${line%% *}"; k=$((k + 1))
      label="$("${SMPY[@]}" label "$LABELSTAMP" "$lane" "$k")"
      acquire "$label"; rc=$?
      if ((rc == 0)); then
        got=$((got + 1)); waiting_since=""
        say "lane $lane:${line#"$lane"} (account \"$label\", made now; this run holds ${#pids[@]}+1 slot(s))"
        # shellcheck disable=SC2086
        ( SM_LANE_LABEL="$label" exec "$0" --lane $line ) > >(mask > "$LOGDIR/lane-$lane.log") 2>&1 &
        pids+=($!); queue=("${queue[@]:1}")
        continue
      fi
      [[ -n "$waiting_since" ]] || { waiting_since=$(date +%s); say "no new account for lane $lane now: $ACQ_WHY (this run holds ${#pids[@]} slot(s)); its rows wait for a free slot"; }
      if ((rc == 3)) || { ((${#pids[@]} == 0)) && (( $(date +%s) - waiting_since > slot_wait )); }; then
        for l in ${line#"$lane"}; do
          printf '%s\tFAIL\t-\t-\t?\t%s\n' "$l" "can't run: no throwaway account (${ACQ_WHY:-no answer}); the server keeps at most 10 live selftest accounts for everyone and this runner never touches an account it did not make" | mask > "$RUNDIR/results/$l.tsv"
        done
        say "lane $lane: no account; its rows FAIL \"can't run\""; queue=("${queue[@]:1}"); waiting_since=""
        continue
      fi
    elif ((${#queue[@]})); then
      for line in "${queue[@]}"; do lane="${line%% *}"; for l in ${line#"$lane"}; do
        printf '%s\tFAIL\t-\t-\t?\t%s\n' "$l" "did not run before the deadline: no free throwaway account slot in time" > "$RUNDIR/results/$l.tsv"; done; done
      queue=()
    fi
    if (( $(date +%s) > deadline )) && ((${#pids[@]})); then
      say "the deadline (${SM_DEADLINE_MIN:-90} min) passed: the lanes still running are stopped (each still deletes its own account)"
      for p in "${pids[@]}"; do kill -TERM "$p" 2>/dev/null; done
      wait_until '! { for p in "${pids[@]}"; do kill -0 "$p" 2>/dev/null && exit 0; done; exit 1; }' 600
      pids=(); continue
    fi
    sleep 10
  done
  RUN_SECONDS=$(( $(date +%s) - t0 ))
  say "===== the setup matrix ($((RUN_SECONDS / 60)) min $((RUN_SECONDS % 60)) s; the lanes' logs: $LOGDIR)"
  printf '%s\n' "the run's throwaway HOMEs and sessions: moved to ~/trash/$(basename "$RUNDIR") at the end (never deleted)" > "$RUNDIR/results/removed-zz.txt"
  "${SMPY[@]}" report "$RUNDIR/results" "$PROOF" "$STAMP" "$RUN_SECONDS" "${rows[@]}"
  say "proof file: $PROOF"
}
main_cleanup() {
  trap - EXIT
  local s rc=0 f
  for s in $(tmux ls -F '#{session_name}' 2>/dev/null | grep "^sm$RUNSTAMP"); do tmux kill-session -t "$s" 2>/dev/null; done
  pkill -f "$RUNDIR/" 2>/dev/null; sleep 1; pkill -9 -f "$RUNDIR/" 2>/dev/null
  # the secret scan: every file this run wrote outside its HOMEs, against the secret shapes (setup_matrix.py) and the
  # exact values of this run's fleet key, the selftest secret and the Claude login. The values go to the scan through a
  # pipe only: never written to any file (they would go to ~/trash with the run folder)
  "${SMPY[@]}" scan <(
    { cat "$RUNDIR"/*/fleet-key.secret 2>/dev/null; cat "$SECRET_FILE" 2>/dev/null
      sed -n 's/^CLAUDE_CODE_OAUTH_TOKEN=//p' "$CLAUDE_ENV" | tr -d "\"'\r"
    } | grep -oE '[A-Za-z0-9_-]{16,}' ) "$LOGDIR" ${PROOF:+"$PROOF"} "$RUNDIR/results" || { rc=1; echo "SECRET SCAN: FAIL (the places are above; none of the text is printed)"; }
  # the run's own credential files are emptied before the run folder goes to ~/trash (emptied, never deleted): its fleet
  # key, the server tokens of its throwaway accounts and the plugin's login files in its throwaway HOMEs
  while IFS= read -r -d '' f; do : > "$f"; done < <(find "$RUNDIR" -type f \( -name '*.secret' -o -name '*token*.json' \
    -o -name 'login.*' -o -name '*.key' -o -name '.credentials.json' -o -name 'scan-values*' \) -print0 2>/dev/null)
  mkdir -p "$REAL_HOME/trash"
  mv "$RUNDIR" "$REAL_HOME/trash/" 2>/dev/null && say "the run's throwaway HOMEs moved to ~/trash/$(basename "$RUNDIR")"
  [[ -n "${PROOF:-}" ]] && grep -q '| FAIL |' "$PROOF" 2>/dev/null && rc=1
  exit $rc
}

if [[ "${1:-}" == --lane ]]; then shift; resolve_target >/dev/null 2>&1 || true; lane_main "$@"; exit $?; fi
if [[ "${1:-}" == --lane-cleanup ]]; then  # SM_LANE_LABEL: a leftover account of this runner (lane_setup refuses any other)
  resolve_target >/dev/null 2>&1 || true
  lane_setup "$2"; trap 'exit 130' INT TERM
  if ensure_account; then delete_account; else exit 0; fi
  for s in $(tmux ls -F '#{session_name}' 2>/dev/null | grep "^$RUN-"); do tmux kill-session -t "$s" 2>/dev/null; done
  pkill -f "$WORK/" 2>/dev/null
  exit 0
fi
main "$@"
