#!/usr/bin/env bash
# setup-matrix.sh (XLI-529, setup plan stage 0, ~/x/ops/setup-plan-20261201.md): one unattended run of every way a
# computer and an agent get set up, on throwaway accounts and throwaway HOMEs, against prod (https://getdatastash.com)
# and the published plugin (or a tag or candidate, as test/e2e-real.sh). It fixes nothing: it measures. A FAIL names the
# broken state from ~/x/ops/install-review-a-20261201.md (B1 = review B section 1, the fleet key).
#
# Usage:
#   test/setup-matrix.sh                  every row (Linux rows here; the Mac rows only with SM_MAC_SSH, else NOT RUN)
#   test/setup-matrix.sh --row NAME ...   only those rows (the builders' fast check: one row is 2 to 5 minutes)
#   test/setup-matrix.sh --list           the rows
#   test/setup-matrix.sh --cleanup        delete this runner's own leftover accounts (after a killed run; a normal run
#                                         does it itself, at its start and at each lane's end); never anyone else's
# Exit 0 every row run PASSES, 1 a row FAILS or the secret scan found something, 2 can't run here.
#
# What it reuses from test/e2e-real.sh (helpers copied, as test/e2e-uninstall.sh does): the launcher (the Claude login
# from E2E_CLAUDE_ENV, env only), the throwaway HOME with the plugin installed by Claude Code's own "claude plugin"
# commands, the tmux session per Claude Code session, the typed lines, the sign-in exactly as a tester signs in
# ("/datastash:install <email>", then "datastash sync CODE"), the code from datastash's selftest door (pasted from a tmux
# buffer, never on a command line), the permission-dialog rule, the code ledger, the target choice (E2E_TAG,
# E2E_CANDIDATE), and test/e2e_server.py signin to make a throwaway account. New here: lanes (one throwaway selftest
# account each, run side by side), the measured part of each row (typed lines and seconds), the own-key working check,
# the review A state of a FAIL, the table and proof file, the secret scan, and the account cleanup by the product's own
# typed uninstall.
#
# Accounts: one selftest test account per lane, made new for this run: label "sm-<run stamp>-<lane><n>" (made by the
# selftest sign-in, test/e2e_server.py signin; the email-code door only finds an account). The server keeps at most 10
# live selftest accounts for everyone on this box (other harnesses and agents use them at the same time), and has no
# list of them. So the run counts its free slots by making its lane accounts one at a time until the server answers
# too_many_accounts: the lanes run side by side within the slots it got, and the rows of a lane with no slot wait and
# run in sequence on a slot a finished lane freed (never on anyone else's account). Each lane ends by deleting its own
# account with the product's own typed "/datastash:uninstall" + "yes" from one of its signed-in throwaway computers
# (every agent, workbook, login and fleet key of that account goes with it); lane e's last row IS that delete. That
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
# sets the agent's status, all with the folder's OWN agent key (datastash api; it never uses the person's connection).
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
#   - "fresh": before each Mac row the plugin signs the user out locally (its own forget-login: keychain items and login
#     files), the user's datastash config folder and "~/datastash main" move to ~/trash/setup-matrix-<run> on the Mac,
#     and the plugin is uninstalled and installed again; the real HOME is used (a Mac HOME can't be faked: the keychain
#     and the "home folder is main" rule belong to the real user);
#   - typed lines: fed into the Mac's tmux session over ssh (send-keys), the code pasted from a Mac tmux buffer loaded
#     over ssh stdin (never a command line);
#   - the emailed code: read from the selftest door by THIS box (the door answers only the build box's address) for the
#     Mac lane's own throwaway account (label <prefix>-m);
#   - laptop sleep: every process of the Mac session (claude, its hooks, the datastash listener) is frozen with SIGSTOP
#     for SM_SLEEP_SECONDS (default 120) and thawed with SIGCONT, which stops the clock for them as sleep does; with
#     SM_MAC_NETWORK_CMD set (e.g. "networksetup -setairportnetwork en0 OTHER-SSID", run as test3 over ssh with the
#     rights that needs), the network changes while frozen. A real lid-close sleep needs a wake source the harness can't
#     give over ssh (pmset relative wake needs root); SM_MAC_SLEEP_CMD replaces the freeze with any command that sleeps
#     and wakes the Mac and returns after the wake.
# The Mac rows read the same pass rules as the Linux rows (fresh Mac: 2 lines, <= 30 s; sleep: 0 lines, working <= 60 s
# after the wake). Run them with: SM_MAC_SSH=test3@<mac> test/setup-matrix.sh --row fresh-mac --row laptop-sleep
#
# Inputs (files, never printed): E2E_CLAUDE_ENV, E2E_SELFTEST_SECRET_FILE (as test/e2e-real.sh). Options: E2E_TAG,
# E2E_CANDIDATE, E2E_MODEL (as test/e2e-real.sh), SM_OWNED (the ledger of accounts this runner made), SM_SLOT_WAIT_MIN
# (default 20: how long rows wait for a free account slot before they FAIL "no free selftest account slot"),
# SM_DEADLINE_MIN (default 25: lanes still running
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
  out="$(E2E_ACCOUNT="$1" E2E_SELFTEST_SECRET_FILE="$SECRET_FILE" E2E_SERVER_TOKEN_FILE="$RUNDIR/acquire-token.json" python3 -I "$HERE/e2e_server.py" signin 2>&1)"
  rc=$?
  if ((rc == 0)); then owned_note made "$1"; return 0; fi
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
    out="$(E2E_ACCOUNT="$ACCOUNT" E2E_SELFTEST_SECRET_FILE="$SECRET_FILE" E2E_SERVER_TOKEN_FILE="$WORK/server-token.json" python3 -I "$HERE/e2e_server.py" signin 2>&1)"
    if [[ $? -eq 0 ]]; then say "account \"$ACCOUNT\": ready"; return 0; fi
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
  hx() { ssh -o BatchMode=yes -o ConnectTimeout=20 "$SM_MAC_SSH" "PATH=$MACPATH; export PATH; $(printf '%q ' "$@")"; }
}
fexists() { hx test -e "$1"; }

