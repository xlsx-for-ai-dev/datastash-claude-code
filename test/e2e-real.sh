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
#      then "Check your email for a 6-digit code" and no "datastash did not answer" line (XLI-488); the code signs the computer in and shows "datastash: Signed in. Nothing more to do."; no line sends the person to /mcp or
#      Authenticate or asks for a name; XLI-513: no session of the computer called the connector's own authenticate or
#      complete_authentication tool (read from the transcripts and the pane); XLI-556: no per-agent key file, the email sign-in and the computer sign-in are
#      recorded and this folder is its folder agent (the plugin's own status and doctor words).
#   O  the install onboarding (owner 11-25), right after C's Done line: the sync line while sync is off, question 1
#      alone, question 2 only after the person answers. A hard check (XLI-492 shipped the email-code install's
#      onboarding in 1.0.61): any of it missing FAILs.
#   D  computer A, a FRESH session (the sign-in from C reused; no new code):
#      no Authenticate / sign-in / /mcp line; the connector is loaded (its /mcp row is only looked at);
#      D-tab: the agent writes one row to a new tab (per-run name) with the connector tools only and reads it back,
#      with no ask to reset or rename; the session transcripts show a connector tool
#      (mcp__plugin_datastash_datastash__*) named the tab and no Bash or file tool did; the server has the row (read
#      back by the datastash command). This is where 1.0.56 fails (XLI-472: tab write refused) and 1.0.59+ passes.
#      D-first (XLI-556): that fresh session's first connector call answers as the folder agent, never agent_id_needed.
#      The workbook read back is the folder agent's: ledger_workbook_list's agent_workbook (never `datastash status`).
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
#      code (the second and last code of the run); no per-agent key file on B, its sign-in records present; the server
#      lists both computers' agents as "<FOLDER> · e2e-laptop-a" and "<FOLDER> · e2e-desktop-b" (XLI-556 labels).
#   R  computer A, on the shared test account: a second agent "keep-<run>" in another folder (signed in already: no
#      code; listed after its first session); "datastash remove <FOLDER> · e2e-laptop-a" (the name shown) typed in a
#      third folder's session (that folder's first session makes its agent "notes-<run>", listed): "... is removed from
#      datastash."; the server no longer lists it, "<FOLDER> · e2e-desktop-b" (B) and "keep-<run>" are left alone, the
#      sign-in records stay; then a session in its own folder again: its next call makes a new agent (a new id), and the
#      label is listed again. No per-agent key file at any point (XLI-556). R-no (XLI-511): "/datastash:uninstall" shows the owner's question word for word ("Do you want
#      to delete everything for all of your agents? If you just want to remove an agent, type dds remove [agent
#      name]"), and a typed "no" shows "Nothing was deleted." and changes nothing (the server's list, the keys, the
#      sign-in, the plugin; no uninstall run started). The uninstall's yes is NEVER typed on the shared account (it
#      deletes the whole account); test/e2e-uninstall.sh does it on its own throwaway account.
#   T  (XLI-545) in R's session: every typed command as dds X and as datastash X that only reads (functions, computers,
#      fleet-key list) shows the same result line in both forms and no refusal. R-dds: "dds
#      uninstall" shows the same question as "/datastash:uninstall" and a typed "no" deletes nothing. Z types "dds remove"
#      and "datastash remove" by turns. Every other command in both forms: offline, test/test_command_table.py.
#   Z  cleanup, pass or fail: this run's agents ("<FOLDER>", "<FOLDER>-2", "keep-<run>", "notes-<run>", and their
#      "NAME · COMPUTER" labels) out of the shared test account, one typed "datastash remove NAME" each: B's labels on B
#      (a folder agent is removed only on its own computer), the rest from computer A (else B); then the account's agent list is
#      read from the server with that computer's login: FAIL when a remove never said it was done, the list can't be
#      read, or one of this run's agents is left (other runs' agents are only noted).
#   T  (XLI-577) this run's two tabs (exact names) deleted from the Agent workbook; FAIL when either is still there.
#      At the start, earlier runs' tabs of the same shape ("e2ec"/"e2ed" + 10 digits) are deleted and counted.
#   The uninstall's typed YES (delete everything) is in test/e2e-uninstall.sh, on its own throwaway account.
# A permission dialog is answered Yes only when the dialog itself names a datastash connector tool (they are allowed in
# the HOMEs' settings as a person's Yes would, so none is expected), or for the skill's own status line (printf '<json>'
# | datastash status-set -, as Claude Code itself names it: "don't ask again for: datastash status-set *"); any other
# tool or command is refused (Esc) and fails the step. Every line printed passes a mask: no 6-digit code and no test email reaches the log, and the code
# is pasted into the session from a tmux buffer, never put on a command line. claude.ai connectors are off in
# the throwaway HOMEs (ENABLE_CLAUDEAI_MCP_SERVERS=false), so no step reaches any account but the test one.
#
# The code limit: a run asks for 2 codes (C and E); D reuses C's sign-in and U needs none. The server's per-email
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
# Options: E2E_ACCOUNT, E2E_MODEL (a --model for the sessions), E2E_OLD_TAG, E2E_LOG (default
#   ~/x/ops/proofs/plugin-e2e-real-<UTC time>-<pid>.log), E2E_KEEP=1 (say where the HOMEs went in ~/trash).
# The result is recorded per release (README, "Releasing"): plugin-<version>-e2e-real.md in ~/x/ops/proofs, naming the
# log, the result line, and the triage of each FAIL.
# Exit 0 PASS, 1 FAIL (the summary names the first failing step), 2 can't run here.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# XLI-669 fix 2: every direct call of the plugin runs through e2e_fresh.py, as a person's own terminal (no Claude Code
# process above it, even when this e2e runs under an agent's Claude Code); it must be able to do that here
python3 -I "$HERE/e2e_fresh.py" true || { echo "CAN'T RUN: the e2e calls can't be run without a Claude Code process above them"; exit 2; }
REPO="$(cd "$HERE/.." && pwd)"
MARKET="xlsx-for-ai-dev/datastash-claude-code"
CLAUDE_BIN="$(command -v claude || true)"
REAL_HOME="$HOME"
CLAUDE_ENV="${E2E_CLAUDE_ENV:-/home/xpm/handover/claude-e2e.env}"
SECRET_FILE="${E2E_SELFTEST_SECRET_FILE:-/home/xpm/handover/selftest-oauth.secret}"
ACCOUNT="${E2E_ACCOUNT:-plugin-e2e}"
EMAIL="selftest-oauth-$ACCOUNT@example.invalid"
CODE_LEDGER="${E2E_CODE_LEDGER:-$REAL_HOME/.local/state/datastash-e2e/email-codes}"
CODES_NEEDED=2
RS="r$(date -u +%m%d%H%M)"
FOLDER="e2eapp-$RS"
# XLI-556: one agent per folder on the computer's sign-in; two computers sharing a folder name are labelled "FOLDER · COMPUTER"
LA="$FOLDER · e2e-laptop-a" LB="$FOLDER · e2e-desktop-b"
UNINSTALL_Q="Do you want to delete everything for all of your agents? If you just want to remove an agent, type dds remove [agent name]"
# the same words with the command in quotes: on a plain-text screen (a hook's message) the bold shows as quotes (ruling 11-30)
UNINSTALL_QQ='Do you want to delete everything for all of your agents? If you just want to remove an agent, type "dds remove [agent name]"'
TAB_C="e2ec$(date -u +%m%d%H%M%S)" TAB_D="e2ed$(date -u +%m%d%H%M%S)"
TAB_S="e2ed$(date -u -d "+1 sec" +%m%d%H%M%S)"  # XLI-687 R-share: a tab of the same shape, so cleanup and the leftover sweep take it
RUN="dsreal-$$"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ds-e2e-real.XXXXXX")"
stop_run_listeners() {  # XLI-606: stop only THIS run's own inbox listeners (python3 .../scripts/datastash listen under this run's unique "$WORK/"), before any remove: a running listener makes its folder an agent again after "dds remove"
  pkill -f "$WORK/.*scripts/datastash listen" 2>/dev/null; sleep 1; pkill -9 -f "$WORK/.*scripts/datastash listen" 2>/dev/null
}
FAILS=0 T="" N=0 CLEANED=0 SIGNED="" TABS_DROPPED=0
RESULTS=()

