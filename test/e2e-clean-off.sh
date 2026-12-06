#!/usr/bin/env bash
# e2e-clean-off.sh (XLI-477, XLI-701): a real Claude Code, a brand-new HOME, this checkout's plugin installed from a
# local catalog (the same as the repo's, with the plugin from this working tree). XLI-701 (the setting removed): the
# HOME starts with an old clean sessions choice saved ON (both choices, the 1.0.57+ marker), as a computer that turned it
# on before this update. The main session's own Bash and Edit must run: no refusal, nothing in the refusal log, and the
# old choice is gone from the settings file after the session (the quiet one-time cleanup).
# Needs claude, a Claude login for the throwaway HOME (E2E_CLAUDE_ENV, default /home/xpm/handover/claude-e2e.env, one
# line CLAUDE_CODE_OAUTH_TOKEN=..., mode 600; never printed) and the network. Exit 0 PASS, 1 FAIL, 2 can't run here.
# The throwaway HOME goes to ~/trash at the end.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
CLAUDE_BIN="$(command -v claude || true)"
CLAUDE_ENV="${E2E_CLAUDE_ENV:-/home/xpm/handover/claude-e2e.env}"
[[ -n "$CLAUDE_BIN" ]] || { echo "CAN'T RUN: claude missing"; exit 2; }
[[ -r "$CLAUDE_ENV" ]] && grep -q '^CLAUDE_CODE_OAUTH_TOKEN=.' "$CLAUDE_ENV" || { echo "CAN'T RUN: no Claude login file"; exit 2; }
WORK="$(mktemp -d "${TMPDIR:-/tmp}/ds-e2e-clean.XXXXXX")"
H="$WORK/home" D="$WORK/home/code/proj" CAT="$WORK/catalog"
cleanup() { pkill -f "$H/\.claude" 2>/dev/null; mkdir -p "$HOME/trash"; mv "$WORK" "$HOME/trash/" 2>/dev/null; }
trap cleanup EXIT
mkdir -p "$D" "$CAT/.claude-plugin" "$CAT/plugins"
printf '{"hasCompletedOnboarding": true, "theme": "dark"}\n' > "$H/.claude.json"
git -C "$D" init -q && printf 'hi\n' > "$D/a.txt"
mkdir -p -m 700 "$H/.config/datastash"
OLD='{"commands": {"on": true, "at": 1764000000, "version": "1.0.57", "phrase": "on"}, "no_code": {"on": true, "at": 1764000000, "version": "1.0.57", "phrase": "no_code"}}'
(umask 077 && printf '{"keep": {}, "no": {}, "off": {}, "clean_choices": %s, "all": {"keep": true, "at": 5}}\n' "$OLD" \
  > "$H/.config/datastash/status-consent.json")
cp -r "$REPO/plugins/datastash" "$CAT/plugins/"
python3 -I - "$REPO/.claude-plugin/marketplace.json" "$CAT/.claude-plugin/marketplace.json" <<'PY' || exit 2
import json, sys
cat = json.load(open(sys.argv[1]))
for p in cat["plugins"]:
    if p["name"] == "datastash":
        p["source"] = "./plugins/datastash"
json.dump(cat, open(sys.argv[2], "w"), indent=2)
PY
E=(env -i PATH="$(dirname "$CLAUDE_BIN"):/usr/local/bin:/usr/bin:/bin" HOME="$H" USER="${USER:-person}" LANG=C.UTF-8
   ENABLE_CLAUDEAI_MCP_SERVERS=false)
"${E[@]}" "$CLAUDE_BIN" plugin marketplace add "$CAT" >/dev/null 2>&1 || { echo "CAN'T RUN: marketplace add"; exit 2; }
"${E[@]}" "$CLAUDE_BIN" plugin install datastash@datastash >/dev/null 2>&1 || { echo "FAIL: plugin install"; exit 1; }
OUT="$WORK/turn.jsonl"
tok="$(sed -n 's/^CLAUDE_CODE_OAUTH_TOKEN=//p' "$CLAUDE_ENV" | head -n 1 | tr -d '\r"'"'")"
(cd "$D" && setsid "${E[@]}" CLAUDE_CODE_OAUTH_TOKEN="$tok" timeout 400 "$CLAUDE_BIN" -p --model sonnet \
  --dangerously-skip-permissions --output-format stream-json --verbose \
  'Do NOT use subagents. Yourself: 1) run the shell command `echo main-bash-ok` with the Bash tool 2) use the Edit tool to change hi to hello in a.txt. Then say done.' \
  > "$OUT" 2>/dev/null) &
pid=$!; unset tok
for _ in $(seq 1 400); do grep -q '"type":"result"' "$OUT" 2>/dev/null && break; kill -0 $pid 2>/dev/null || break; sleep 1; done
sleep 2; kill -- -$pid 2>/dev/null
FAILS=0
python3 -I - "$OUT" <<'PY' || FAILS=1
import json, sys
calls, refused = {}, []
for line in open(sys.argv[1]):
    try:
        e = json.loads(line)
    except ValueError:
        continue
    for c in (e.get("message") or {}).get("content") or [] if isinstance((e.get("message") or {}).get("content"), list) else []:
        if c.get("type") == "tool_use" and not e.get("parent_tool_use_id"):
            calls[c["id"]] = c["name"]
        elif c.get("type") == "tool_result" and any(w in json.dumps(c.get("content")).lower()
                                                    for w in ("clean sessions", "refused this in the main session")):
            refused.append(calls.get(c.get("tool_use_id"), "?"))
names = set(calls.values())
ok = "Bash" in names and "Edit" in names and not refused
print(("PASS" if ok else "FAIL") + f": main-session tools {sorted(names)}; refused: {refused or 'none'}")
sys.exit(0 if ok else 1)
PY
if [[ "$(cat "$D/a.txt")" == "hello" ]]; then echo "PASS: the main session's Edit changed the file"; else echo "FAIL: a.txt unchanged"; FAILS=1; fi
if [[ -e "$H/.config/datastash/state/clean-refusals.jsonl" ]]; then echo "FAIL: a refusal was logged"; FAILS=1; else echo "PASS: no refusal logged"; fi
if python3 -I - "$H/.config/datastash/status-consent.json" <<'PY'
import json, sys
c = json.load(open(sys.argv[1]))
sys.exit(0 if "clean_choices" not in c and "clean" not in c and c.get("all") == {"keep": True, "at": 5} else 1)
PY
then echo "PASS: the old choice was dropped, the other settings kept"; else echo "FAIL: the old choice is still saved"; FAILS=1; fi
((FAILS)) && { echo "RESULT: FAIL"; exit 1; }
echo "RESULT: PASS"