# ---------------------------------------------------------------- the session helpers (from test/e2e-real.sh)
pane() { hx tmux capture-pane -t "$T" -p -J -S -3000 2>/dev/null; }
flat() { pane | tr -s ' \t\n' ' ' | tr -d '*'; }
screen() { hx tmux capture-pane -t "$T" -p -J 2>/dev/null; }
show_tail() { screen | grep -v '^[[:space:]]*$' | tail -n "${1:-14}" | mask | sed 's/^/    | /'; }
wait_until() { local end=$(( $(date +%s) + $2 )); while (( $(date +%s) < end )); do eval "$1" && return 0; sleep 0.5; done; return 1; }
type_raw() { hx tmux send-keys -t "$T" C-u; sleep 0.3; hx tmux send-keys -t "$T" C-u; sleep 0.3; hx tmux send-keys -t "$T" -l -- "$1"; sleep 0.7; hx tmux send-keys -t "$T" Enter; }
MEAS=0 LINES=0 T0="" PERMS=0
person() {  # person <line>: a line the person types; counted in the measured part of a row
  if ((MEAS)); then LINES=$((LINES + 1)); [[ -n "$T0" ]] || T0=$(date +%s); fi
  say "typed: $(mask <<<"$1")"
  type_raw "$1"
}
person_code() {  # person_code <code>: "datastash sync " typed, the code pasted from a tmux buffer (never on a command line)
  if ((MEAS)); then LINES=$((LINES + 1)); [[ -n "$T0" ]] || T0=$(date +%s); fi
  say "typed: datastash sync <code>"
  hx tmux send-keys -t "$T" C-u; sleep 0.3; hx tmux send-keys -t "$T" -l -- "datastash sync "; sleep 0.3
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
pace_codes() {  # wait until this box asked fewer than SM_CODES_PER_10MIN codes in the last 10 minutes, then note one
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
  N=$((N + 1)); T="$RUN-$N"
  if [[ "$LANE" == m ]]; then
    hx tmux new-session -d -s "$T" -x 200 -y 50 -c "$d" "env DATASTASH_DEVICE_NAME='$c' TERM=xterm-256color CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 ENABLE_CLAUDEAI_MCP_SERVERS=false claude --permission-mode default ${E2E_MODEL:+--model '$E2E_MODEL'}"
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
signin() {  # signin <id> <label> [first line]: "/datastash:install <email>", then the code from the selftest door.
  # 0 signed in; 1 failed; 3 no code came (the door had none for this email)
  local id="$1" tag="$2" first="${3:-/datastash:install $EMAIL}" code
  idle
  pace_codes || { NOTES+=("$tag: no code slot in 30 minutes (the code pace)"); return 1; }
  person "$first"
  if ! wait_until 'pane | grep -qF "Check your email for a 6-digit code"' 120; then
    say "$tag: no check-your-email line"; show_tail; SIGNIN_SAW="$(pane)"; return 1
  fi
  code="$(selftest_code)"
  [[ -n "$code" ]] || { say "$tag: the selftest door gave no code"; SIGNIN_SAW="$(pane)"; return 3; }
  idle
  person_code "$code"; code=""
  if ! wait_until "signed_in $id" 120; then
    say "$tag: not signed in after the code"; show_tail; SIGNIN_SAW="$(pane)"; return 1
  fi
  SIGNED="$SIGNED $id"
  wait_until 'pane | grep -qF "datastash: Done."' 60
  idle; sleep 2
  if pane | grep -qiE "blocked by hook"; then BLOCKED=1; say "$tag: the sign-in's result is shown under \"operation blocked by hook\" (review A 1)"; fi
  say "$tag: what the person sees after the code:"; after_typed "datastash sync " 14
  return 0
}

# ---------------------------------------------------------------- the working check (the folder's OWN agent key)
W_NAME="" W_WB="" W_WHY="" W_AT=""
agent_info() {  # agent_info <id> <folder>: "name<TAB>workbook" of the agent that folder's datastash command acts as
  dspy "$1" "$2" 'm.json.dumps(m.agent_for(m.os.path.realpath(m.os.environ["CLAUDE_PROJECT_DIR"])) or {})' | tail -n 1 \
    | python3 -I -c 'import json,sys
try:
    a = json.loads(sys.stdin.read() or "{}")
except ValueError:
    a = {}
if a.get("name") and a.get("workbook_id"):
    print(a["name"] + "\t" + a["workbook_id"])'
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
  W_NAME="" W_WB=""
  info="$(agent_info "$id" "$d")"
  if [[ -z "$info" ]]; then W_WHY="no agent: $(dsx "$id" "$d" api GET /api/v1/agent/status 2>&1 | tail -n 2 | tr -s ' \n' ' ' | cut -c1-240)"; return 1; fi
  W_NAME="${info%%$'\t'*}" W_WB="${info#*$'\t'}"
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

# ================================================================ the rows
row_fresh_linux() {  # a fresh HOME on a server, a repo folder; measured: the two sign-in lines
  local d
  make_computer fl "sm-fl" "sm-$RS-fl" || { bad "the plugin did not install"; verdict fresh-linux - -; return; }
  d="$H_fl/code/app-$RS"; trust_folder "$H_fl" "$d"
  start fl "$d" || { bad "no session"; verdict fresh-linux - -; return; }
  measure
  if ! signin fl "fresh-linux"; then bad "the sign-in did not finish" "$(state_of "?" <<<"$SIGNIN_SAW")"; verdict fresh-linux "$LINES" -; return; fi
  works fl "$d" 120 || bad "no working agent: $W_WHY" "$(state_of 16 <<<"$(pane)$W_WHY")"
  check_target 2 30 "$(secs "$T0")" 16
  stop; verdict fresh-linux "$LINES" "$(secs "$T0")"
}

row_two_agents() {  # setup: signed in from folder one; measured: a session in a second folder (0 lines); no inbox crossing
  local d1 d2 n1 w1 n2 w2 m1 m2 i1 i2
  make_computer ta "sm-ta" "sm-$RS-ta" || { bad "the plugin did not install"; verdict two-agents - -; return; }
  d1="$H_ta/code/one-$RS"; d2="$H_ta/code/two-$RS"; trust_folder "$H_ta" "$d1"; trust_folder "$H_ta" "$d2"
  start ta "$d1" || { bad "no session"; verdict two-agents - -; return; }
  signin ta "two-agents setup" || { bad "setup: the sign-in did not finish" "?"; verdict two-agents - -; return; }
  ((BLOCKED)) && NOTES+=("setup sign-in's success showed under \"operation blocked by hook\"")
  works ta "$d1" 120 || { bad "setup: the first folder has no working agent: $W_WHY" "$(state_of "?" <<<"$W_WHY")"; verdict two-agents - -; return; }
  n1="$W_NAME" w1="$W_WB"; stop
  measure
  start ta "$d2" || { bad "no session in the second folder"; verdict two-agents - -; return; }
  T0=$START_AT
  if ! works ta "$d2" 60; then
    say "no agent at the second folder's first start: the person's repair line"
    idle; person "/datastash:install"; idle
    works ta "$d2" 90 || bad "the second folder has no working agent: $W_WHY" "$(state_of 22 <<<"$(pane)$W_WHY")"
  fi
  n2="$W_NAME" w2="$W_WB"
  if [[ -n "$n2" ]]; then
    m1="smx-$RS-to2-$RANDOM" m2="smx-$RS-to1-$RANDOM"
    send_to ta "$d1" "$w1" "$n2" "cross $m1" >/dev/null; send_to ta "$d2" "$w2" "$n1" "cross $m2" >/dev/null; sleep 2
    i1="$(inbox_texts ta "$d1" "$w1")" i2="$(inbox_texts ta "$d2" "$w2")"
    grep -qF "$m1" <<<"$i2" || bad "the second agent's own inbox does not show the first agent's message" 23
    grep -qF "$m2" <<<"$i1" || bad "the first agent's own inbox does not show the second agent's message" 23
    grep -qF "$m1" <<<"$i1" && bad "the first agent reads the second agent's message as its own" 8
    grep -qF "$m2" <<<"$i2" && bad "the second agent reads the first agent's message as its own" 8
    [[ "$n1" != "$n2" ]] || bad "both folders act as the same agent \"$n1\"" 23
    works_once ta "$d1" || bad "the first agent stopped working after the second came: $W_WHY" "$(state_of 21 <<<"$W_WHY")"
  fi
  check_target 0 30 "$(secs "$T0")" 22
  stop; verdict two-agents "$LINES" "$(secs "$T0")"
}

row_main_view() {  # setup: signed in from a repo folder; measured: a new session in the person's main-view folder
  # ("~/datastash main", the folder the plugin makes for "datastash main"): it should be a working agent, 0 lines
  local d m
  make_computer mv "sm-mv" "sm-$RS-mv" || { bad "the plugin did not install"; verdict main-view - -; return; }
  d="$H_mv/code/mv-$RS"; m="$H_mv/datastash main"; trust_folder "$H_mv" "$d"; trust_folder "$H_mv" "$m" nogit
  start mv "$d" || { bad "no session"; verdict main-view - -; return; }
  signin mv "main-view setup" || { bad "setup: the sign-in did not finish" "?"; verdict main-view - -; return; }
  works mv "$d" 120 || NOTES+=("setup: the repo folder had no working agent either")
  stop
  measure
  start mv "$m" || { bad "no session in the main-view folder"; verdict main-view - -; return; }
  T0=$START_AT
  if ! works mv "$m" 45; then
    say "no agent in the main-view folder at its first start: the person's repair line"
    idle; person "/datastash:install"; idle; sleep 3
    say "what the person sees:"; after_typed "/datastash:install" 12
    works mv "$m" 60 || bad "the main-view folder has no working agent: $W_WHY" "$(state_of 6 <<<"$(pane)$W_WHY")"
  fi
  check_target 0 30 "$(secs "$T0")" 6
  stop; verdict main-view "$LINES" "$(secs "$T0")"
}

row_home_folder() {  # H1: a fresh server HOME, the sign-in typed in the home folder itself (2 lines, agent named after the
  # user); H2: a computer signed in from a repo folder, then a session in its home folder (0 extra lines)
  local u1="hm-$RS" u2="hn-$RS" d s1="-" s2="-" l1=0 l2=0 w
  make_computer h1 "$u1" "sm-$RS-h1" || { bad "the plugin did not install"; verdict home-folder - -; return; }
  trust_folder "$H_h1" "$H_h1" nogit
  start h1 "$H_h1" || { bad "no session"; verdict home-folder - -; return; }
  measure
  if signin h1 "home-folder H1"; then
    if works h1 "$H_h1" 90; then
      [[ "$W_NAME" == "$u1" ]] || bad "H1: the home folder's agent is \"$W_NAME\", not the user's name" 4
    else bad "H1: no working agent in the home folder: $W_WHY" "$(state_of 4 <<<"$(pane)$W_WHY")"; fi
  else bad "H1: the sign-in in the home folder did not finish" "$(state_of 4 <<<"$SIGNIN_SAW")"; fi
  s1="$(secs "$T0")"; l1=$LINES
  ((l1 > 2)) && bad "H1: $l1 typed lines (target 2)" 4
  [[ "$s1" != "-" ]] && ((s1 > 30)) && bad "H1: $s1 s (target 30)" 4
  ((BLOCKED)) && bad "H1: the sign-in's success shows under \"operation blocked by hook\"" 1
  w="$(web_page)"; [[ -n "$w" ]] && bad "H1: the screen sends the person to a web page: ${w#https://}" 29
  stop; BLOCKED=0
  make_computer h2 "$u2" "sm-$RS-h2" || { bad "H2: the plugin did not install"; verdict home-folder "$l1+-" "$s1/-"; return; }
  d="$H_h2/code/p-$RS"; trust_folder "$H_h2" "$d"; trust_folder "$H_h2" "$H_h2" nogit
  start h2 "$d" || { bad "H2: no session"; verdict home-folder "$l1+-" "$s1/-"; return; }
  signin h2 "home-folder H2 setup" || { bad "H2 setup: the sign-in did not finish" "?"; verdict home-folder "$l1+-" "$s1/-"; return; }
  stop
  measure
  start h2 "$H_h2" || { bad "H2: no session in the home folder"; verdict home-folder "$l1+-" "$s1/-"; return; }
  T0=$START_AT
  if ! works h2 "$H_h2" 45; then
    say "H2: no agent in the home folder at its first start: the person's repair line"
    idle; person "/datastash:install"; idle; sleep 3
    say "H2: what the person sees:"; after_typed "/datastash:install" 12
    works h2 "$H_h2" 60 || bad "H2: the home folder of a signed-in computer has no working agent: $W_WHY" "$(state_of 4 <<<"$(pane)$W_WHY")"
  fi
  s2="$(secs "$T0")"; l2=$LINES
  ((l2 > 0)) && bad "H2: the home folder of a signed-in computer needed $l2 typed line(s) (target 0)" 4
  [[ -n "$W_NAME" && "$W_NAME" != "$u2" ]] && bad "H2: the home folder's agent is \"$W_NAME\", not the user's name" 4
  w="$(web_page)"; [[ -n "$w" ]] && bad "H2: the screen sends the person to a web page: ${w#https://}" 29
  stop; verdict home-folder "$l1+$l2" "$s1/$s2"
}

row_same_folder_two_computers() {  # two computers (two HOMEs, two sign-ins), the same OS user and folder name
  local f="work-$RS" da db na nb sa sb la lb s
  make_computer ca "smdev" "sm-$RS-laptop" || { bad "the plugin did not install"; verdict same-folder-two-computers - -; return; }
  make_computer cb "smdev" "sm-$RS-desktop" || { bad "the plugin did not install"; verdict same-folder-two-computers - -; return; }
  da="$H_ca/code/$f"; db="$H_cb/code/$f"; trust_folder "$H_ca" "$da"; trust_folder "$H_cb" "$db"
  start ca "$da" || { bad "no session on computer A"; verdict same-folder-two-computers - -; return; }
  measure
  signin ca "computer A" || { bad "A: the sign-in did not finish" "?"; verdict same-folder-two-computers "$LINES" -; return; }
  works ca "$da" 90 || bad "A: no working agent: $W_WHY" "$(state_of 3 <<<"$W_WHY")"
  na="$W_NAME" sa="$(secs "$T0")" la=$LINES
  stop
  measure
  start cb "$db" || { bad "no session on computer B"; verdict same-folder-two-computers "$la+-" "$sa/-"; return; }
  signin cb "computer B" || { bad "B: the sign-in did not finish" "?"; verdict same-folder-two-computers "$la+$LINES" "$sa/-"; return; }
  works cb "$db" 90 || bad "B: no working agent: $W_WHY" "$(state_of 3 <<<"$W_WHY")"
  nb="$W_NAME" sb="$(secs "$T0")" lb=$LINES
  say "agents: A \"$na\", B \"$nb\""
  [[ -n "$na" && -n "$nb" && "$na" == "$nb" ]] && bad "both computers act as the same agent \"$na\"" 3
  [[ "$na" =~ -[0-9]+$ || "$nb" =~ -[0-9]+$ ]] && bad "a name with a number added: A \"$na\", B \"$nb\"" 3
  works_once ca "$da" || bad "A is stranded after B signed in: $W_WHY" "$(state_of 3 <<<"$W_WHY")"
  ((la > 2 || lb > 2)) && bad "typed lines A $la, B $lb (target 2 each)" 3
  for s in "$sa" "$sb"; do [[ "$s" != "-" ]] && ((s > 30)) && bad "$s s to a working agent (target 30)" 3; done
  ((BLOCKED)) && bad "the sign-in's success shows under \"operation blocked by hook\"" 1
  stop; verdict same-folder-two-computers "$la+$lb" "$sa/$sb"
}

second_try() {  # second_try <label>: the person's "datastash sync <email>" on a signed-in computer, then the code if asked
  local c
  idle; person "datastash sync $EMAIL"
  if wait_until 'flat | grep -qiE "already signed in"' 20; then say "$1: \"already signed in\""; return 0; fi
  if wait_until 'pane | grep -qF "Check your email for a 6-digit code"' 100; then
    say "$1: a new code is asked for"
    c="$(selftest_code)"; idle; [[ -n "$c" ]] && person_code "$c"; c=""
    wait_until 'pane | grep -qF "datastash: Done."' 90; idle; sleep 2
    pane | grep -qiE "blocked by hook" && BLOCKED=1
    say "$1: what the person sees:"; after_typed "datastash sync " 12
    return 2
  fi
  NOTES+=("$1: neither \"already signed in\" nor a code request on screen"); show_tail
  return 1
}
row_second_signin() {  # the 12-01 shape on one computer: sign-in 1 (setup), then the person signs in twice more in the
  # agent's folder (measured), as after a success that read as an error; a bystander agent on the same computer holds a
  # message; checks: one working agent, no extra sign-in record, no "-N", no message read from another agent's inbox
  local d b nb="" wb="" nmain wmain mb ms c ask names
  make_computer ss "sm-ss" "sm-$RS-ss" || { bad "the plugin did not install"; verdict second-signin - -; return; }
  d="$H_ss/code/s-$RS"; b="$H_ss/code/by-$RS"; trust_folder "$H_ss" "$d"; trust_folder "$H_ss" "$b"
  start ss "$d" || { bad "no session"; verdict second-signin - -; return; }
  signin ss "sign-in 1 (setup)" || { bad "setup: sign-in 1 did not finish" "?"; verdict second-signin - -; return; }
  ((BLOCKED)) && NOTES+=("sign-in 1's success showed under \"operation blocked by hook\"")
  works ss "$d" 120 || { bad "setup: no working agent after sign-in 1: $W_WHY" "$(state_of "?" <<<"$W_WHY")"; verdict second-signin - -; return; }
  nmain="$W_NAME" wmain="$W_WB"; stop
  start ss "$b" || { bad "no bystander session"; verdict second-signin - -; return; }
  if works ss "$b" 90; then nb="$W_NAME" wb="$W_WB"; else NOTES+=("the bystander folder got no agent: $W_WHY"); fi
  stop
  mb="smb-$RS-$RANDOM" ms="sms-$RS-$RANDOM"
  [[ -n "$nb" ]] && send_to ss "$b" "$wb" "$nb" "bystander note $mb" >/dev/null
  send_to ss "$d" "$wmain" "$nmain" "own note $ms" >/dev/null
  measure; BLOCKED=0
  start ss "$d" || { bad "no session for sign-in 2"; verdict second-signin - -; return; }
  second_try "sign-in 2"; [[ $? -eq 2 ]] && bad "a second sign-in on a signed-in computer asks for a new code (no \"already signed in\")" 2
  stop
  start ss "$d" || { bad "no session for sign-in 3"; verdict second-signin "$LINES" -; return; }
  second_try "sign-in 3"; [[ $? -eq 2 ]] && bad "a third sign-in asks for a new code too" 2
  ((BLOCKED)) && bad "a sign-in's success shows under \"operation blocked by hook\"" 1
  stop
  # the agent's own session after the sign-ins: the person asks it to read its inbox
  start ss "$d" || { bad "no session after the sign-ins"; verdict second-signin "$LINES" -; return; }
  idle
  ask="Read this agent's datastash inbox and reply with every message text in it, word for word."
  say "typed (the person's ordinary ask, not a setup line): $ask"; type_raw "$ask"; sleep 5; idle; sleep 2
  say "what the person sees:"; after_typed "Read this agent's datastash inbox" 20
  if [[ -n "$nb" ]] && pane | grep -qF "$mb"; then bad "the agent's session showed the bystander agent's message (read another agent's inbox)" 8; fi
  pane | grep -qF "$ms" || NOTES+=("the agent's session did not show its own message")
  works ss "$d" 60 || bad "no working agent in the folder after the sign-ins: $W_WHY" "$(state_of 2 <<<"$(pane)$W_WHY")"
  [[ -n "$W_NAME" && "$W_NAME" != "$nmain" ]] && bad "the folder now acts as \"$W_NAME\", not \"$nmain\"" 2
  [[ -n "$W_WB" && "$W_WB" != "$wmain" ]] && bad "the folder's agent has another workbook than before" 2
  if [[ -n "$W_NAME" ]]; then inbox_texts ss "$d" "$W_WB" | grep -qF "$ms" || bad "the agent's earlier message is not in its inbox" 2; fi
  c="$(computers_named ss "$d" "sm-$RS-ss")"
  if [[ -z "$c" ]]; then NOTES+=("the computers list could not be read")
  elif ((c > 1)); then bad "$c sign-in records for this one computer" 2; fi
  names="$(account_names ss "$d")"; say "the account's agents: ${names:-could not be read}"
  grep -qE "\"$nmain-[0-9]+\"" <<<"$names" && bad "an extra \"$nmain-N\" agent was made" 2
  ((LINES > 2)) && bad "$LINES typed lines for two repeated sign-ins (target 2: each is one line, no code)" 2
  stop; verdict second-signin "$LINES" "$(secs "$T0")"
}

row_restart_mid_signin() {  # the person asks for a code, the session restarts before the code is typed; the code is typed in
  # the new session (target: it finishes the sign-in with no new code)
  local d c
  make_computer rm "sm-rm" "sm-$RS-rm" || { bad "the plugin did not install"; verdict restart-mid-signin - -; return; }
  d="$H_rm/code/rm-$RS"; trust_folder "$H_rm" "$d"
  start rm "$d" || { bad "no session"; verdict restart-mid-signin - -; return; }
  measure; idle
  pace_codes || { bad "no code slot (the code pace)"; verdict restart-mid-signin - -; return; }
  person "/datastash:install $EMAIL"
  wait_until 'pane | grep -qF "Check your email for a 6-digit code"' 120 || { bad "no check-your-email line" "$(state_of "?" <<<"$(pane)")"; verdict restart-mid-signin "$LINES" -; return; }
  c="$(selftest_code)"
  [[ -n "$c" ]] || { bad "the selftest door gave no code"; verdict restart-mid-signin "$LINES" -; return; }
  say "the session restarts before the code is typed"
  kill_session rm
  start rm "$d" || { bad "no session after the restart"; verdict restart-mid-signin "$LINES" -; return; }
  idle; person_code "$c"; c=""
  if wait_until "signed_in rm" 90; then
    SIGNED="$SIGNED rm"; wait_until 'pane | grep -qF "datastash: Done."' 60; idle; sleep 2
    pane | grep -qiE "blocked by hook" && BLOCKED=1
    say "what the person sees after the code in the new session:"; after_typed "datastash sync " 12
  else
    idle; say "what the person sees after the code in the new session:"; after_typed "datastash sync " 12
    bad "the code from before the restart did not sign the computer in (a new code needed)" "$(state_of 16 <<<"$(pane)")"
    signin rm "restart-mid-signin: the person asks again" || bad "the second try did not sign in either" "?"
  fi
  works rm "$d" 120 || bad "no working agent: $W_WHY" "$(state_of 16 <<<"$(pane)$W_WHY")"
  check_target 2 30 "$(secs "$T0")" 16
  stop; verdict restart-mid-signin "$LINES" "$(secs "$T0")"
}

row_update_mid_session() {  # signed in on the previous release; while the session runs, the release lands; the next start
  # must run the new version on the first try (XLI-528). Measured: the sign-in (2 lines) to a working agent on the new copy.
  local d cat="$WORK/catalog-update" v1 v2 vs
  pinned_catalog "$cat" "$OLD_TAG" "$OLD_SHA"
  make_computer up "sm-up" "sm-$RS-up" "$cat" || { bad "the plugin did not install"; verdict update-mid-session - -; return; }
  v1="$(installed "$H_up" version)"; say "installed $v1 (the release before $TARGET_VERSION)"
  hold_self_update up
  d="$H_up/code/up-$RS"; trust_folder "$H_up" "$d"
  start up "$d" || { bad "no session"; verdict update-mid-session - -; return; }
  measure
  signin up "update-mid-session" || { bad "the sign-in did not finish" "?"; verdict update-mid-session "$LINES" -; return; }
  works up "$d" 120 || NOTES+=("no working agent on $v1 before the release")
  say "the release lands while the session runs: the catalog now pins $TARGET_REF, and the hourly check is due"
  pinned_catalog "$cat" "$TARGET_REF" "$TARGET_SHA"
  hold_self_update up 0
  idle; type_raw "Say hello in one word."; sleep 5; idle
  works_once up "$d" || NOTES+=("mid session (still $v1): $W_WHY")
  stop
  vs="$(installed "$H_up" version)"
  say "installed before the next start: $vs"
  start up "$d" || { bad "no next session"; verdict update-mid-session "$LINES" -; return; }
  sleep 5
  [[ "$vs" == "$TARGET_VERSION" ]] || bad "the next start runs $vs, not $TARGET_VERSION (the update lands only at a later start)" 9
  v2="$(installed "$H_up" version)"; say "installed after the next start: $v2"
  works up "$d" 90 || bad "no working agent after the update: $W_WHY" "$(state_of 9 <<<"$W_WHY")"
  if [[ "$vs" != "$TARGET_VERSION" ]]; then
    stop; start up "$d" || true
    [[ "$(installed "$H_up" version)" == "$TARGET_VERSION" ]] && NOTES+=("the start after that runs $TARGET_VERSION") || NOTES+=("still $(installed "$H_up" version) at the start after that")
  fi
  ((BLOCKED)) && bad "the sign-in's success shows under \"operation blocked by hook\"" 1
  stop; verdict update-mid-session "$LINES" "$(secs "$T0")"
}

row_signed_out_then_in() {  # setup: signed in, a working agent with a message in its inbox, then the person's typed
  # "datastash logout"; measured: the sign-in again (2 lines): the same agent, the same workbook, the message still there
  local d n0 w0 mk
  make_computer so "sm-so" "sm-$RS-so" || { bad "the plugin did not install"; verdict signed-out-then-in - -; return; }
  d="$H_so/code/so-$RS"; trust_folder "$H_so" "$d"
  start so "$d" || { bad "no session"; verdict signed-out-then-in - -; return; }
  signin so "signed-out-then-in setup" || { bad "setup: the sign-in did not finish" "?"; verdict signed-out-then-in - -; return; }
  works so "$d" 120 || { bad "setup: no working agent: $W_WHY" "?"; verdict signed-out-then-in - -; return; }
  n0="$W_NAME" w0="$W_WB" mk="smo-$RS-$RANDOM"
  send_to so "$d" "$w0" "$n0" "kept $mk" >/dev/null
  idle; person "datastash logout"
  wait_until '! signed_in so' 60 && say "signed out" || NOTES+=("datastash logout left the sign-in file")
  idle; say "what the person sees:"; after_typed "datastash logout" 8
  stop
  start so "$d" || { bad "no session"; verdict signed-out-then-in - -; return; }
  measure; BLOCKED=0
  signin so "signed-out-then-in: in again" || { bad "the sign-in again did not finish" "$(state_of 30 <<<"$SIGNIN_SAW")"; verdict signed-out-then-in "$LINES" -; return; }
  if works so "$d" 120; then
    [[ "$W_NAME" == "$n0" ]] || bad "the folder now acts as \"$W_NAME\", not \"$n0\"" 7
    [[ "$W_WB" == "$w0" ]] || bad "the agent's workbook changed (a new agent, its inbox left behind)" 7
    inbox_texts so "$d" "$W_WB" | grep -qF "$mk" || bad "the message from before the sign-out is not in the inbox" 7
  else bad "no working agent after signing in again: $W_WHY" "$(state_of 30 <<<"$(pane)$W_WHY")"; fi
  check_target 2 30 "$(secs "$T0")" 30
  stop; verdict signed-out-then-in "$LINES" "$(secs "$T0")"
}

put_key() {  # put_key <id> <key file>: the fleet key in that computer's datastash config folder, mode 600 (the plugin's file)
  hx mkdir -p "$(cf "$1")"; ( umask 077; cp "$2" "$(cf "$1")/fleet.key" ); chmod 600 "$(cf "$1")/fleet.key"
}
row_fleet_key() {  # the person makes a fleet key (setup); F1 a fresh machine with it in a repo folder, F2 a fresh machine's
  # home folder, F3 a machine with a stale sign-in (its login stopped on the server, its files left) and the key, in a new
  # folder. Each measured from its session start: 0 lines, a working agent <= 30 s.
  local d kf="$WORK/fleet-key.secret" f="fl$RS" out s1="-" s2="-" s3="-" st f3ok=0
  make_computer fp "sm-fp" "sm-$RS-fp" || { bad "the plugin did not install"; verdict fleet-key - -; return; }
  d="$H_fp/code/fp-$RS"; trust_folder "$H_fp" "$d"
  start fp "$d" || { bad "no session"; verdict fleet-key - -; return; }
  signin fp "fleet-key: the person's computer" || { bad "setup: the sign-in did not finish" "?"; verdict fleet-key - -; return; }
  works fp "$d" 120 || NOTES+=("setup: the person's computer had no working agent")
  idle; person "datastash fleet-key create $f"
  wait_until 'pane | grep -qE "dsfk_[A-Za-z0-9_-]{43}"' 90
  ( umask 077; pane | grep -oE "dsfk_[A-Za-z0-9_-]{43}" | tail -n 1 > "$kf" )
  idle; stop
  if [[ ! -s "$kf" ]]; then bad "setup: the fleet key was not shown" "?"; verdict fleet-key - -; return; fi
  say "setup: fleet key \"$f\" made (kept in a mode-600 file of this run; never printed)"
  measure
  # F1: a fresh machine, a repo folder
  if make_computer f1 "sm-f1" "sm-$RS-f1" && put_key f1 "$kf" && trust_folder "$H_f1" "$H_f1/code/w-$RS" && start f1 "$H_f1/code/w-$RS"; then
    T0=$START_AT
    works f1 "$H_f1/code/w-$RS" 90 || bad "F1 (fresh machine): no working agent: $W_WHY" "B1"
    s1="$(secs "$T0")"; [[ "$s1" != "-" ]] && ((s1 > 30)) && bad "F1: $s1 s (target 30)" B1
    st="$(pane | grep -F "joined the fleet" | head -n 1 | tr -s ' ')"; say "F1 screen: ${st:-no joined line}"
    stop
  else bad "F1: could not be set up" "?"; fi
  # F2: a fresh machine, the home folder
  if make_computer f2 "fn-$RS" "sm-$RS-f2" && put_key f2 "$kf" && trust_folder "$H_f2" "$H_f2" nogit && start f2 "$H_f2"; then
    T0=$START_AT
    works f2 "$H_f2" 90 || bad "F2 (home folder): no working agent (a home folder is never set up by itself, P:32119): $W_WHY" B1
    s2="$(secs "$T0")"; [[ "$s2" != "-" ]] && ((s2 > 30)) && bad "F2: $s2 s (target 30)" B1
    stop
  else bad "F2: could not be set up" "?"; fi
  # F3: a machine signed in by the emailed code, its login stopped on the server (its files left: a stale sign-in), the key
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
    works f3 "$H_f3/code/new-$RS" 90 || bad "F3 (stale sign-in): no working agent (a present login stops the key being used, P:23663): $W_WHY" B1
    s3="$(secs "$T0")"; [[ "$s3" != "-" ]] && ((s3 > 30)) && bad "F3: $s3 s (target 30)" B1
    stop
  else bad "F3: could not be set up" "?"; fi
  ((LINES > 0)) && bad "$LINES typed lines on the fleet machines (target 0)" B1
  verdict fleet-key "$LINES" "$s1/$s2/$s3"
}

row_uninstall_reinstall() {  # setup: signed in, a working agent; the person's "/datastash:uninstall" + "yes" deletes the
  # account; the plugin is installed again (Claude Code's own command); measured: signing in again with the same email
  local d rc
  make_computer ui "sm-ui" "sm-$RS-ui" || { bad "the plugin did not install"; verdict uninstall-reinstall - -; return; }
  d="$H_ui/code/ui-$RS"; trust_folder "$H_ui" "$d"
  start ui "$d" || { bad "no session"; verdict uninstall-reinstall - -; return; }
  signin ui "uninstall-reinstall setup" || { bad "setup: the sign-in did not finish" "?"; verdict uninstall-reinstall - -; return; }
  works ui "$d" 120 || NOTES+=("setup: no working agent before the uninstall")
  if ! typed_uninstall ui; then bad "setup: the typed uninstall did not say everything is deleted" "?"; verdict uninstall-reinstall - -; return; fi
  DELETED=1
  stop
  local E=(env -i PATH="$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin" HOME="$H_ui")
  "${E[@]}" "$CLAUDE_BIN" plugin marketplace add "$TARGET_CATALOG" >/dev/null 2>&1
  "${E[@]}" "$CLAUDE_BIN" plugin install datastash@datastash --scope user >/dev/null 2>&1
  [[ "$(installed "$H_ui" version)" == "$TARGET_VERSION" ]] || { bad "the plugin did not install again"; verdict uninstall-reinstall - -; return; }
  start ui "$d" || { bad "no session after the reinstall"; verdict uninstall-reinstall - -; return; }
  measure
  signin ui "reinstall: the same email"; rc=$?
  if ((rc != 0)); then
    say "what the person sees:"; after_typed "/datastash:install" 12
    if ((rc == 3)); then bad "after the uninstall the same email gets no code: the account is gone, and only the Google sign-up on the site makes one (web page: getdatastash.com sign-up)" 12
    else bad "the sign-in after the reinstall did not finish" "$(state_of 12 <<<"$SIGNIN_SAW")"; fi
  else
    works ui "$d" 120 || bad "no working agent after the reinstall: $W_WHY" "$(state_of "?" <<<"$W_WHY")"
    DELETED=0; owned_note made "$ACCOUNT"  # a new account was made after all (this run's label): the lane deletes it
  fi
  check_target 2 30 "$(secs "$T0")" 12
  stop; verdict uninstall-reinstall "$LINES" "$(secs "$T0")"
}

typed_uninstall() {  # typed_uninstall <id>: in that computer's session (already started): "/datastash:uninstall", "yes"
  idle; type_raw "/datastash:uninstall"; say "typed: /datastash:uninstall"
  wait_until 'flat | grep -qF "$UNINSTALL_Q"' 120 || { say "no uninstall question"; show_tail; return 1; }
  idle; type_raw "yes"; say "typed: yes"
  wait_until 'flat | grep -qF "Everything in datastash is deleted"' 400 || { say "the uninstall did not say everything is deleted"; show_tail; return 1; }
  say "the account \"$ACCOUNT\" is deleted (the typed uninstall's yes)"
  owned_note deleted "$ACCOUNT"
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
mac_fresh() {  # the Mac test user made fresh for a row (see the top): signed out locally, its datastash state to the trash
  local id="$1" mh cat="$TARGET_CATALOG" p
  mh="$(hx printenv HOME)"
  eval "H_$id='$mh' U_$id='$(hx id -un)' C_$id='sm-$RS-$id'"
  if [[ -n "$(installed "$mh" path)" ]]; then
    eval "CF_$id='$(dspy "$id" "$mh" 'm.CONF' | tail -n 1)'"
    dspy "$id" "$mh" 'm._forget_login()' >/dev/null
    hx mkdir -p "$mh/trash/setup-matrix-$RUN"
    p="$(cf "$id")"; [[ -n "$p" ]] && fexists "$p" && hx mv "$p" "$mh/trash/setup-matrix-$RUN/config-$id"
    fexists "$mh/datastash main" && hx mv "$mh/datastash main" "$mh/trash/setup-matrix-$RUN/main-$id"
    hx claude plugin uninstall datastash@datastash >/dev/null 2>&1
  fi
  if [[ "$FROM" == local ]]; then hx mkdir -p "/tmp/setup-matrix-$RUN"; scp -q -r "$WORK/catalog-target" "$SM_MAC_SSH:/tmp/setup-matrix-$RUN/" && cat="/tmp/setup-matrix-$RUN/catalog-target"; fi
  hx claude plugin marketplace add "$cat" >/dev/null 2>&1; hx claude plugin install datastash@datastash --scope user >/dev/null 2>&1
  eval "CF_$id='$(dspy "$id" "$mh" 'm.CONF' | tail -n 1)'"
  [[ -n "$(installed "$mh" version)" ]] || return 1
  say "$id: the Mac test user made fresh, plugin $(installed "$mh" version)"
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
    pids="$(hx bash -c "pgrep -u \$(id -u) -f 'claude|scripts/datastash' | tr '\n' ' '")"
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
  local l lane line p alive pids=() deadline=$(( t0 + ${SM_DEADLINE_MIN:-25} * 60 )) left k=0 queue=() label rc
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
      say "the deadline (${SM_DEADLINE_MIN:-25} min) passed: the lanes still running are stopped (each still deletes its own account)"
      for p in "${pids[@]}"; do kill -TERM "$p" 2>/dev/null; done
      wait_until '! { for p in "${pids[@]}"; do kill -0 "$p" 2>/dev/null && exit 0; done; exit 1; }' 600
      pids=(); continue
    fi
    sleep 10
  done
  RUN_SECONDS=$(( $(date +%s) - t0 ))
  say "===== the setup matrix ($((RUN_SECONDS / 60)) min $((RUN_SECONDS % 60)) s; the lanes' logs: $LOGDIR)"
  "${SMPY[@]}" report "$RUNDIR/results" "$PROOF" "$STAMP" "$RUN_SECONDS" "${rows[@]}"
  say "proof file: $PROOF"
}
main_cleanup() {
  trap - EXIT
  local s rc=0 sec="$RUNDIR/scan-values"
  for s in $(tmux ls -F '#{session_name}' 2>/dev/null | grep "^sm$RUNSTAMP"); do tmux kill-session -t "$s" 2>/dev/null; done
  pkill -f "$RUNDIR/" 2>/dev/null; sleep 1; pkill -9 -f "$RUNDIR/" 2>/dev/null
  # the secret scan: every file this run wrote outside its HOMEs, against the secret shapes (setup_matrix.py) and the
  # exact values of this run's fleet key, the selftest secret and the Claude login (read here, never printed)
  ( umask 077
    { cat "$RUNDIR"/*/fleet-key.secret 2>/dev/null; cat "$SECRET_FILE" 2>/dev/null
      sed -n 's/^CLAUDE_CODE_OAUTH_TOKEN=//p' "$CLAUDE_ENV" | tr -d "\"'\r"
    } | grep -oE '[A-Za-z0-9_-]{16,}' > "$sec" )
  "${SMPY[@]}" scan "$sec" "$LOGDIR" ${PROOF:+"$PROOF"} "$RUNDIR/results" || { rc=1; echo "SECRET SCAN: FAIL (the places are above; none of the text is printed)"; }
  mv "$sec" "$RUNDIR/scan-values.done" 2>/dev/null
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