E2E_LOG="${E2E_LOG:-$REAL_HOME/x/ops/proofs/plugin-e2e-real-$(date -u +%Y%m%d-%H%M%SZ)-$$.log}"
mkdir -p "$(dirname "$E2E_LOG")" && touch "$E2E_LOG" || { echo "CAN'T RUN: the log $E2E_LOG can't be written"; exit 2; }
# every line the run prints passes this mask first: no 6-digit code and no test email ever reaches the log
exec > >(sed -uE "s/(sync[[:space:]]+)[0-9]{6}([^0-9]|\$)/\\1<code>\\2/g; s/selftest-oauth-[A-Za-z0-9._-]*@example\\.invalid/<test email>/g" | tee -a "$E2E_LOG") 2>&1

say() { printf '[%s] %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
pass() { say "PASS $*"; RESULTS+=("PASS  $*"); }
fail() { say "FAIL $*"; RESULTS+=("FAIL  $*"); FAILS=$((FAILS + 1)); }

srv() {  # srv ARGS...: test/e2e_server.py on the shared test account, one selftest read-back sign-in per run (no key printed)
  local tf="$WORK/server-token.json"
  [[ -r "$SECRET_FILE" ]] || return 2
  if [[ ! -s "$tf" ]]; then
    E2E_ACCOUNT="$ACCOUNT" E2E_SELFTEST_SECRET_FILE="$SECRET_FILE" E2E_SERVER_TOKEN_FILE="$tf" python3 -I "$HERE/e2e_server.py" signin >/dev/null || return 1
  fi
  E2E_ACCOUNT="$ACCOUNT" E2E_SELFTEST_SECRET_FILE="$SECRET_FILE" E2E_SERVER_TOKEN_FILE="$tf" python3 -I "$HERE/e2e_server.py" "$@"
}
drop_run_notes() {  # drop_run_notes TAG: cleanup, best effort: this run's agents' notes tabs leave the shared account's
  # Agent workbook (test/e2e_server.py drop-notes, the person's own delete), so the workbook's 200-tab cap is never reached
  local out; out="$(srv drop-notes "$1" 2>&1)"
  say "cleanup: $(printf '%s' "$out" | tail -n 1)"
}
drop_run_tabs() {  # XLI-577: this run's own two tabs ($TAB_C, $TAB_D, exact names) out of the Agent workbook, the person's
  # own delete (test/e2e_server.py drop-e2e-tabs run), after the D-tab/D-cmd checks ran; best effort, checked by step_T
  local out; out="$(srv drop-e2e-tabs run "$TAB_C" "$TAB_D" "$TAB_S" 2>&1)"; TABS_DROPPED=1
  say "cleanup: $(printf '%s' "$out" | tail -n 1)"
}
cleanup() {
  local s
  trap - EXIT
  ((CLEANED)) || [[ -z "$SIGNED" ]] || cleanup_agents "$(z_computer)" "cleanup (the run stopped early)" || true
  for s in $(tmux ls -F '#{session_name}' 2>/dev/null | grep "^$RUN-"); do tmux kill-session -t "$s" 2>/dev/null; done
  pkill -f "$WORK/" 2>/dev/null; sleep 1; pkill -9 -f "$WORK/" 2>/dev/null
  [[ -n "$RS" ]] && { drop_run_notes "$RS" || true; }
  ((TABS_DROPPED)) || drop_run_tabs || true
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
  local ilog="$WORK/$1/install.log"  # this computer's marketplace add + plugin install output, kept for a failure
  "${E[@]}" "$CLAUDE_BIN" plugin marketplace add "$4" >"$ilog" 2>&1 \
    && "${E[@]}" "$CLAUDE_BIN" plugin install datastash@datastash --scope user >>"$ilog" 2>&1 \
    || { say "$id: last lines of its install output (secrets masked):"
         tail -n 40 "$ilog" | mask | sed -E 's/((key|token|secret|password|authorization|bearer)[A-Za-z_-]*[[:space:]:="]+(bearer[[:space:]]+)?)[^[:space:]"]+/\1<masked>/Ig; s/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/<email>/g; s/[A-Za-z0-9_-]{32,}/<masked>/g; s/[0-9]{6}/<code>/g' | sed 's/^/    | /'
         fail "$id: the plugin did not install from $4"; return 1; }
  eval "H_$id='$h' D_$id='$dir' U_$id='$2' C_$id='$3'"
  say "$id: fresh HOME, user $2, computer \"$3\", folder ~/code/$FOLDER, plugin $(installed "$h" version) installed from ${4/$WORK/<run>}"
}
start() {  # start <id> [folder]: a fresh interactive session in that computer's folder (or another trusted folder)
  local id="$1" h d u c
  eval "h=\$H_$id d=\$D_$id u=\$U_$id c=\$C_$id"
  [[ -n "${2:-}" ]] && d="$2"
  N=$((N + 1)); T="$RUN-$N"
  tmux new-session -d -s "$T" -x 200 -y 50 -c "$d" \
    "env -i PATH='$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin' HOME='$h' USER='$u' LOGNAME='$u' DATASTASH_DEVICE_NAME='$c' TERM=xterm-256color LANG=C.UTF-8 ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 E2E_CLAUDE_ENV_FILE='$CLAUDE_ENV' '$WORK/launch.sh' '$CLAUDE_BIN' --permission-mode default ${E2E_MODEL:+--model '$E2E_MODEL'}"
  wait_until 'screen | grep -qE "for shortcuts|shift\+tab"' 60 || { fail "$id: session $N did not start"; show_tail; return 1; }
  sleep 12
}
stop() { type_line "/exit"; local i; for ((i = 0; i < 15; i++)); do tmux has-session -t "$T" 2>/dev/null || return 0; sleep 1; done; tmux kill-session -t "$T" 2>/dev/null; }
codes_asked() { ls "$1"/.config/datastash/state/email-code-*.json 2>/dev/null | wc -l; }
ds() {  # ds <id> ARGS...: the installed plugin's datastash command, as that computer's agent session runs it
  local id="$1" h d u c; shift
  eval "h=\$H_$id d=\$D_$id u=\$U_$id c=\$C_$id"
  (cd "$d" && python3 -I "$HERE/e2e_fresh.py" env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$h" USER="$u" DATASTASH_DEVICE_NAME="$c" CLAUDE_PROJECT_DIR="$d" python3 "$(installed "$h" path)/scripts/datastash" "$@")
}
agents_here() { ls "$1"/.config/datastash/ 2>/dev/null | sed -n 's/^agent-\(.*\)\.key$/\1/p' | tr '\n' ' '; }
workbook_of() {  # workbook_of <id>: the folder agent's workbook: ledger_workbook_list's agent_workbook, as the plugin's own
  # computer_workbook reads it on the computer's sign-in with this folder (never `datastash status`: it lists keyed agents only)
  ds_py "$1" 'm.computer_workbook(m.ComputerCall(m.os.environ["CLAUDE_PROJECT_DIR"], None))' 2>/dev/null | grep -oE '^[0-9a-f-]{36}$' | tail -n 1
}
ds_py() {  # ds_py <id> <python expression over m>: a value from that computer's installed plugin, with its HOME
  local id="$1" h d u c; eval "h=\$H_$id d=\$D_$id u=\$U_$id c=\$C_$id"
  (cd "$d" && python3 -I "$HERE/e2e_fresh.py" env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$h" USER="$u" DATASTASH_DEVICE_NAME="$c" CLAUDE_PROJECT_DIR="$d" \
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
agent_id_of() {  # agent_id_of <id> <name>: that name's agent id on the account's list (that computer's login), else nothing
  ds_py "$1" 'm.json.dumps({a["name"]: a["id"] for a in m._login_list()["agents"]})' 2>/dev/null | tail -n 1 \
    | python3 -I -c 'import json,sys; print(json.loads(sys.stdin.read() or "{}").get(sys.argv[1], ""))' "$2" 2>/dev/null
}
run_names() {  # run_names <id> [suffix]: this run's agents on the account (the plain names and their " · COMPUTER" labels),
  # one per line; with a suffix, only the labels that end with it
  account_names "$1" | python3 -I -c 'import json,sys
suf, mine = sys.argv[1], set(sys.argv[2:])
for n in json.load(sys.stdin):
    if (n in mine or n.split(" · ", 1)[0] in mine) and (not suf or n.endswith(suf)):
        print(n)' "${2:-}" "$FOLDER" "$FOLDER-2" "keep-$RS" "notes-$RS"
}
folder_label() {  # folder_label <id>: the name the plugin's own status line shows for this folder's agent (its agent_label, XLI-1096: the folder-identity label, else the basename)
  local l; l="$(ds_py "$1" 'm.agent_label(m.folder_agent_here(m.os.environ["CLAUDE_PROJECT_DIR"]))' 2>/dev/null | tail -n 1)"
  [[ -n "$l" ]] && printf '%s' "$l" || basename "$(eval "echo \$D_$1")"
}
signin_kept() {  # signin_kept <id>: in the plugin's own words: no per-agent key on this computer ("datastash status": only
  # this folder's own line, "NAME": ... this folder's agent on this computer's sign-in (no key of its own), XLI-624); signed in, and this folder is its folder agent on the computer's sign-in ("datastash
  # doctor"); the email sign-in recorded (the plugin's own record, read by its own code)
  local st doc
  st="$(ds "$1" status 2>&1)"; doc="$(ds "$1" doctor 2>&1)"
  python3 -I -c 'import re, sys
lines = [l for l in sys.stdin.read().splitlines() if l.strip()]
want = "^\"" + re.escape(sys.argv[1]) + "\": workbook [^;]+; this folder.s agent on this computer.s sign-in \\(no key of its own\\); "
sys.exit(0 if len(lines) == 1 and re.match(want, lines[0]) else 1)' "$(folder_label "$1")" <<<"$st" || { say "  status: $(head -n 2 <<<"$st" | tr '\n' ' ')"; return 1; }
  grep -q "^ok: sign-in: this computer is signed in" <<<"$doc" && grep -qE "^ok: agent: .*its folder agent on this computer's sign-in" <<<"$doc" \
    || { grep -E "^[a-z]+: (sign-in|agent):" <<<"$doc" | sed 's/^/    | /'; return 1; }
  [[ "$(ds_py "$1" 'm.os.path.exists(m.EMAIL_LOGIN_FILE) and m.computer_cred()' 2>/dev/null | tail -n 1)" == True ]]
}
first_call() {  # first_call <HOME> <text>: the first connector call of the session whose prompt holds text: "TOOL ok", or
  # "TOOL refused: ..." when its answer is an error or agent_id_needed, or "none: ..."; then a "later agent_id_needed:"
  # line when another connector answer of that session says agent_id_needed
  python3 -I - "$1/.claude/projects" "$2" <<'PY'
import json, os, sys
best = None
for root, _, files in os.walk(sys.argv[1]):
    for f in files:
        if not f.endswith(".jsonl"):
            continue
        ev = []
        for line in open(os.path.join(root, f), errors="replace"):
            try:
                ev.append(json.loads(line))
            except ValueError:
                pass
        if any(isinstance(e, dict) and e.get("type") == "user" and sys.argv[2] in json.dumps((e.get("message") or {}).get("content")) for e in ev):
            best = ev
if best is None:
    print("none: no session transcript")
    sys.exit(0)
calls, answers = [], {}
for e in best:
    c = (e.get("message") or {}).get("content") if isinstance(e, dict) else None
    for x in c if isinstance(c, list) else []:
        if not isinstance(x, dict):
            continue
        if x.get("type") == "tool_use" and str(x.get("name", "")).startswith("mcp__plugin_datastash_datastash__"):
            calls.append((x.get("id"), x["name"]))
        elif x.get("type") == "tool_result":
            answers[x.get("tool_use_id")] = (bool(x.get("is_error")), json.dumps(x.get("content")))
if not calls:
    print("none: no connector call")
    sys.exit(0)
cid, name = calls[0]
err, text = answers.get(cid, (True, "no answer"))
print(name.rsplit("__", 1)[-1] + (" refused: " + text[:200] if cid not in answers or "agent_id_needed" in text else " ok"
                                   + (" (an error answer, not agent_id_needed: " + text[:120] + ")" if err else "")))
later = [n.rsplit("__", 1)[-1] for i, n in calls[1:] if "agent_id_needed" in answers.get(i, (False, ""))[1]]
if later:
    print("later agent_id_needed: " + " ".join(later))
PY
}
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
  if wait_until 'flat | grep -qF "Check your email for a 6-digit code. Then type just the code here."' 60; then pass "$tag: shown \"Check your email for a 6-digit code. Then type just the code here.\""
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
  wait_until 'pane | grep -qF "says: datastash: Signed in. Nothing more to do."' 90 && pass "$tag: shown \"datastash: Signed in. Nothing more to do.\"" || { fail "$tag: \"Signed in. Nothing more to do.\" not shown"; show_tail; }
  idle; sleep 3
  say "$tag: what the person sees after typing datastash sync <code>:"; after_typed "datastash sync "
  if pane | grep -E "says:|^[[:space:]]*●" | grep -qiE "/mcp|Authenticate|what name|which name|name for"; then
    fail "$tag: a line sends the person to /mcp or Authenticate, or asks for a name"; pane | grep -E "says:|^[[:space:]]*●" | grep -iE "/mcp|Authenticate|name" | sed 's/^/    | /'
  else pass "$tag: no line asks for /mcp, Authenticate or a name"; fi
  # XLI-513: the model never calls the connector's own sign-in tools (authenticate, complete_authentication) in this
  # computer's sessions so far: the transcripts (every call, refused or not) and the pane (the refused-call line)
  local seen=0 got
  got="$(pane | python3 -I "$HERE/e2e_signin_calls.py" pane)" || seen=1
  got="$got"$'\n'"$(python3 -I "$HERE/e2e_signin_calls.py" transcripts "$h/.claude/projects")" || seen=1
  if [[ $seen == 0 ]]; then pass "$tag: the model called no connector sign-in tool (XLI-513)"
  else fail "$tag: the model called the connector's own sign-in tool (XLI-513)"; grep -v '^none$' <<<"$got" | grep -v '^$' | mask | sed 's/^/    | /'; fi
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
  if wait_until 'pane | grep -qE "Type (\\*\\*|\")?dds install you@email.com(\\*\\*|\")? to install and sign in"' 60; then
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
  # XLI-556: no per-agent key; the computer's one sign-in, and this folder is its agent on it
  [[ -z "$(agents_here "$h")" ]] && signin_kept A \
    && pass "C: no per-agent key files; the email sign-in and the computer sign-in are recorded; this folder is its folder agent" \
    || fail "C: per-agent key files here (\"$(agents_here "$h")\") or the sign-in records are not as wanted"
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
  after="$(flat_after "says: datastash: Signed in. Nothing more to do.")"
  [[ "$(pane | grep -c 'says: datastash: Signed in. Nothing more to do.')" -gt 0 ]] || after="$(flat_after "datastash sync ")"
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
  # D-first (XLI-556): the fresh session's first connector call answers as this folder's agent (the connector's helper sent
  # the folder from the start), never agent_id_needed; no later connector answer of the session says it either
  local fc; fc="$(first_call "$H_A" "$TAB_C")"; say "D-first: the session's first connector call: $(head -n 1 <<<"$fc")"
  if [[ "$(head -n 1 <<<"$fc")" =~ ^[a-z_]+\ ok ]] && ! grep -q "^later agent_id_needed" <<<"$fc"; then
    pass "D-first: the fresh session's first connector call answered as the folder agent (no agent_id_needed)"
  else fail "D-first: the fresh session's connector calls: $(tr '\n' ' ' <<<"$fc" | cut -c1-300)"; fi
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
  # XLI-688: a session that ran $OLD_TAG switched to the installed target, whose skills wait for /reload-plugins; the next
  # prompt hook gives the agent the new note once: stop at the nearest safe point, save, restart at once, resume.
  # The record is shaped as the old copy writes it (a live session pid and its start; B's own hooks drop a record whose
  # session ended) and the hook runs as the old copy's exec runs the target (DATASTASH_LOADED_ROOT: the copy it loaded;
  # without it the target's hook is a session that loaded the target itself, which drops the record by design)
  local hold688 old688 n1 n2; sleep 600 & hold688=$!
  old688="$(dirname "$(installed "$H_B" path)")/${OLD_TAG#v}"
  ds_py B "m.ensure_dirs() or m.write_private(m._run_version_path('e2e688'), m.json.dumps({'version': '$TARGET_VERSION', 'from': '${OLD_TAG#v}', 'loaded_root': '$old688', 'reload': ['skills'], 'at': 1, 'told': False, 'project': '$D_B', 'pid': $hold688, 'start': m._proc_start($hold688)}))" >/dev/null
  local hin="{\"session_id\": \"e2e688\", \"cwd\": \"$D_B\", \"hook_event_name\": \"UserPromptSubmit\", \"prompt\": \"hi\"}"
  hook688() { (cd "$D_B" && python3 -I "$HERE/e2e_fresh.py" env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$H_B" USER="$U_B" DATASTASH_DEVICE_NAME="$C_B" CLAUDE_PROJECT_DIR="$D_B" \
    DATASTASH_LOADED_ROOT="$old688" DATASTASH_SWITCHED_FROM="${OLD_TAG#v}" python3 "$(installed "$H_B" path)/scripts/datastash" prompt <<<"$hin" 2>/dev/null); }
  n1="$(hook688 | tr -s ' \n' ' ' | grep -cF 'stop at the nearest safe point now, save your results, status and memory')"; n2="$(hook688 | grep -cF 'nearest safe point')"
  kill "$hold688" 2>/dev/null; wait "$hold688" 2>/dev/null
  [[ "$n1" == 1 && "$n2" == 0 ]] && pass "U: after the update the agent is told once to stop at the nearest safe point, save, restart at once and resume" || fail "U: the update note to the agent: told $n1 then $n2 times, wanted 1 then 0"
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
  # agent ("keep-..."); then the uninstall question answered no. The uninstall's yes is never typed here (test/e2e-uninstall.sh does it).
  STEP=R; local keep="keep-$RS" names
  say "===== R: computer A: a second agent \"$keep\"; \"datastash remove $FOLDER\" from a third folder's session; install it again; the uninstall question answered no"
  [[ -n "${H_A:-}" && -e "$H_A/.config/datastash/login.email.json" ]] || { fail "R: computer A is not signed in"; return 1; }
  trust_folder "$H_A" "$H_A/code/$keep"; trust_folder "$H_A" "$H_A/code/notes-$RS"
  [[ "$FROM" == local ]] && hold_self_update "$H_A"
  start A "$H_A/code/$keep" || return 1
  idle; type_line "/datastash:install"
  # XLI-556: the folder's agent is made on its first call, with no key file: the server lists it after that first session
  wait_until "[[ ! -e $H_A/.config/datastash/agent-$keep.key ]] && on_account A '$keep'" 120 \
    && pass "R: \"/datastash:install\" in a second folder: the server lists its agent \"$keep\", no per-agent key file (signed in already, no code)" \
    || { fail "R: the server does not list \"$keep\" (or a per-agent key file was made) after the first session in a second folder"; show_tail; }
  idle; stop
  # the remove types the name the person is shown: A's agent is labelled "$LA" once B shares the folder name
  local old_id; old_id="$(agent_id_of A "$LA")"
  start A "$H_A/code/notes-$RS" || return 1
  idle; type_line "datastash remove $LA"
  removed_line "$LA" 120 \
    && pass "R: \"datastash remove $LA\" from another folder's session: \"$LA is removed from datastash.\"" \
    || { fail "R: \"datastash remove $LA\" did not say it was done"; show_tail; }
  idle; say "R: what the person sees:"; after_typed "datastash remove $LA" | tail -n 8
  stop
  # XLI-493 / XLI-556: the new folder's own agent is made by its first session (no key file), with no model step
  wait_until "[[ ! -e $H_A/.config/datastash/agent-notes-$RS.key ]] && on_account A 'notes-$RS'" 60 \
    && pass "R: the new folder's first session made its own agent (the server lists \"notes-$RS\"), no per-agent key file, no step for the person or the model" \
    || fail "R: the server does not list \"notes-$RS\" (or a per-agent key file was made) after the new folder's first session (XLI-493)"
  names="$(account_names A)"; say "R: the account's agent list on the server: ${names:-could not be read}"
  [[ -n "$names" ]] && ! on_account A "$FOLDER" && ! on_account A "$LA" && pass "R: the server no longer lists \"$LA\"" || fail "R: the server still lists \"$LA\" (or the list could not be read)"
  on_account A "$LB" && on_account A "$keep" && pass "R: the other agents (\"$LB\" on B, \"$keep\" here) are left alone" || fail "R: another agent went too"
  wait_until "[[ ! -e $H_A/.config/datastash/agent-$FOLDER.key ]]" 60 && pass "R: its key file is gone on this computer" || fail "R: its key file is still on this computer"
  [[ ! -e "$H_A/.config/datastash/agent-$keep.key" && -e "$H_A/.config/datastash/login.email.json" ]] && signin_kept A && on_account A "$keep" \
    && pass "R: the email sign-in and the computer sign-in stay (no per-agent key files); \"$keep\" is still listed" \
    || fail "R: the sign-in records went (or a per-agent key file appeared), or \"$keep\" is no longer listed"
  start A || return 1
  idle; type_line "/datastash:install"
  wait_until "[[ ! -e $H_A/.config/datastash/agent-$FOLDER.key ]] && on_account A '$LA'" 120
  wait_until 'flat | grep -qF "Already set up."' 60; idle  # XLI-579: signed in already: nothing registered
  say "R: what the person sees:"; after_typed "/datastash:install" | tail -n 8
  local new_id; new_id="$(agent_id_of A "$LA")"
  [[ -n "$new_id" && -n "$old_id" && "$new_id" != "$old_id" && -z "$(agents_here "$H_A")" ]] \
    && pass "R: after the remove, the folder's next call made a new agent (\"$LA\", a new id; no per-agent key file)" \
    || fail "R: the folder's next call after the remove made no new agent (id before: ${old_id:-none}, after: ${new_id:-none}; key files: \"$(agents_here "$H_A")\")"
  on_account A "$LA" && pass "R: the server lists \"$LA\" again after the reinstall" || fail "R: the server does not list \"$LA\" after the reinstall"
  # XLI-579 rule 6: negative control: the key-file check can still fail. An empty stand-in per-agent key file, placed where the
  # plugin's own key_path puts one, must be reported by agents_here; then it goes to the run's trash (never a real key)
  local standin="standin-$RS" sf; sf="$(ds_py A "m.key_path('$standin')" 2>/dev/null | tail -n 1)"
  if [[ -n "$sf" && ! -e "$sf" ]] && : > "$sf"; then
    [[ " $(agents_here "$H_A") " == *" $standin "* ]] && pass "R: negative control: a stand-in per-agent key file is reported by the key-file check" \
      || fail "R: negative control: the key-file check did not report a stand-in per-agent key file (it could never fail)"
    mkdir -p "$WORK/trash" && mv "$sf" "$WORK/trash/"
    [[ -z "$(agents_here "$H_A")" ]] || fail "R: negative control: the stand-in key file is still reported after it was moved away"
  else fail "R: negative control: could not place a stand-in per-agent key file (plugin key_path: \"${sf:-none}\")"; fi
  # R-share (XLI-687): "$keep" makes a tab and shares it with "$LA"; A's wrong read path names the read routes; A reads the
  # shared tab with GET /api/v1/agent/rows (200); a subagent of A's session reads it with ledger_rows_filter, no agent_id
  STEP=R-share; local H_K="$H_A" D_K="$H_A/code/$keep" U_K="$U_A" C_K="$C_A" wk out
  wk="$(workbook_of K)"
  printf '{"workbook_id": "%s", "tab": "%s", "row": {"key": "share-1", "note": "hello-share"}}' "$wk" "$TAB_S" | ds K api POST /api/v1/agent/rows - >/dev/null 2>&1
  out="$(ds K share "$TAB_S" --with "$LA" --workbook "$wk" 2>&1)"; sed 's/^/    | /' <<<"$out" | cut -c1-300 | head -n 4
  out="$(ds A api GET "/api/v1/agent/workbooks/$wk/tabs" 2>&1)"
  grep -q "(HTTP 404)" <<<"$out" && tail -n 1 <<<"$out" | grep -qF "Reads: GET /api/v1/agent/rows?workbook_id=ID&tab=NAME" \
    && pass "R-share: a GET 404 under /api/v1/agent/ names the read routes after the frame" || fail "R-share: no read-routes line after a GET 404"
  out="$(ds A api GET "/api/v1/agent/rows?workbook_id=$wk&tab=$TAB_S" 2>&1)"
  grep -q "(HTTP 200)" <<<"$out" && grep -q "hello-share" <<<"$out" && pass "R-share: A reads $keep's shared tab with GET /api/v1/agent/rows (200)" \
    || { fail "R-share: A's GET /api/v1/agent/rows on the shared tab"; sed 's/^/    | /' <<<"$out" | cut -c1-300 | head -n 4; }
  idle; type_line "Start one subagent (the Agent tool) and have it call the datastash connector tool ledger_rows_filter on workbook $wk, tab $TAB_S, with no agent_id (load it with ToolSearch if deferred; no Bash), then reply with exactly: SUBREAD <note of row share-1>, or SUBREAD refused <error code>."
  # the typed line itself holds "SUBREAD refused <error code>": wait for the reply only (the subagent may run in the
  # background; the main agent answers after it reports), a real error code after "refused", never the prompt's "<"
  wait_until 'dialog; pane | grep -qE "SUBREAD (hello-share|refused [A-Za-z_])"' 300; idle
  pane | grep -qE "SUBREAD hello-share" && ! pane | grep -q "agent_id_needed" \
    && pass "R-share: a subagent's ledger_rows_filter on the shared tab, no agent_id, answers its rows" || { fail "R-share: the subagent's read"; show_tail; }
  step_T
  # R-no (XLI-511): the owner's question word for word; a typed "no" changes nothing
  STEP=R-no; local before after
  before="$(account_names A)"
  idle; type_line "/datastash:uninstall"
  if wait_until 'flat | grep -qF -e "$UNINSTALL_Q" -e "$UNINSTALL_QQ"' 90; then pass "R-no: \"/datastash:uninstall\" shows the owner's question, word for word"
  else fail "R-no: \"/datastash:uninstall\" did not show the owner's question word for word"; show_tail; fi
  idle; say "R-no: what the person sees:"; after_typed "/datastash:uninstall" | tail -n 8
  type_line "no"
  wait_until 'flat | grep -qF "Nothing was deleted."' 90 && pass "R-no: a typed \"no\" shows \"Nothing was deleted.\"" \
    || { fail "R-no: a typed \"no\" did not show \"Nothing was deleted.\""; show_tail; }
  idle; sleep 5
  after="$(account_names A)"; say "R-no: the account's agent list on the server after the no: ${after:-could not be read}"
  [[ -n "$after" && "$after" == "$before" ]] && pass "R-no: the server's agent list is unchanged" || fail "R-no: the server's agent list changed (before: ${before:-?})"
  [[ -z "$(agents_here "$H_A")" ]] && signin_kept A && [[ -e "$H_A/.config/datastash/login.email.json" && ! -e "$H_A/.config/datastash/agent-$FOLDER.key" && ! -e "$H_A/.config/datastash/agent-$keep.key" ]] \
    && pass "R-no: the email sign-in and the computer sign-in are still on this computer (no per-agent key files)" \
    || fail "R-no: the sign-in records went, or a per-agent key file appeared"
  [[ "$(installed "$H_A" version)" == "$TARGET_VERSION" ]] && pass "R-no: the plugin is still installed" || fail "R-no: the plugin is no longer installed"
  [[ ! -e "$H_A/.config/datastash-uninstall.json" ]] && pass "R-no: no uninstall run was started (no run log)" || fail "R-no: an uninstall run log was written"
  # R-dds (XLI-545): "dds uninstall" works the same as the slash form: the same question, and a typed "no" changes nothing
  STEP=R-dds; local n_q n_kept; n_q=$(( $(seen "$UNINSTALL_Q") + $(seen "$UNINSTALL_QQ") )); n_kept="$(seen "Nothing was deleted.")"
  idle; type_line "dds uninstall"
  if wait_until '(( $(seen "$UNINSTALL_Q") + $(seen "$UNINSTALL_QQ") > n_q ))' 90; then pass "R-dds: \"dds uninstall\" shows the same question as \"/datastash:uninstall\", word for word"
  else fail "R-dds: \"dds uninstall\" did not show the owner's question"; show_tail; fi
  idle; type_line "no"
  wait_until '(( $(seen "Nothing was deleted.") > n_kept ))' 90 && pass "R-dds: a typed \"no\" after \"dds uninstall\" shows \"Nothing was deleted.\"" \
    || { fail "R-dds: a typed \"no\" after \"dds uninstall\" did not show \"Nothing was deleted.\""; show_tail; }
  idle; sleep 5
  after="$(account_names A)"
  [[ -n "$after" && "$after" == "$before" ]] && pass "R-dds: the server's agent list is unchanged" || fail "R-dds: the server's agent list changed"
  [[ "$(installed "$H_A" version)" == "$TARGET_VERSION" ]] && pass "R-dds: the plugin is still installed" || fail "R-dds: the plugin is no longer installed"
  stop
}

# T (XLI-545): every typed command as dds X and as datastash X gives the same result. Typed here: the commands that only
# read (safe on the shared test account), each in both forms, each answer must show the same marker line and no refusal;
# "dds uninstall" is R-dds, "dds remove NAME" and "datastash remove NAME" are both typed in Z. Every other command in
# both forms: offline, test/test_command_table.py (the one command table). A command datastash answers by BLOCKING the
# prompt (UserPromptSubmit) never puts the typed line on screen, so after_typed finds
# nothing: for those the answer compared is the whole text of the new "operation blocked by hook" box (blocked_answer),
# word for word in both forms; the others are read after the typed line, as before.
T_COMMANDS=("functions|Seeing your agents|Everything in that list is already turned on"
            "computers|Computers:"
            "fleet-key list|Fleet keys:|No fleet keys yet")
BLOCKED="operation blocked by hook"
blocked_answer() {  # the text of the last "blocked by hook" box on screen (the answer of a line datastash answered by
  # blocking the prompt), its lines joined by one space: from the line after the box's title to the next box or rule
  pane | awk -v t="$BLOCKED" 'index($0, t) { buf=""; on=1; next }
    on && (/^[[:space:]]*$/ || /^ *[●❯]/ || /^[─━ ]+$/) { on=0 } on { buf = buf $0 "\n" } END { printf "%s", buf }' \
    | sed -E 's/^[[:space:]⎿]+//; s/[[:space:]]+$//' | grep -v '^$' | tr '\n' ' ' | sed 's/ $//' | mask
}
step_T() {
  STEP=T; local row cmd marker form a b ans n_blocked
  say "T: every typed command as dds X and as datastash X (the read-only ones here; the rest offline)"
  for row in "${T_COMMANDS[@]}"; do
    cmd="${row%%|*}"; marker="${row#*|}"; a=""; b=""
    for form in datastash dds; do
      idle; n_blocked="$(seen "$BLOCKED")"; type_line "$form $cmd"
      # answered after the typed line (a Stop or model answer), or by a new blocked-prompt box (typed line not shown)
      wait_until "(( \$(seen '$BLOCKED') > n_blocked )) || after_typed '$form $cmd' | tail -n +2 | grep -qE '$marker'" 120
      idle
      if (( $(seen "$BLOCKED") > n_blocked )); then
        ans="$(blocked_answer)"; grep -qE "$marker" <<<"$ans" || ans=""
        say "T: \"$form $cmd\" answered by blocking the prompt: ${ans:-nothing}"
        grep -qE "Not done|Not run" <<<"$ans" && fail "T: \"$form $cmd\" was refused"
      else
        ans="$(after_typed "$form $cmd" | tail -n +2 | grep -m 1 -E "$marker" | tr -d '0-9' | tr -s ' ')"
        after_typed "$form $cmd" | grep -qE "Not done|Not run" && fail "T: \"$form $cmd\" was refused"
      fi
      if [[ "$form" == datastash ]]; then a="$ans"; else b="$ans"; fi
    done
    if [[ -n "$a" && "$a" == "$b" ]]; then pass "T: \"dds $cmd\" and \"datastash $cmd\" give the same result ($a)"
    else fail "T: \"dds $cmd\" and \"datastash $cmd\" differ (datastash: ${a:-nothing}; dds: ${b:-nothing})"; show_tail; fi
  done
}

step_E() {
  STEP=E; say "===== E: second computer B (the updated copy), the same folder name, the same account"
  [[ -n "${T:-}" && -n "${H_B:-}" ]] && tmux has-session -t "$T" 2>/dev/null || { fail "E: computer B has no session (U failed)"; return 1; }
  local v; v="$(installed "$H_B" version)"
  [[ "$v" == "$TARGET_VERSION" ]] || fail "E: B runs $v, not $TARGET_VERSION"
  signin_typed B "E install+email" || { stop; return 1; }
  [[ -z "$(agents_here "$H_B")" ]] && signin_kept B \
    && pass "E: no per-agent key files on B; its email sign-in and computer sign-in are recorded; this folder is its folder agent" \
    || fail "E: per-agent key files on B (\"$(agents_here "$H_B")\") or B's sign-in records are not as wanted"
  stop
  local names; names="$(account_names B)"; say "E: the account's agent list on the server (B's login): ${names:-could not be read}"
  on_account B "$LA" && on_account B "$LB" && pass "E: the server lists both computers' agents as \"$LA\" and \"$LB\"" \
    || fail "E: the server does not list both \"$LA\" and \"$LB\""
}

removed_line() {  # removed_line <name> <seconds>: the plugin's "NAME is removed from datastash." is on screen
  wait_until "flat | tr -d '*' | grep -qF -e '$1 is removed from datastash.' -e '\"$1\" is removed from datastash.'" "$2"
}
z_computer() {  # the signed-in computer of the shared account that does the cleanup: A, else B
  local x; for x in A B; do [[ " $SIGNED " == *" $x "* ]] && eval "[[ -e \$H_$x/.config/datastash/login.email.json ]]" && { echo "$x"; return; }; done
  echo "${SIGNED##* }"
}
cleanup_agents() {  # cleanup_agents <id> <label>: this run's agents out of the SHARED test account, one typed
  # "datastash remove NAME" each (XLI-511: the uninstall's yes would delete the whole shared account, so never here)
  # XLI-556: a folder agent is removed only from its own computer, so B's " · e2e-desktop-b" labels go first, typed on B
  # (when B signed in), then everything else of this run's (plain names and A's labels) on computer $id
  local id="$1" label="${2:-Z}"; STEP=Z; form=datastash
  stop_run_listeners
  if [[ "$id" != B && " $SIGNED " == *" B "* && -n "$(run_names B " · e2e-desktop-b")" ]]; then remove_on B "$label" " · e2e-desktop-b"; fi
  remove_on "$id" "$label" ""
  CLEANED=1
  final_check "$id"
}
remove_on() {  # remove_on <id> <label> <suffix>: this run's agents (only the labels ending in suffix, if given) out of the
  # shared test account, one typed remove each, in a session on that computer; the session's own folder's agent last
  local id="$1" label="$2" n dir own names=()
  say "===== $label: this run's agents out of the shared test account, typed \"datastash remove NAME\" on computer $id"
  # PM ruling 12-02: every remove is typed from one cleanup folder "e2e-cleanup" in the run's scratch dir, never from an
  # agent's own folder (a call from a folder makes that folder's agent, so that agent would come back)
  local h; eval "h=\$H_$id"; dir="$WORK/$id/e2e-cleanup"; trust_folder "$h" "$dir"
  own="$(basename "$dir")"
  start "$id" "$dir" || return 1
  mapfile -t names < <(run_names "$id" "$3" | python3 -I -c 'import sys
ns = [l.rstrip("\n") for l in sys.stdin if l.strip()]
print("\n".join(sorted(ns, key=lambda n: n.split(" · ", 1)[0] == sys.argv[1])))' "$own")
  for n in "${names[@]}"; do
    [[ -n "$n" ]] && on_account "$id" "$n" || continue
    # XLI-545: the two spellings take turns (dds remove, datastash remove): the same line either way
    [[ "$form" == datastash ]] && form=dds || form=datastash
    idle; type_line "$form remove $n"
    if removed_line "$n" 120; then pass "$label: \"$form remove $n\": \"$n is removed from datastash.\""
    else fail "$label: \"$form remove $n\" did not say it was done"; show_tail; fi
  done
  idle; stop
}
final_check() {  # final_check <id>: only THIS run's own agent names must be gone; other agents on the shared test account
  # (another run's, a person's) are noted, never a FAIL
  local id="$1" label=Z names mine="" n left
  names="$(account_names "$id")"
  say "$label: the shared account's agent list on the server after the removes (computer $id's login): ${names:-could not be read}"
  if [[ -z "$names" ]]; then fail "$label: the account's agent list could not be read from the server"; return; fi
  mine="$(run_names "$id" | tr '\n' ',' | sed 's/,$//')"  # the plain names and their " · COMPUTER" labels (XLI-556)
  if [[ -n "$mine" ]]; then fail "$label: this run's agents are still on the test account: $mine"
  else pass "$label: none of this run's agents is on the test account"; fi
  # cleanup agents stay until XLI-557b; then cleanup runs as dds main (makes no agent) and the check goes back to zero left
  say "$label: this run's cleanup agents left (allowed, exact labels only): $(python3 -I -c 'import json,sys
print(", ".join(n for n in json.load(sys.stdin) if n in ("e2e-cleanup · e2e-laptop-a", "e2e-cleanup · e2e-desktop-b")) or "none")' <<<"$names")"
  left="$(python3 -I -c 'import json,sys; l = json.load(sys.stdin); print(len(l), " ".join(l))' <<<"$names")"
  ((${left%% *} > 0)) && say "note: ${left%% *} leftover test agents from other runs: ${left#* } (removed later by the test-account purge, not by this harness)"
  return 0
}

say "===== e2e-real (XLI-487): plugin $TARGET_VERSION against https://getdatastash.com"
START_S=$(date +%s)
# XLI-577: earlier runs' D-tab/D-cmd tabs out of the test account's Agent workbook before the D steps (only whole names
# "e2ec"/"e2ed" + 10 digits, the shape TAB_C/TAB_D get; never this run's two, never any other tab or workbook)
say "start: earlier e2e-real tabs (e2ec/e2ed + 10 digits) in the test account's Agent workbook: $(srv drop-e2e-tabs leftover "$TAB_C" "$TAB_D" 2>&1 | tail -n 1)"
step_C
step_D
step_U
step_E
step_R
if [[ -n "$SIGNED" ]]; then cleanup_agents "$(z_computer)" Z || true
else say "Z: no computer of this run signed in, so it made no agent"; fi
CLEANED=1
step_T() {  # XLI-577: this run's two tabs deleted (after D-tab/D-cmd), then FAIL if either is still in the Agent workbook
  STEP=T; drop_run_tabs
  local left; left="$(srv e2e-tabs-left "$TAB_C" "$TAB_D" 2>/dev/null | tail -n 1)"
  if [[ "$left" == "[]" ]]; then pass "T: this run's tabs $TAB_C and $TAB_D are gone from the Agent workbook"
  else fail "T: this run's tabs after cleanup: ${left:-the Agent workbook could not be read} (expected none)"; fi
}
step_T

say "===== summary ($(( ($(date +%s) - START_S) / 60 )) min)"
printf '  %s\n' "${RESULTS[@]}"
FIRST="$(printf '%s\n' "${RESULTS[@]}" | grep -m 1 '^FAIL' | sed 's/^FAIL  //')"
if ((FAILS)); then say "RESULT: FAIL ($FAILS failed, $(printf '%s\n' "${RESULTS[@]}" | grep -c '^PASS') passed); first failure: $FIRST"; exit 1; fi
say "RESULT: PASS ($(printf '%s\n' "${RESULTS[@]}" | grep -c '^PASS') checks), plugin $TARGET_VERSION$( ((GAPS)) && echo "; $GAPS KNOWN GAP (see GAP lines; not counted as FAIL)")"
