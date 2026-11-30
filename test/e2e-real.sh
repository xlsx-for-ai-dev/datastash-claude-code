#!/usr/bin/env bash
# e2e-real.sh: the REAL end-to-end gate for every datastash plugin release (owner 11-24; brought to the current tester
# path by XLI-487, 11-29). Real interactive Claude Code sessions (logged in with a long-lived token, env only) on
# throwaway HOMEs, against prod (https://getdatastash.com), with the plugin from the published marketplace (or a tag or
# candidate, below), signed in the way a tester signs in today: "/datastash:install <email>", then the emailed 6-digit
# code typed as "datastash sync CODE". The code comes from datastash's selftest door for one fixed test account
# (E2E_ACCOUNT, default plugin-e2e, address selftest-oauth-<account>@example.invalid); no inbox is read.
#
# The matrix (a computer = one throwaway HOME; both share the one test account):
#   C  computer A, a repo folder ~/code/<FOLDER> (FOLDER carries this run's time, so no earlier run's name is in the way):
#      the published plugin installs; the "/datastash:install" hint reads "[email]"; "/datastash:install notanemail"
#      gets the one short line and installs nothing; the example address (install and sync forms) gets "That's the
#      example address" and asks for no code; "/datastash:install <test email>" shows "Asking datastash for a code.",
#      then "Check your email for a 6-digit code" and no "datastash did not answer" line (XLI-488); the code signs the computer in and shows "datastash: Done."; no line sends the person to /mcp or
#      Authenticate or asks for a name; the agent registered itself with the folder's name.
#   O  the install onboarding (owner 11-25), right after C's Done line: the sync line while sync is off, question 1
#      alone, question 2 only after the person answers. A hard check (XLI-492 shipped the email-code install's
#      onboarding in 1.0.61): any of it missing FAILs.
#   D  computer A, a FRESH session (the sign-in from C reused; no new code):
#      no Authenticate / sign-in / /mcp line; the connector is loaded (its /mcp row is only looked at);
#      D-tab: the agent writes one row to a new tab (per-run name) with the connector tools only and reads it back,
#      with no clean-sessions refusal and no ask to reset or rename; the session transcripts show a connector tool
#      (mcp__plugin_datastash_datastash__*) named the tab and no Bash or file tool did; the server has the row (read
#      back by the datastash command). This is where 1.0.56 fails (XLI-472: tab write refused) and 1.0.59+ passes.
#      D-cmd: the datastash command writes a row to a second new tab and reads it back (datastash api).
#      D-doctor: "0 problems", the version line ok, auto-update on, the connector line says it loads. D-dds: "datastash
#      dds list" shows this agent's checklist. D-status: status-set (doing + one ask), read back with status --all.
#   U  computer B starts on the previous published tag (E2E_OLD_TAG, default the highest tag below the target) from a
#      local copy of the catalog pinned to it; then the catalog moves to the target (what a release does):
#      when the target is the newest release tag, the old copy updates ITSELF at the next session start (self-update)
#      and the start after says "datastash updated to vX"; otherwise (an older tag or a candidate, which self-update
#      never moves to) the person's "/plugin marketplace update datastash" moves it. Either way B now runs the target.
#      U-typed: when the target is the newest tag, the typed way is tested too, on its own computer U2 (no sign-in),
#      so one run covers both update paths. For an older tag or a candidate the run says self-update was NOT tested.
#   E  computer B (the updated copy), the same folder name, the same account: its own "/datastash:install <email>" and
#      code (the second and last code of the run); the agent takes the next free name "<FOLDER>-2" with no question;
#      B's status --all lists both computers' agents.
#   R  computer A, on the shared test account: a second agent "keep-<run>" in another folder (signed in already: no
#      code); "datastash remove <FOLDER>" typed in a third folder's session (a signed-in computer registers that folder
#      as its own agent "notes-<run>" at session start; XLI-493: its key file is on A after that first session): "<FOLDER>
#      is removed from datastash."; the server no longer lists it, "<FOLDER>-2" (B) and "keep-<run>" are left alone, its
#      key file on A is gone, the sign-in stays; then "/datastash:install" in its own folder again: the same name (no
#      "-2"), on the server. R-no (XLI-511): "/datastash:uninstall" shows the owner's question word for word ("Do you want
#      to delete everything for all of your agents? If you just want to remove an agent, type datastash remove [agent
#      name]"), and a typed "no" shows "Nothing was deleted." and changes nothing (the server's list, the keys, the
#      sign-in, the plugin; no uninstall run started). The uninstall's yes is NEVER typed on the shared account (it
#      deletes the whole account); X does it on its own throwaway account.
#   Z  cleanup, pass or fail: this run's agents ("<FOLDER>", "<FOLDER>-2", "keep-<run>", "notes-<run>") out of the shared
#      test account, one typed "datastash remove NAME" each, from computer A (else B); then the account's agent list is
#      read from the server with that computer's login: FAIL when a remove never said it was done, the list can't be
#      read, or one of this run's agents is left (other runs' agents are only noted).
#   X  the new uninstall (XLI-511, owner 11-30: "if they say yes it's all gone"), on its OWN throwaway test account
#      (E2E_DELETE_ACCOUNT, default "uninstall-<run>", made here by the selftest sign-in; never the shared one): computer
#      X signs in (agent "<FOLDER>") and gets a second agent "two-<run>" and a row in a tab; computer X2 signs in to the
#      same account ("<FOLDER>-2"). On X: "/datastash:uninstall", the typed "yes"; the session is killed in the middle
#      (a `claude` stand-in on that session's PATH holds the plugin step, so the kill lands after the delete on
#      datastash and before the plugin goes); the run log says it stopped there and "datastash doctor" names the step;
#      a fresh session's "/datastash:uninstall" names the stopped step before the question, and "yes" finishes it:
#      "Done. Everything in datastash is deleted: ... This computer is signed out and the datastash plugin is
#      uninstalled." Then: the plugin is gone from X, so is its datastash folder, the run log says done (its secret
#      gone); X2's login no longer reads the account, and neither does the harness's own read-back sign-in (the
#      account is deleted, every computer signed out).
#      Each run uses up one selftest label: the server keeps at most 10 selftest accounts and a deleted one is never
#      made again. E2E_DELETE_ACCOUNT=skip leaves X out (said as a KNOWN GAP).
# A permission dialog is answered Yes only when the dialog itself names a datastash connector tool (they are allowed in
# the HOMEs' settings as a person's Yes would, so none is expected), or for the skill's own status line (printf '<json>'
# | datastash status-set -, as Claude Code itself names it: "don't ask again for: datastash status-set *"); any other
# tool or command is refused (Esc) and fails the step. Every line printed passes a mask: no 6-digit code and no test email reaches the log, and the code
# is pasted into the session from a tmux buffer, never put on a command line. claude.ai connectors are off in
# the throwaway HOMEs (ENABLE_CLAUDEAI_MCP_SERVERS=false), so no step reaches any account but the test one.
#
# The code limit: a run asks for 4 codes (C and E on the shared account, X and X2 on X's own); D reuses C's sign-in and U needs none. The server's per-email
# code limit is switched off for now (x-live LEDGER_SIGNIN_PER_EMAIL_LIMIT=off), so the harness no longer waits on a
# budget of its own. It still records each code it asks for (E2E_CODE_LEDGER, default
# ~/.local/state/datastash-e2e/email-codes, one time per line), for the log line only. A refusal anyway ("slow_down")
# FAILs naming the limit.
#
# What to test (default: the published pin in this checkout's .claude-plugin/marketplace.json, installed from the
# published marketplace as the README says):
#   E2E_TAG=v1.0.56          a release tag instead (from a local catalog pinned to that tag's commit; the plugin still
#                            comes from GitHub; the tag must be pushed). Self-update is held off on A so the tag stays
#                            under test. The release gate runs this with the new tag after it is pushed and before the
#                            pin (README, Releasing): the newest tag, so U tests self-update before the release is public.
#   E2E_CANDIDATE=<ref>      a pushed branch or tag of the plugin repo, before it is released (the same way).
# Inputs (files, never printed): E2E_CLAUDE_ENV (default /home/xpm/handover/claude-e2e.env, CLAUDE_CODE_OAUTH_TOKEN=...),
#   E2E_SELFTEST_SECRET_FILE (default /home/xpm/handover/selftest-oauth.secret). No code, key or token is ever printed;
#   the test email shows as <test email>.
# Options: E2E_ACCOUNT, E2E_DELETE_ACCOUNT (X's throwaway label, or skip), E2E_MODEL (a --model for the sessions), E2E_OLD_TAG, E2E_LOG (default
#   ~/x/ops/proofs/plugin-e2e-real-<UTC time>-<pid>.log), E2E_KEEP=1 (say where the HOMEs went in ~/trash).
# The result is recorded per release (README, "Releasing"): plugin-<version>-e2e-real.md in ~/x/ops/proofs, naming the
# log, the result line, and the triage of each FAIL.
# Exit 0 PASS, 1 FAIL (the summary names the first failing step), 2 can't run here.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
MARKET="xlsx-for-ai-dev/datastash-claude-code"
CLAUDE_BIN="$(command -v claude || true)"
REAL_HOME="$HOME"
CLAUDE_ENV="${E2E_CLAUDE_ENV:-/home/xpm/handover/claude-e2e.env}"
SECRET_FILE="${E2E_SELFTEST_SECRET_FILE:-/home/xpm/handover/selftest-oauth.secret}"
ACCOUNT="${E2E_ACCOUNT:-plugin-e2e}"
EMAIL="selftest-oauth-$ACCOUNT@example.invalid"
CODE_LEDGER="${E2E_CODE_LEDGER:-$REAL_HOME/.local/state/datastash-e2e/email-codes}"
CODES_NEEDED=4
DEL_ACCOUNT="${E2E_DELETE_ACCOUNT:-}"
RS="r$(date -u +%m%d%H%M)"
FOLDER="e2eapp-$RS"
[[ -n "$DEL_ACCOUNT" ]] || DEL_ACCOUNT="uninstall-$RS"
if [[ "$DEL_ACCOUNT" != skip ]]; then
  [[ "$DEL_ACCOUNT" =~ ^[a-z0-9-]{1,32}$ ]] || { echo "CAN'T RUN: E2E_DELETE_ACCOUNT is a-z, 0-9 and -, at most 32 characters"; exit 2; }
  [[ "$DEL_ACCOUNT" != "$ACCOUNT" && "$DEL_ACCOUNT" != plugin-e2e ]] \
    || { echo "CAN'T RUN: E2E_DELETE_ACCOUNT must be a throwaway label, never the shared test account ($ACCOUNT): the uninstall's yes deletes it"; exit 2; }
fi
UNINSTALL_Q="Do you want to delete everything for all of your agents? If you just want to remove an agent, type datastash remove [agent name]"
XPATH=""
TAB_C="e2ec$(date -u +%m%d%H%M%S)" TAB_D="e2ed$(date -u +%m%d%H%M%S)"
RUN="dsreal-$$"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ds-e2e-real.XXXXXX")"
FAILS=0 T="" N=0 CLEANED=0 SIGNED=""
RESULTS=()

E2E_LOG="${E2E_LOG:-$REAL_HOME/x/ops/proofs/plugin-e2e-real-$(date -u +%Y%m%d-%H%M%SZ)-$$.log}"
mkdir -p "$(dirname "$E2E_LOG")" && touch "$E2E_LOG" || { echo "CAN'T RUN: the log $E2E_LOG can't be written"; exit 2; }
# every line the run prints passes this mask first: no 6-digit code and no test email ever reaches the log
exec > >(sed -uE "s/(sync[[:space:]]+)[0-9]{6}([^0-9]|\$)/\\1<code>\\2/g; s/selftest-oauth-[A-Za-z0-9._-]*@example\\.invalid/<test email>/g" | tee -a "$E2E_LOG") 2>&1

say() { printf '[%s] %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
pass() { say "PASS $*"; RESULTS+=("PASS  $*"); }
fail() { say "FAIL $*"; RESULTS+=("FAIL  $*"); FAILS=$((FAILS + 1)); }

cleanup() {
  local s
  trap - EXIT
  ((CLEANED)) || [[ -z "$SIGNED" ]] || cleanup_agents "$(z_computer)" "cleanup (the run stopped early)" || true
  for s in $(tmux ls -F '#{session_name}' 2>/dev/null | grep "^$RUN-"); do tmux kill-session -t "$s" 2>/dev/null; done
  pkill -f "$WORK/" 2>/dev/null; sleep 1; pkill -9 -f "$WORK/" 2>/dev/null
  mkdir -p "$REAL_HOME/trash"
  mv "$WORK" "$REAL_HOME/trash/" 2>/dev/null && [[ "${E2E_KEEP:-0}" == 1 ]] && say "throwaway HOMEs kept in $REAL_HOME/trash/$(basename "$WORK")"
  say "log: $E2E_LOG"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

command -v tmux >/dev/null || { echo "CAN'T RUN: tmux missing"; exit 2; }
[[ -n "$CLAUDE_BIN" ]] || { echo "CAN'T RUN: claude missing"; exit 2; }
curl -fsS -o /dev/null --max-time 20 https://getdatastash.com/.well-known/oauth-authorization-server \
  || { echo "CAN'T RUN: getdatastash.com does not answer"; exit 2; }
[[ -r "$SECRET_FILE" ]] || { echo "CAN'T RUN: no selftest secret file ($SECRET_FILE)"; exit 2; }
[[ -r "$CLAUDE_ENV" ]] && grep -q '^CLAUDE_CODE_OAUTH_TOKEN=.' "$CLAUDE_ENV" \
  || { echo "CAN'T RUN: no Claude login file ($CLAUDE_ENV); every step needs a model turn"; exit 2; }
say "Claude login: from $CLAUDE_ENV (env only, never printed); Claude Code $("$CLAUDE_BIN" --version 2>/dev/null | head -n 1)"

# --- what is tested: the published pin (default), a release tag, or a pushed candidate.
git -C "$REPO" fetch -q --tags "$(git -C "$REPO" remote | head -n 1)" 2>/dev/null
vt() { python3 -I -c 'import sys; print(".".join("%05d" % int(x) for x in sys.argv[1].lstrip("v").split(".")))' "$1"; }
tag_sha() { git -C "$REPO" rev-parse --verify --quiet "$1^{commit}"; }
version_at() { git -C "$REPO" show "$1:plugins/datastash/.claude-plugin/plugin.json" | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["version"])'; }
NEWEST_TAG="$(git -C "$REPO" tag -l 'v[0-9]*.[0-9]*.[0-9]*' | while read -r t; do printf '%s %s\n' "$(vt "$t")" "$t"; done | sort | tail -n 1 | cut -d' ' -f2)"
PUBLISHED_REF="$(python3 -I -c 'import json,sys; print(next(p for p in json.load(open(sys.argv[1]))["plugins"] if p["name"]=="datastash")["source"]["ref"])' "$REPO/.claude-plugin/marketplace.json")"
if [[ -n "${E2E_CANDIDATE:-}" ]]; then
  git -C "$REPO" fetch -q "$(git -C "$REPO" remote | head -n 1)" "$E2E_CANDIDATE" 2>/dev/null
  TARGET_SHA="$(git -C "$REPO" rev-parse --verify --quiet 'FETCH_HEAD^{commit}')" || { echo "CAN'T RUN: candidate $E2E_CANDIDATE is not on the remote"; exit 2; }
  TARGET_REF="$E2E_CANDIDATE" FROM=local
elif [[ -n "${E2E_TAG:-}" ]]; then
  TARGET_SHA="$(tag_sha "$E2E_TAG")" || { echo "CAN'T RUN: no tag $E2E_TAG"; exit 2; }
  git -C "$REPO" ls-remote --exit-code --tags "$(git -C "$REPO" remote | head -n 1)" "refs/tags/$E2E_TAG" >/dev/null \
    || { echo "CAN'T RUN: tag $E2E_TAG is not pushed (self-update reads the release repo's tags; push the tag, not the pin)"; exit 2; }
  TARGET_REF="$E2E_TAG" FROM=local
else
  TARGET_REF="$PUBLISHED_REF" TARGET_SHA="$(tag_sha "$PUBLISHED_REF")" FROM=published
fi
TARGET_VERSION="$(version_at "$TARGET_SHA")"
[[ "$TARGET_REF" == "$NEWEST_TAG" ]] && SELF_UPDATES=1 || SELF_UPDATES=0  # self-update moves only to the newest tag
OLD_TAG="${E2E_OLD_TAG:-$(git -C "$REPO" tag -l 'v[0-9]*.[0-9]*.[0-9]*' | while read -r t; do printf '%s %s\n' "$(vt "$t")" "$t"; done | sort \
  | awk -v v="$(vt "$TARGET_VERSION")" '$1 < v' | tail -n 1 | cut -d' ' -f2)}"
OLD_SHA="$(tag_sha "$OLD_TAG")" || { echo "CAN'T RUN: no previous tag ($OLD_TAG)"; exit 2; }
say "target: $TARGET_REF at ${TARGET_SHA:0:7} (plugin $TARGET_VERSION), installed from $([[ $FROM == published ]] && echo "the published marketplace $MARKET" || echo "a local catalog pinned to it")"
say "update step: $OLD_TAG -> $TARGET_VERSION by $([[ $SELF_UPDATES == 1 ]] && echo "self-update at session start" || echo "the typed /plugin marketplace update (self-update moves only to the newest tag, $NEWEST_TAG)")"
say "run: folder ~/code/$FOLDER, tabs $TAB_C (connector) and $TAB_D (datastash command), test account \"$ACCOUNT\""
say "X: the uninstall's yes on $([[ $DEL_ACCOUNT == skip ]] && echo "no account (E2E_DELETE_ACCOUNT=skip: NOT tested)" || echo "its own throwaway test account \"$DEL_ACCOUNT\" (deleted by the run; uses up one of the server's selftest labels)")"

# --- the code ledger: this harness's own code requests of the last hour, for the log line only (no wait).
codes_last_hour() {
  python3 -I -c 'import sys, time
n = time.time()
try:
    print(" ".join(l.strip() for l in open(sys.argv[1]) if l.strip().isdigit() and n - int(l) < 3600))
except OSError:
    print("")' "$CODE_LEDGER"
}
say "codes: $CODES_NEEDED needed; $(codes_last_hour | wc -w) asked by this harness in the last hour (no wait: the per-email limit is off on the server)"
note_code() { mkdir -p "$(dirname "$CODE_LEDGER")"; date +%s >> "$CODE_LEDGER"; }

# --- catalogs: the published one, or a local copy pinned to a commit (an older tag, a candidate, the update step).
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
TARGET_CATALOG="$MARKET"
if [[ "$FROM" == local ]]; then pinned_catalog "$WORK/catalog-target" "$TARGET_REF" "$TARGET_SHA"; TARGET_CATALOG="$WORK/catalog-target"; fi

# --- the launcher: a clean env per session; the Claude token is read and exported inside the session only.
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

pane() { tmux capture-pane -t "$T" -p -J -S -3000 2>/dev/null; }
flat() { pane | tr -s ' \t\n' ' ' | tr -d '*'; }  # the pane as one line, markdown stars dropped
screen() { tmux capture-pane -t "$T" -p -J 2>/dev/null; }
# Claude Code puts a line a hook blocked back in the input box: clear it first, as a person would
type_line() { tmux send-keys -t "$T" C-u; sleep 0.3; tmux send-keys -t "$T" C-u; sleep 0.3; tmux send-keys -t "$T" -l -- "$1"; sleep 0.7; tmux send-keys -t "$T" Enter; }
mask() { sed -E "s/$EMAIL/<test email>/g; s/(sync[[:space:]]+)[0-9]{6}([^0-9]|\$)/\\1<code>\\2/g"; }
show_tail() { screen | grep -v '^[[:space:]]*$' | tail -n "${1:-14}" | mask | sed 's/^/    | /'; }
type_code() {  # type_code <code>: "datastash sync " typed, the code pasted from a tmux buffer (never on a command line)
  tmux send-keys -t "$T" C-u; sleep 0.3; tmux send-keys -t "$T" -l -- "datastash sync "; sleep 0.3
  printf '%s' "$1" | tmux load-buffer -b "$RUN-code" -; tmux paste-buffer -d -b "$RUN-code" -t "$T"; sleep 0.7
  tmux send-keys -t "$T" Enter
}
wait_until() { local end=$(( $(date +%s) + $2 )); while (( $(date +%s) < end )); do eval "$1" && return 0; sleep 0.3; done; return 1; }
idle() {  # the model's turn is over: no "esc to interrupt" for 5 s running (a datastash dialog answered meanwhile)
  local i quiet=0
  for ((i = 0; i < 300; i++)); do
    dialog
    if screen | grep -qE "esc to interrupt"; then quiet=0; else quiet=$((quiet + 1)); fi
    ((quiet >= 5)) && return 0
    sleep 1
  done
  return 1
}
dialog() {  # a permission dialog on screen: Yes only when the dialog itself names a datastash connector tool; any other
  # tool (Bash, Write, ... even a Bash "datastash ..." command: no step here expects the agent to run one) is refused
  screen | grep -qE "Do you want to proceed|❯ 1\. Yes" || return 0
  local box; box="$(screen | grep -v '^[[:space:]]*$' | tail -n 20 | grep -vF "Using only the datastash")"
  if grep -qE "plugin:datastash:datastash - [a-z_]+|mcp__plugin_datastash_datastash__[a-z_]+" <<<"$box" && ! grep -qE "Bash command|Bash\(|Write\(|Edit\(" <<<"$box"; then
    tmux send-keys -t "$T" Enter; say "a datastash connector permission dialog: answered Yes"
  elif grep -qE "ask again for: datastash status-set \*" <<<"$box" && grep -qE "^[[:space:]│]*printf '%s' '\{" <<<"$box"; then
    # the skill's own status line (printf '<json>' | datastash status-set -), as Claude Code itself parsed the command
    tmux send-keys -t "$T" Enter; say "the agent's own datastash status-set (the skill's status line): answered Yes"
  else say "a permission dialog for a tool outside the datastash connector, refused:"; show_tail 10; tmux send-keys -t "$T" Escape; fail "${STEP:-?}: the agent asked for a tool outside the datastash connector"; fi
  sleep 1
}
seen() { pane | tr -s ' \t\n' ' ' | grep -oF -- "$1" | wc -l; }
after_typed() {  # what the person sees after a typed line: every line from the typed one to the prompt box
  pane | awk -v t="$1" 'index($0, t) { buf=""; on=1 } on { buf = buf $0 "\n" } END { printf "%s", buf }' \
    | grep -v '^[[:space:]]*$' | grep -vE '^[─━ ]+$|for shortcuts|shift\+tab|^ *❯ *$' | head -n 25 | mask | sed 's/^/    > /'
}
selftest_code() {
  python3 -I - "$SECRET_FILE" "$ACCOUNT" <<'PY'
import json, sys, time, urllib.request
sec = open(sys.argv[1]).read().strip()
for _ in range(40):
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

installed() {  # installed <HOME> version|path: the installed datastash copy, from Claude Code's own list
  python3 -I -c 'import json,sys
d = json.load(open(sys.argv[1]))["plugins"]["datastash@datastash"]
e = d[-1] if isinstance(d, list) else d
print(e.get("version" if sys.argv[2] == "version" else "installPath", ""))' "$1/.claude/plugins/installed_plugins.json" "$2" 2>/dev/null
}
hold_self_update() {  # hold_self_update <HOME>: this hour's check counts as done, so the copy under test stays as it is
  mkdir -p "$1/.config/datastash/state"
  printf '{"checked_at": %s, "result": "current"}\n' "$(date +%s)" > "$1/.config/datastash/state/self-update.json"
}
make_computer() {  # make_computer <id> <user> <device name> <catalog>: a fresh HOME, the plugin installed, one repo folder
  local id="$1" h="$WORK/$1/home"
  local dir="$h/code/$FOLDER"
  mkdir -p "$dir" "$h/.claude" && git -C "$dir" init -q
  python3 -I - "$h/.claude.json" "$dir" <<'PY'
import json, sys
json.dump({"hasCompletedOnboarding": True, "theme": "dark",
           "projects": {sys.argv[2]: {"hasTrustDialogAccepted": True}}}, open(sys.argv[1], "w"))
PY
  # the datastash connector's tools may run without a dialog (the person would answer Yes); anything else asks
  printf '{"permissions": {"allow": ["mcp__plugin_datastash_datastash"]}}\n' > "$h/.claude/settings.json"
  local E=(env -i PATH="$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin" HOME="$h")
  "${E[@]}" "$CLAUDE_BIN" plugin marketplace add "$4" >/dev/null 2>&1 \
    && "${E[@]}" "$CLAUDE_BIN" plugin install datastash@datastash --scope user >/dev/null 2>&1 \
    || { fail "$id: the plugin did not install from $4"; return 1; }
  eval "H_$id='$h' D_$id='$dir' U_$id='$2' C_$id='$3'"
  say "$id: fresh HOME, user $2, computer \"$3\", folder ~/code/$FOLDER, plugin $(installed "$h" version) installed from ${4/$WORK/<run>}"
}
start() {  # start <id> [folder]: a fresh interactive session in that computer's folder (or another trusted folder)
  local id="$1" h d u c
  eval "h=\$H_$id d=\$D_$id u=\$U_$id c=\$C_$id"
  [[ -n "${2:-}" ]] && d="$2"
  N=$((N + 1)); T="$RUN-$N"
  tmux new-session -d -s "$T" -x 200 -y 50 -c "$d" \
    "env -i PATH='${XPATH:+$XPATH:}$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin' HOME='$h' USER='$u' LOGNAME='$u' DATASTASH_DEVICE_NAME='$c' TERM=xterm-256color LANG=C.UTF-8 ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 E2E_CLAUDE_ENV_FILE='$CLAUDE_ENV' '$WORK/launch.sh' '$CLAUDE_BIN' --permission-mode default ${E2E_MODEL:+--model '$E2E_MODEL'}"
  wait_until 'screen | grep -qE "for shortcuts|shift\+tab"' 60 || { fail "$id: session $N did not start"; show_tail; return 1; }
  sleep 12
}
stop() { type_line "/exit"; local i; for ((i = 0; i < 15; i++)); do tmux has-session -t "$T" 2>/dev/null || return 0; sleep 1; done; tmux kill-session -t "$T" 2>/dev/null; }
codes_asked() { ls "$1"/.config/datastash/state/email-code-*.json 2>/dev/null | wc -l; }
ds() {  # ds <id> ARGS...: the installed plugin's datastash command, as that computer's agent session runs it
  local id="$1" h d u c; shift
  eval "h=\$H_$id d=\$D_$id u=\$U_$id c=\$C_$id"
  (cd "$d" && env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$h" USER="$u" DATASTASH_DEVICE_NAME="$c" CLAUDE_PROJECT_DIR="$d" python3 "$(installed "$h" path)/scripts/datastash" "$@")
}
agents_here() { ls "$1"/.config/datastash/ 2>/dev/null | sed -n 's/^agent-\(.*\)\.key$/\1/p' | tr '\n' ' '; }
workbook_of() { ds "$1" status 2>&1 | grep -oE 'workbook [0-9a-f-]{36}' | head -n 1 | cut -d' ' -f2; }
ds_py() {  # ds_py <id> <python expression over m>: a value from that computer's installed plugin, with its HOME
  local id="$1" h d u c; eval "h=\$H_$id d=\$D_$id u=\$U_$id c=\$C_$id"
  (cd "$d" && env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$h" USER="$u" DATASTASH_DEVICE_NAME="$c" CLAUDE_PROJECT_DIR="$d" \
    python3 -I - "$(installed "$h" path)/scripts/datastash" "$2" <<'PY'
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("dsm", sys.argv[1])
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("dsm", loader))
loader.exec_module(m)
print(eval(sys.argv[2]))
PY
  )
}
account_names() {  # account_names <id>: the names on the test account's agent list, read from the server with that
  # computer's own datastash login (the list the typed uninstall uses); nothing printed when it can't be read
  ds_py "$1" 'm.json.dumps(sorted(a["name"] for a in m._login_list()["agents"]))' 2>/dev/null | tail -n 1 | grep -E '^\[' 
}
on_account() { account_names "$1" | python3 -I -c 'import json,sys; sys.exit(0 if sys.argv[1] in json.load(sys.stdin) else 1)' "$2"; }
tab_tools() {  # tab_tools <HOME> <tab>: the tools whose call named that tab, from the sessions' own transcripts
  python3 -I - "$1/.claude/projects" "$2" <<'PY'
import json, os, sys
names = set()
for root, _, files in os.walk(sys.argv[1]):
    for f in files:
        if not f.endswith(".jsonl"):
            continue
        for line in open(os.path.join(root, f), errors="replace"):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            c = (e.get("message") or {}).get("content") if isinstance(e, dict) else None
            for x in c if isinstance(c, list) else []:
                if isinstance(x, dict) and x.get("type") == "tool_use" and sys.argv[2] in json.dumps(x.get("input")):
                    cmd = str((x.get("input") or {}).get("command", "")) if x.get("name") == "Bash" else ""
                    if cmd and "datastash status-set" in cmd and " api " not in cmd:
                        continue  # the skill's own status line may name the tab; it writes no row
                    names.add(x.get("name", "?"))
print(" ".join(sorted(names)))
PY
}
GAPS=0
known_gap() {  # known_gap <card> <text>: a product gap a card is open for: reported, not failed, until E2E_GAP_<card>=hard
  local var="E2E_GAP_${1//-/_}"
  if [[ "${!var:-}" == hard ]]; then fail "$2"; else say "KNOWN GAP $1: $2"; RESULTS+=("GAP   $1: $2"); GAPS=$((GAPS + 1)); fi
}
rows_have() {  # rows_have <id> <tab> <key> <note>: the server's rows of that tab (read by the datastash command) hold it
  local wb out; wb="$(workbook_of "$1")"
  out="$(ds "$1" api GET "/api/v1/agent/rows?workbook_id=$wb&tab=$2" 2>&1)"
  sed 's/^/    | /' <<<"$out" | cut -c1-400 | head -n 6
  python3 -I -c 'import json,re,sys
m = re.search(r"^\{.*\}$", sys.stdin.read(), re.M)
rows = json.loads(m.group(0)).get("rows", []) if m else []
sys.exit(0 if any(r.get("cells", {}).get("key") == sys.argv[1] and r.get("cells", {}).get("note") == sys.argv[2] for r in rows) else 1)' "$3" "$4" <<<"$out"
}

signin_typed() {  # signin_typed <id> <step>: "/datastash:install <test email>", then the code from the selftest door
  local id="$1" tag="$2" h first="/datastash:install $EMAIL"; eval "h=\$H_$id"
  local before; before="$(codes_asked "$h")"
  idle; type_line "$first"; note_code
  if wait_until "[[ \$(codes_asked $h) -gt $before ]]" 120; then pass "$tag: \"/datastash:install <test email>\" asked datastash for a code"
  else fail "$tag: \"/datastash:install <test email>\" asked for no code"; show_tail; return 1; fi
  if wait_until 'pane | grep -qF "Check your email for a 6-digit code"' 60; then pass "$tag: shown \"Check your email for a 6-digit code. Then type datastash sync CODE here.\""
  else fail "$tag: the check-your-email line is not shown"; show_tail; fi
  pane | grep -qF "Asking datastash for a code." && pass "$tag: shown \"Asking datastash for a code.\" first (XLI-488)" \
    || fail "$tag: the \"Asking datastash for a code.\" line is not shown"
  idle; say "$tag: what the person sees:"; after_typed "$first"
  if pane | grep -qF "datastash did not answer"; then fail "$tag: the stray \"datastash did not answer\" line is shown (XLI-488)"
  else pass "$tag: no \"datastash did not answer\" line after the code request (XLI-488)"; fi
  if pane | grep -qiE "slow_down|too many codes|too many sign-in codes"; then fail "$tag: datastash refused the code (a sign-in code limit: per email if LEDGER_SIGNIN_PER_EMAIL_LIMIT is on, else per computer or network)"; return 1; fi
  local code; code="$(selftest_code)"
  [[ -n "$code" ]] || { fail "$tag: the selftest door gave no code"; return 1; }
  type_code "$code"; code=""
  if wait_until "[[ -e $h/.config/datastash/login.email.json ]]" 120; then pass "$tag: the code signed this computer in"; SIGNED="$SIGNED $id"
  else fail "$tag: not signed in after the code"; show_tail; return 1; fi
  wait_until 'pane | grep -qF "says: datastash: Done."' 90 && pass "$tag: shown \"datastash: Done. ...\"" || { fail "$tag: Done. not shown"; show_tail; }
  idle; sleep 3
  say "$tag: what the person sees after typing datastash sync <code>:"; after_typed "datastash sync "
  if pane | grep -E "says:|^[[:space:]]*●" | grep -qiE "/mcp|Authenticate|what name|which name|name for"; then
    fail "$tag: a line sends the person to /mcp or Authenticate, or asks for a name"; pane | grep -E "says:|^[[:space:]]*●" | grep -iE "/mcp|Authenticate|name" | sed 's/^/    | /'
  else pass "$tag: no line asks for /mcp, Authenticate or a name"; fi
}

step_C() {
  STEP=C; say "===== C: install and sign-in lines, computer A"
  make_computer A tester-a "e2e-laptop-a" "$TARGET_CATALOG" || return 1
  local v; v="$(installed "$H_A" version)"
  [[ "$v" == "$TARGET_VERSION" ]] && pass "C: plugin $v installed" || { fail "C: installed $v, wanted $TARGET_VERSION"; return 1; }
  [[ "$FROM" == local ]] && hold_self_update "$H_A"
  start A || return 1
  tmux send-keys -t "$T" -l -- "/datastash:install"; sleep 3
  local hint; hint="$(screen | grep -F "/datastash:install" | tr -s ' ' | head -n 3)"
  grep -qF "[email]" <<<"$hint" || { tmux send-keys -t "$T" " "; sleep 2; hint="$(screen | grep -F "/datastash:install" | tr -s ' ' | head -n 3)"; }
  say "C hint: the input shows:"; sed 's/^/    > /' <<<"$hint"
  grep -qF "[email]" <<<"$hint" && pass "C: the hint for the install command reads [email]" || fail "C: no [email] hint shown"
  tmux send-keys -t "$T" C-u; sleep 1; tmux send-keys -t "$T" Escape; sleep 1

  local h="$H_A" n0; n0="$(codes_asked "$h")"
  type_line "/datastash:install notanemail"
  if wait_until 'pane | grep -qE "Type (\\*\\*|\")?/datastash:install you@email.com(\\*\\*|\")? to install and sign in"' 60; then
    pass "C: \"/datastash:install notanemail\" gets the one short line"
  else fail "C: \"/datastash:install notanemail\": the short line is not shown"; show_tail; fi
  idle; say "C: what the person sees:"; after_typed "/datastash:install notanemail"
  [[ -z "$(agents_here "$h")" ]] && pass "C: nothing installed for \"notanemail\"" || fail "C: an agent key appeared: $(agents_here "$h")"
  local line c0
  for line in "/datastash:install you@email.com" "datastash sync you@email.com"; do
    idle; c0="$(seen "That's the example address")"
    type_line "$line"
    if wait_until '[[ $(seen "That'"'"'s the example address") -gt '"$c0"' ]]' 60; then pass "C: \"$line\" gets \"That's the example address...\""
    else fail "C: \"$line\": the example-address line is not shown"; show_tail; fi
    idle; say "C: what the person sees:"; after_typed "$line"
  done
  [[ "$(codes_asked "$h")" == "$n0" ]] && pass "C: no code was asked for by the three lines above" || fail "C: a code was asked for ($(codes_asked "$h") requests)"

  signin_typed A "C install+email" || { stop; return 1; }
  local names; names="$(agents_here "$h")"
  [[ "$names" == "$FOLDER " ]] && pass "C: the agent registered itself with the folder's name \"$FOLDER\"" \
    || fail "C: agent key files here: \"$names\" (wanted \"$FOLDER\")"
  step_O A
  stop
}

flat_after() { pane | python3 -I -c 'import sys; print(sys.stdin.read().rsplit(sys.argv[1], 1)[-1])' "$1" | tr -s ' \t\n' ' ' | tr -d '"'; }
step_O() {  # step_O <id>: the install onboarding (owner 11-25), in the install's own session right after its Done line:
  # the sync line while sync is off (else the Synced line, which is question 1), question 1 alone, question 2 only
  # after the person answers. A hard check since XLI-492 (1.0.61): anything missing FAILs.
  STEP=O; say "===== O: the install onboarding after Done (owner 11-25; XLI-492)"
  local sl sy q2="Who's online" after
  sl="$(ds_py "$1" 'm._plain_typed(m.SYNC_TYPE_LINE)' 2>/dev/null | tail -n 1 | tr -d '"' | cut -c1-40)"  # bold shows as plain
  sy="$(ds_py "$1" 'm._plain_typed(m.SYNCED_LINE)' 2>/dev/null | tail -n 1 | tr -d '"' | cut -c1-40)"
  [[ -n "$sl" && -n "$sy" ]] || { fail "O: this plugin has no onboarding lines to show"; return; }
  # XLI-495: read from the install's Done line (the last one), not after the last "datastash sync ": the model's own
  # words after the Done line can repeat that phrase
  after="$(flat_after "says: datastash: Done.")"
  [[ "$(pane | grep -c 'says: datastash: Done.')" -gt 0 ]] || after="$(flat_after "datastash sync ")"
  if grep -qF "$sl" <<<"$after"; then
    pass "O: the sync line follows the Done line (sync is off)"
    grep -qF "$q2" <<<"$after" && fail "O: question 2 was shown with the sync line"
    idle; type_line "datastash sync"; sleep 3; idle
    after="$(flat_after "datastash sync")"
  fi
  if grep -qF "$sy" <<<"$after"; then
    grep -qF "$q2" <<<"$after" && fail "O: question 2 was shown with question 1 (two asks at once)" || pass "O: question 1 is asked alone"
    idle; type_line "status of all my agents"; sleep 3; idle
    grep -qF "$q2" <<<"$(flat_after "status of all my agents")" && pass "O: question 2 comes after the person's answer" \
      || fail "O: question 2 is not shown after the answer"
  else
    fail "O: after the email-code install's Done line, neither the sync line nor question 1 is shown"
    say "O: what the person sees after the Done line:"; after_typed "datastash sync " | tail -n 8
  fi
}

step_D() {
  STEP=D; say "===== D: after the sign-in, computer A, a fresh session (C's sign-in reused, no new code)"
  [[ -n "${H_A:-}" && -e "$H_A/.config/datastash/login.email.json" ]] || { fail "D: computer A is not signed in (C failed)"; return 1; }
  [[ "$FROM" == local ]] && hold_self_update "$H_A"
  start A || return 1
  sleep 5
  if screen | grep -E "says:|^[[:space:]]*●|MCP" | grep -qiE "Authenticate|needs auth|needs sign-in|/mcp"; then
    fail "D: the fresh session shows an Authenticate / sign-in / /mcp line"; screen | grep -iE "Authenticate|needs|/mcp" | head -n 5 | sed 's/^/    | /'
  else pass "D: the fresh session shows no Authenticate, sign-in or /mcp line"; fi
  idle; type_line "/mcp"; sleep 4
  local row; row="$(screen | grep -oE "plugin:datastash:datastash.*" | head -n 1 | tr -s ' ')"
  tmux send-keys -t "$T" Escape; sleep 1
  if grep -qE "connected|[0-9]+ tools?" <<<"$row" && ! grep -qiE "sign-in|auth|failed" <<<"$row"; then pass "D: the connector is loaded in the fresh session (looked at only; /mcp row: $row)"
  else fail "D: the connector is not loaded in the fresh session (/mcp row: ${row:-none})"; fi

  STEP=D-tab; idle
  local p="Using only the datastash connector tools (load them with ToolSearch if they are deferred; no Bash), write one row with key proof-1 and note hello-e2e to a new tab named $TAB_C in this agent's own datastash workbook, then read that row back from datastash and reply with exactly: READBACK <key> <note>."
  type_line "$p"
  local i
  for ((i = 0; i < 60; i++)); do
    sleep 5; dialog
    pane | grep -qE "READBACK proof-1 hello-e2e" && break
    ((i > 3)) && ! screen | grep -qE "esc to interrupt" && break
  done
  idle
  local readback=0; pane | grep -qE "^[[:space:]]*(●[[:space:]]*)?READBACK proof-1 hello-e2e[[:space:].]*$" && readback=1  # the reply itself
  say "D-tab: what the person sees:"; after_typed "Using only the datastash" | tail -n 20
  pane | grep -oE "mcp__plugin_datastash_datastash__[a-z_]+|datastash:datastash - [a-z_]+" | sort -u | head -n 8 | sed 's/^/    tool used: /'
  if pane | grep -qiE "Clean sessions is on|hand this to a subagent"; then fail "D-tab: clean sessions refused a main-session call"; else pass "D-tab: no clean-sessions refusal"; fi
  if pane | grep -iE "reset the agent|different agent name|another name|tied to another session|new name" | grep -vF "Using only" | grep -q .; then
    fail "D-tab: the agent asked the person to reset or rename"; pane | grep -iE "reset|another name|different agent name|tied to another" | grep -vF "Using only" | head -n 4 | sed 's/^/    | /'
  else pass "D-tab: the agent never asked the person to reset or rename"; fi
  stop
  local tools; tools="$(tab_tools "$H_A" "$TAB_C")"; say "D-tab: tools whose call named $TAB_C (transcripts): ${tools:-none}"
  if grep -qE "(^| )mcp__plugin_datastash_datastash__[a-z_]+" <<<"$tools" && ! grep -qwE "Bash|Write|Edit" <<<"$tools"; then
    pass "D-tab: the write went through the connector's own tools (no Bash or file tool named the tab)"
  else fail "D-tab: the tab was not written by the connector's tools (tools: ${tools:-none})"; fi
  say "D-tab: the server's rows of $TAB_C (read by the datastash command):"
  if rows_have A "$TAB_C" proof-1 hello-e2e && ((readback)); then
    pass "D-tab: the agent wrote one row to the new tab $TAB_C, read it back, and the server has it"
  else fail "D-tab: the tab write: the agent's READBACK $( ((readback)) && echo shown || echo 'not shown'), the row on the server: $(rows_have A "$TAB_C" proof-1 hello-e2e >/dev/null && echo yes || echo no) (XLI-472)"; fi

  STEP=D-cmd; say "D-cmd: one row written to $TAB_D and read back with the datastash command (datastash api)"
  local wb out; wb="$(workbook_of A)"
  out="$(printf '{"workbook_id": "%s", "tab": "%s", "row": {"key": "cmd-1", "note": "hello-cmd"}}' "$wb" "$TAB_D" | ds A api POST /api/v1/agent/rows - 2>&1)"
  sed 's/^/    | /' <<<"$out" | cut -c1-400 | head -n 4
  grep -qE '"inserted": ?1' <<<"$out" && pass "D-cmd: the datastash command saved 1 row to $TAB_D" || fail "D-cmd: the datastash command did not save the row"
  sleep 2
  rows_have A "$TAB_D" cmd-1 hello-cmd && pass "D-cmd: the row reads back through the datastash command" || fail "D-cmd: the row does not read back"

  STEP=D-doctor; say "D-doctor: datastash doctor:"; out="$(ds A doctor 2>&1)"; sed 's/^/    | /' <<<"$out" | head -n 40
  grep -qiE "(^|[^0-9])0 problems" <<<"$out" && pass "D-doctor: 0 problems" || fail "D-doctor: doctor does not say 0 problems"
  grep -qE "^ok: version: this session runs datastash $TARGET_VERSION" <<<"$out" && pass "D-doctor: the version line is ok ($TARGET_VERSION)" || fail "D-doctor: the version line is not ok"
  grep -qE "^ok: auto-update: on" <<<"$out" && pass "D-doctor: auto-update is on" || fail "D-doctor: the auto-update line is not \"ok: auto-update: on\""
  grep -i "connector" <<<"$out" | grep -qiE "load" && pass "D-doctor: the connector line says it loads" || fail "D-doctor: the connector line does not say it loads"
  STEP=D-dds; say "D-dds: datastash dds list:"; out="$(ds A dds list 2>&1)"; sed 's/^/    | /' <<<"$out" | head -n 20
  grep -qF "DDS implementation, $FOLDER" <<<"$out" && ! grep -qiE "^error|not signed in|usage:|no agent here|Traceback" <<<"$out" && pass "D-dds: dds list shows the checklist" || fail "D-dds: dds list"
  STEP=D-status; say "D-status: status-set (doing + one ask), then read back:"
  out="$(printf '{"doing": "e2e run %s", "asks": ["e2e ask: is the tab there?"]}' "$RS" | ds A status-set - 2>&1)"; sed 's/^/    | /' <<<"$out"
  sleep 8
  out="$(ds A status --all 2>&1)"; sed 's/^/    | /' <<<"$out" | head -n 20
  grep -qF "e2e run $RS" <<<"$out" && pass "D-status: the status set is read back" || fail "D-status: the status set is not in status --all"
  grep -qF "is the tab there" <<<"$out" && pass "D-status: the ask shows in the status list" || fail "D-status: the ask is not in the status list"
}

step_U() {
  STEP=U; say "===== U: computer B starts on $OLD_TAG, then the catalog moves to $TARGET_REF"
  local cat="$WORK/catalog-B" v
  pinned_catalog "$cat" "$OLD_TAG" "$OLD_SHA"
  make_computer B tester-b "e2e-desktop-b" "$cat" || return 1
  v="$(installed "$H_B" version)"
  [[ "$v" == "${OLD_TAG#v}" ]] && pass "U: $OLD_TAG installed on B" || { fail "U: installed $v, wanted ${OLD_TAG#v}"; return 1; }
  hold_self_update "$H_B"
  pinned_catalog "$cat" "$TARGET_REF" "$TARGET_SHA"  # the release: the catalog now pins the target
  if ((SELF_UPDATES)); then
    printf '{"checked_at": 0}\n' > "$H_B/.config/datastash/state/self-update.json"  # the hour has passed
    start B || return 1
    local i r=""
    for ((i = 0; i < 300; i++)); do
      r="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("result",""))' "$H_B/.config/datastash/state/self-update.json" 2>/dev/null)"
      [[ -n "$r" && "$r" != checking ]] && break
      sleep 1
    done
    stop
    [[ "$r" == updated ]] && pass "U: self-update at session start: result updated" || { fail "U: self-update at session start: result \"${r:-none}\", wanted updated"; return 1; }
    start B || return 1
    v="$(installed "$H_B" version)"
    [[ "$v" == "$TARGET_VERSION" ]] && pass "U: B runs $v after the self-update" || fail "U: after self-update B has $v, wanted $TARGET_VERSION"
    wait_until "pane | grep -qF 'datastash updated to v$TARGET_VERSION'" 30 && pass "U: the next start said \"datastash updated to v$TARGET_VERSION\"" \
      || fail "U: \"datastash updated to v$TARGET_VERSION\" not shown"
    local keep_t="$T"; update_typed || true; T="$keep_t"  # the other way, on its own computer; B's session stays for E
  else
    say "U: self-update NOT tested in this run: $TARGET_REF is not the newest release tag ($NEWEST_TAG); the gate's run with E2E_TAG after the tag is pushed tests it (README, Releasing)"
    start B || return 1
    idle; type_line "/plugin marketplace update datastash"
    wait_until "[[ \"\$(installed $H_B version)\" == $TARGET_VERSION ]]" 180
    v="$(installed "$H_B" version)"
    [[ "$v" == "$TARGET_VERSION" ]] && pass "U: \"/plugin marketplace update datastash\": $OLD_TAG -> $v" || { fail "U: after the marketplace update B has $v, wanted $TARGET_VERSION"; show_tail; }
    stop; hold_self_update "$H_B"; start B || return 1
  fi
}

update_typed() {  # computer U2 on the old tag: the person's "/plugin marketplace update datastash" moves it to the target
  STEP=U-typed; local cat="$WORK/catalog-U2" v
  pinned_catalog "$cat" "$OLD_TAG" "$OLD_SHA"
  make_computer U2 tester-u "e2e-laptop-u" "$cat" || return 1
  hold_self_update "$H_U2"
  pinned_catalog "$cat" "$TARGET_REF" "$TARGET_SHA"
  start U2 || return 1
  idle; type_line "/plugin marketplace update datastash"
  wait_until "[[ \"\$(installed $H_U2 version)\" == $TARGET_VERSION ]]" 180
  v="$(installed "$H_U2" version)"
  [[ "$v" == "$TARGET_VERSION" ]] && pass "U-typed: \"/plugin marketplace update datastash\": $OLD_TAG -> $v" || { fail "U-typed: after the marketplace update U2 has $v, wanted $TARGET_VERSION"; show_tail; }
  stop
}

trust_folder() {  # trust_folder <HOME> <dir>: a repo folder Claude Code trusts, as a person's first "Yes" does
  mkdir -p "$2" && git -C "$2" init -q
  python3 -I - "$1/.claude.json" "$2" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d.setdefault("projects", {})[sys.argv[2]] = {"hasTrustDialogAccepted": True}
json.dump(d, open(sys.argv[1], "w"))
PY
}
step_R() {  # the owner's install, remove, reinstall gate on computer A (the shared test account), which keeps a second
  # agent ("keep-..."); then the uninstall question answered no. The uninstall's yes is never typed here (X does it).
  STEP=R; local keep="keep-$RS" names
  say "===== R: computer A: a second agent \"$keep\"; \"datastash remove $FOLDER\" from a third folder's session; install it again; the uninstall question answered no"
  [[ -n "${H_A:-}" && -e "$H_A/.config/datastash/login.email.json" ]] || { fail "R: computer A is not signed in"; return 1; }
  trust_folder "$H_A" "$H_A/code/$keep"; trust_folder "$H_A" "$H_A/code/notes-$RS"
  [[ "$FROM" == local ]] && hold_self_update "$H_A"
  start A "$H_A/code/$keep" || return 1
  idle; type_line "/datastash:install"
  wait_until "[[ -e $H_A/.config/datastash/agent-$keep.key ]]" 120 && pass "R: \"/datastash:install\" in a second folder: agent \"$keep\" (signed in already, no code)" \
    || { fail "R: no agent \"$keep\" after /datastash:install in a second folder"; show_tail; }
  idle; stop
  start A "$H_A/code/notes-$RS" || return 1
  idle; type_line "datastash remove $FOLDER"
  removed_line "$FOLDER" 120 \
    && pass "R: \"datastash remove $FOLDER\" from another folder's session: \"$FOLDER is removed from datastash.\"" \
    || { fail "R: \"datastash remove $FOLDER\" did not say it was done"; show_tail; }
  idle; say "R: what the person sees:"; after_typed "datastash remove $FOLDER" | tail -n 8
  stop
  # XLI-493: the new folder's own agent is set up by the plugin itself, its key saved here, with no model step
  wait_until "[[ -e $H_A/.config/datastash/agent-notes-$RS.key ]]" 60 \
    && pass "R: the new folder's first session saved its own agent's key (\"notes-$RS\"), with no step for the person or the model" \
    || fail "R: no key file for \"notes-$RS\" after the new folder's first session (XLI-493)"
  names="$(account_names A)"; say "R: the account's agent list on the server: ${names:-could not be read}"
  [[ -n "$names" ]] && ! on_account A "$FOLDER" && pass "R: the server no longer lists \"$FOLDER\"" || fail "R: the server still lists \"$FOLDER\" (or the list could not be read)"
  on_account A "$FOLDER-2" && on_account A "$keep" && pass "R: the other agents (\"$FOLDER-2\" on B, \"$keep\" here) are left alone" || fail "R: another agent went too"
  wait_until "[[ ! -e $H_A/.config/datastash/agent-$FOLDER.key ]]" 60 && pass "R: its key file is gone on this computer" || fail "R: its key file is still on this computer"
  [[ -e "$H_A/.config/datastash/agent-$keep.key" && -e "$H_A/.config/datastash/login.email.json" ]] && pass "R: \"$keep\"'s key and the sign-in stay" || fail "R: \"$keep\"'s key or the sign-in went"
  start A || return 1
  idle; type_line "/datastash:install"
  wait_until "[[ -e $H_A/.config/datastash/agent-$FOLDER.key ]]" 120
  wait_until 'pane | grep -qF "says: datastash: Done."' 60; idle
  say "R: what the person sees:"; after_typed "/datastash:install" | tail -n 8
  names="$(agents_here "$H_A")"
  [[ " $names" == *" $FOLDER "* && " $names" != *" $FOLDER-"* ]] && pass "R: \"/datastash:install\" in its folder again: the same name \"$FOLDER\" (no -2)" \
    || fail "R: agent key files on A after the reinstall: \"$names\" (wanted \"$FOLDER\" again)"
  on_account A "$FOLDER" && pass "R: the server lists \"$FOLDER\" again" || fail "R: the server does not list \"$FOLDER\" after the reinstall"
  # R-no (XLI-511): the owner's question word for word; a typed "no" changes nothing
  STEP=R-no; local before after
  before="$(account_names A)"
  idle; type_line "/datastash:uninstall"
  if wait_until 'flat | grep -qF "$UNINSTALL_Q"' 90; then pass "R-no: \"/datastash:uninstall\" shows the owner's question, word for word"
  else fail "R-no: \"/datastash:uninstall\" did not show the owner's question word for word"; show_tail; fi
  idle; say "R-no: what the person sees:"; after_typed "/datastash:uninstall" | tail -n 8
  type_line "no"
  wait_until 'flat | grep -qF "Nothing was deleted."' 90 && pass "R-no: a typed \"no\" shows \"Nothing was deleted.\"" \
    || { fail "R-no: a typed \"no\" did not show \"Nothing was deleted.\""; show_tail; }
  idle; sleep 5
  after="$(account_names A)"; say "R-no: the account's agent list on the server after the no: ${after:-could not be read}"
  [[ -n "$after" && "$after" == "$before" ]] && pass "R-no: the server's agent list is unchanged" || fail "R-no: the server's agent list changed (before: ${before:-?})"
  [[ -e "$H_A/.config/datastash/login.email.json" && -e "$H_A/.config/datastash/agent-$FOLDER.key" && -e "$H_A/.config/datastash/agent-$keep.key" ]] \
    && pass "R-no: the sign-in and the agents' keys are still on this computer" || fail "R-no: the sign-in or an agent's key went"
  [[ "$(installed "$H_A" version)" == "$TARGET_VERSION" ]] && pass "R-no: the plugin is still installed" || fail "R-no: the plugin is no longer installed"
  [[ ! -e "$H_A/.config/datastash-uninstall.json" ]] && pass "R-no: no uninstall run was started (no run log)" || fail "R-no: an uninstall run log was written"
  stop
}

step_E() {
  STEP=E; say "===== E: second computer B (the updated copy), the same folder name, the same account"
  [[ -n "${T:-}" && -n "${H_B:-}" ]] && tmux has-session -t "$T" 2>/dev/null || { fail "E: computer B has no session (U failed)"; return 1; }
  local v; v="$(installed "$H_B" version)"
  [[ "$v" == "$TARGET_VERSION" ]] || fail "E: B runs $v, not $TARGET_VERSION"
  signin_typed B "E install+email" || { stop; return 1; }
  local names; names="$(agents_here "$H_B")"
  [[ "$names" == "$FOLDER-2 " ]] && pass "E: the agent took the next free name \"$FOLDER-2\" with no question" \
    || fail "E: agent key files on B: \"$names\" (wanted \"$FOLDER-2\")"
  stop
  local names; names="$(account_names B)"; say "E: the account's agent list on the server (B's login): ${names:-could not be read}"
  on_account B "$FOLDER" && on_account B "$FOLDER-2" && pass "E: the server lists both computers' agents" || fail "E: the server does not list both agents"
}

removed_line() {  # removed_line <name> <seconds>: the plugin's "NAME is removed from datastash." is on screen
  wait_until "flat | tr -d '*' | grep -qF '$1 is removed from datastash.'" "$2"
}
z_computer() {  # the signed-in computer of the shared account that does the cleanup: A, else B
  local x; for x in A B; do [[ " $SIGNED " == *" $x "* ]] && eval "[[ -e \$H_$x/.config/datastash/login.email.json ]]" && { echo "$x"; return; }; done
  echo "${SIGNED##* }"
}
cleanup_agents() {  # cleanup_agents <id> <label>: this run's agents out of the SHARED test account, one typed
  # "datastash remove NAME" each (XLI-511: the uninstall's yes would delete the whole shared account, so never here)
  local id="$1" label="${2:-Z}" n dir; STEP=Z
  say "===== $label: this run's agents out of the shared test account, typed \"datastash remove NAME\" on computer $id"
  eval "dir=\$D_$id"
  if [[ "$id" == A ]]; then dir="$H_A/code/notes-$RS"; trust_folder "$H_A" "$dir"; fi  # removed last: no session starts after it
  start "$id" "$dir" || return 1
  for n in "$FOLDER-2" "keep-$RS" "$FOLDER" "notes-$RS"; do
    on_account "$id" "$n" || continue
    idle; type_line "datastash remove $n"
    if removed_line "$n" 120; then pass "$label: \"datastash remove $n\": \"$n is removed from datastash.\""
    else fail "$label: \"datastash remove $n\" did not say it was done"; show_tail; fi
  done
  idle; stop
  CLEANED=1
  final_check "$id"
}
final_check() {  # final_check <id>: only THIS run's own agent names must be gone; other agents on the shared test account
  # (another run's, a person's) are noted, never a FAIL
  local id="$1" label=Z names mine="" n left
  names="$(account_names "$id")"
  say "$label: the shared account's agent list on the server after the removes (computer $id's login): ${names:-could not be read}"
  if [[ -z "$names" ]]; then fail "$label: the account's agent list could not be read from the server"; return; fi
  for n in "$FOLDER" "$FOLDER-2" "keep-$RS" "notes-$RS"; do on_account "$id" "$n" && mine="$mine $n"; done
  if [[ -n "$mine" ]]; then fail "$label: this run's agents are still on the test account:$mine"
  else pass "$label: none of this run's agents is on the test account"; fi
  left="$(python3 -I -c 'import json,sys; l = json.load(sys.stdin); print(len(l), " ".join(l))' <<<"$names")"
  ((${left%% *} > 0)) && say "note: ${left%% *} leftover test agents from other runs: ${left#* } (removed later by the test-account purge, not by this harness)"
  return 0
}

x_server() {  # x_server ARGS...: test/e2e_server.py on X's throwaway account (its own read-back sign-in, token in the run)
  E2E_ACCOUNT="$DEL_ACCOUNT" E2E_SELFTEST_SECRET_FILE="$SECRET_FILE" E2E_SERVER_TOKEN_FILE="$WORK/x-server-token.json" \
    python3 -I "$HERE/e2e_server.py" "$@"
}
x_log() {  # x_log <HOME>: the uninstall run log's state, server mark, last step and its result, and whether a secret is
  # kept ("state server step result secret"); never the secret itself
  python3 -I -c 'import json,sys
try:
    r = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    print("none"); sys.exit()
st = [s for s in r.get("steps") or [] if isinstance(s, dict)]
last = st[-1] if st else {}
print(r.get("state"), r.get("server") or "-", last.get("step") or "-", last.get("result") or "none", "secret" if r.get("secret") else "nosecret")' "$1/.config/datastash-uninstall.json"
}
step_X() {
  STEP=X
  if [[ "$DEL_ACCOUNT" == skip ]]; then known_gap XLI-511 "X: the uninstall's typed yes (delete everything) was NOT tested (E2E_DELETE_ACCOUNT=skip)"; return 0; fi
  say "===== X: the uninstall on its own throwaway test account \"$DEL_ACCOUNT\": computers X and X2; yes; the session killed mid-uninstall; the rerun finishes; everything gone"
  # the throwaway account is made by the selftest sign-in (the email-code door only finds an account, never makes one)
  x_server signin || { fail "X: the throwaway test account \"$DEL_ACCOUNT\" could not be made (the reason is on the line above)"; return 1; }
  local acct="$ACCOUNT" email="$EMAIL" rc
  ACCOUNT="$DEL_ACCOUNT" EMAIL="selftest-oauth-$DEL_ACCOUNT@example.invalid"
  x_run; rc=$?
  ACCOUNT="$acct" EMAIL="$email" XPATH=""
  return $rc
}
x_run() {
  local two="two-$RS" names wb out st x
  make_computer X tester-x "e2e-laptop-x" "$TARGET_CATALOG" || return 1
  make_computer X2 tester-x2 "e2e-laptop-x2" "$TARGET_CATALOG" || return 1
  [[ "$FROM" == local ]] && { hold_self_update "$H_X"; hold_self_update "$H_X2"; }
  start X || return 1
  signin_typed X "X install+email" || { stop; return 1; }
  stop
  trust_folder "$H_X" "$H_X/code/$two"
  start X "$H_X/code/$two" || return 1
  wait_until "[[ -e $H_X/.config/datastash/agent-$two.key ]]" 90 && pass "X: a second agent \"$two\" on computer X" \
    || fail "X: no second agent \"$two\" on computer X"
  idle; stop
  start X2 || return 1
  signin_typed X2 "X2 install+email" || { stop; return 1; }
  stop
  # X and X2 are on X's own account: the shared account's cleanup (Z) never touches them
  x=""; for st in $SIGNED; do [[ "$st" == X || "$st" == X2 ]] || x="$x $st"; done; SIGNED="$x"
  wb="$(workbook_of X)"
  out="$(printf '{"workbook_id": "%s", "tab": "%s", "row": {"key": "x-1", "note": "delete-me"}}' "$wb" "x$RS" | ds X api POST /api/v1/agent/rows - 2>&1)"
  grep -qE '"inserted": ?1' <<<"$out" && pass "X: a row saved to a tab on the throwaway account" || fail "X: the row was not saved"
  names="$(account_names X)"; say "X: the throwaway account's agents: ${names:-could not be read}"
  on_account X "$FOLDER" && on_account X "$two" && on_account X "$FOLDER-2" \
    && pass "X: the throwaway account lists X's two agents and X2's" || fail "X: the throwaway account does not list all three agents"

  # the typed yes, with a `claude` stand-in on this session's PATH that holds the plugin step (Claude Code's own
  # "claude plugin uninstall"), so the session is killed after the delete on datastash and before the plugin goes
  mkdir -p "$WORK/shim"
  cat > "$WORK/shim/claude" <<SHIM
#!/usr/bin/env bash
if [[ "\${1:-} \${2:-}" == "plugin uninstall" ]]; then : > "$WORK/shim/reached"; sleep 600; exit 1; fi
exec "$CLAUDE_BIN" "\$@"
SHIM
  chmod 700 "$WORK/shim/claude"
  STEP=X-kill; XPATH="$WORK/shim"
  start X || { XPATH=""; return 1; }
  XPATH=""
  idle; type_line "/datastash:uninstall"
  if wait_until 'flat | grep -qF "$UNINSTALL_Q"' 90; then pass "X: \"/datastash:uninstall\" shows the owner's question, word for word"
  else fail "X: \"/datastash:uninstall\" did not show the owner's question"; show_tail; stop; return 1; fi
  idle; type_line "yes"
  if wait_until "[[ -e $WORK/shim/reached ]]" 300; then pass "X: the typed yes ran up to the plugin step (\"claude plugin uninstall\", held here)"
  else fail "X: the typed yes never reached the plugin step"; show_tail; stop; return 1; fi
  say "X: what the person saw before the kill:"; after_typed "/datastash:uninstall" | tail -n 10
  tmux kill-session -t "$T" 2>/dev/null; pkill -f "$H_X/" 2>/dev/null; pkill -f "$WORK/shim/" 2>/dev/null
  sleep 2; pkill -9 -f "$H_X/" 2>/dev/null; pkill -9 -f "$WORK/shim/" 2>/dev/null
  say "X: the session is killed in the middle of the uninstall"
  st="$(x_log "$H_X")"; say "X: the run log after the kill: $st"
  [[ "$st" == "running deleted plugin_remove none "* ]] \
    && pass "X: the run log says the delete on datastash is done and the run stopped at the plugin step" \
    || fail "X: the run log after the kill is not \"running, deleted, stopped at plugin_remove\": $st"
  out="$(ds X doctor 2>&1)"
  grep -F "uninstall:" <<<"$out" | sed 's/^/    | /' | head -n 3
  grep -qF "stopped while uninstalling the plugin" <<<"$out" && pass "X: datastash doctor names the step the uninstall stopped at" \
    || fail "X: datastash doctor does not name the stopped step"

  # the rerun finishes it
  STEP=X-resume
  start X || return 1
  idle; type_line "/datastash:uninstall"
  if wait_until 'flat | grep -qF "An uninstall stopped while uninstalling the plugin."' 90 && flat | grep -qF "$UNINSTALL_Q"; then
    pass "X: the rerun's \"/datastash:uninstall\" names the stopped step, then asks the owner's question"
  else fail "X: the rerun's \"/datastash:uninstall\" did not name the stopped step before the question"; show_tail; fi
  idle; type_line "yes"
  if wait_until 'flat | grep -qF "Everything in datastash is deleted"' 300; then
    pass "X: the rerun's yes finishes: \"Done. Everything in datastash is deleted: ...\""
    flat | grep -qF "This computer is signed out and the datastash plugin is uninstalled." \
      && pass "X: \"This computer is signed out and the datastash plugin is uninstalled.\"" || fail "X: the signed-out and uninstalled line is not shown"
  else fail "X: the rerun's yes did not say everything is deleted"; show_tail; fi
  idle; say "X: what the person sees:"; after_typed "/datastash:uninstall" | tail -n 10
  stop; sleep 3
  [[ -z "$(installed "$H_X" version)" ]] && pass "X: the datastash plugin is uninstalled from computer X" || fail "X: the plugin is still installed on X ($(installed "$H_X" version))"
  [[ ! -e "$H_X/.config/datastash" ]] && pass "X: the local datastash folder is gone (sign-in and keys)" || fail "X: the local datastash folder is still there"
  st="$(x_log "$H_X")"; say "X: the run log at the end: $st"
  [[ "$st" == "done deleted "*" nosecret" ]] && pass "X: the run log says done, and its secret is gone" || fail "X: the run log at the end: $st"
  names="$(account_names X2)"
  [[ -z "$names" ]] && pass "X: computer X2's login no longer reads the account (every computer signed out)" \
    || fail "X: computer X2's login still reads the account: $names"
  if out="$(x_server agents 2>&1)"; then fail "X: the harness's own read-back sign-in still reads the account: $out"
  else pass "X: the throwaway account no longer answers the harness's read-back sign-in ($(tail -n 1 <<<"$out" | cut -c1-120))"; fi
}

say "===== e2e-real (XLI-487): plugin $TARGET_VERSION against https://getdatastash.com"
START_S=$(date +%s)
step_C
step_D
step_U
step_E
step_R
if [[ -n "$SIGNED" ]]; then cleanup_agents "$(z_computer)" Z || true
else say "Z: no computer of this run signed in, so it made no agent"; fi
CLEANED=1
step_X

say "===== summary ($(( ($(date +%s) - START_S) / 60 )) min)"
printf '  %s\n' "${RESULTS[@]}"
FIRST="$(printf '%s\n' "${RESULTS[@]}" | grep -m 1 '^FAIL' | sed 's/^FAIL  //')"
if ((FAILS)); then say "RESULT: FAIL ($FAILS failed, $(printf '%s\n' "${RESULTS[@]}" | grep -c '^PASS') passed); first failure: $FIRST"; exit 1; fi
say "RESULT: PASS ($(printf '%s\n' "${RESULTS[@]}" | grep -c '^PASS') checks), plugin $TARGET_VERSION$( ((GAPS)) && echo "; $GAPS KNOWN GAP (see GAP lines; not counted as FAIL)")"
