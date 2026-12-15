#!/usr/bin/env bash
# Release check: the plugin really updates itself in place (XLI-508 / XLI-521). A session starts on datastash OLDV;
# OLDV -> NEWV is installed from outside while it runs; the next real turn runs NEWV with no restart.
# Usage: bash test/update-in-place.sh OLDV NEWV   (plain x.y.z; tags vOLDV and vNEWV must exist in this repo)
# Exit 0 on PASS, 1 on FAIL, 2 on a usage error; the last line is "RESULT: PASS" or "RESULT: FAIL".
# PASS needs: a run-version record, the new-copy-only line in the session transcript, and the switch log line
# "runs datastash NEWV from now on (loaded OLDV)". The two PATH checks at the end are observation only.
# Everything runs in a fresh throwaway folder (HOME too); the datastash config folder is reached only through the
# plugin's own DATASTASH_CONFIG_DIR setting, pointed at a folder inside the throwaway folder. The real home is never used.
# The Claude token comes from E2E_CLAUDE_ENV (default /home/xpm/handover/claude-e2e.env) and is never printed.
# XPM, SPM OK 72179 (under EPM 71640); replaces the per-release copies (fixes ref-68).
set -u
usage(){ printf 'usage: bash test/update-in-place.sh OLDV NEWV   (both plain x.y.z, e.g. 1.1.4 1.1.5)\n' >&2; exit 2; }
[ $# -eq 2 ] || usage
OLDV=$1; NEWV=$2
[[ "$OLDV" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && "$NEWV" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || usage
OLDRE=${OLDV//./\.}; NEWRE=${NEWV//./\.}
REPO="$(dirname "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")")"
for v in "$OLDV" "$NEWV"; do
  git -C "$REPO" rev-parse -q --verify "refs/tags/v$v^{commit}" >/dev/null 2>&1 || { printf 'no tag v%s in %s\n' "$v" "$REPO" >&2; exit 2; }
done
say(){ printf '[%s] %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
fail(){ say "$*"; printf 'RESULT: FAIL\n'; exit 1; }
CL="$(command -v claude || true)"; [ -n "$CL" ] || fail "FAIL: claude not found on PATH"
command -v tmux >/dev/null 2>&1 || fail "FAIL: tmux not found"
ENVF="${E2E_CLAUDE_ENV:-/home/xpm/handover/claude-e2e.env}"; [ -r "$ENVF" ] || fail "FAIL: the Claude token file (E2E_CLAUDE_ENV) is not readable"
W="$(mktemp -d "${TMPDIR:-/tmp}/uip-XXXXXX")" || fail "FAIL: mktemp"
H="$W/home"; D="$H/code/ipcheck"; T="uip$$"
C="$W/datastash-conf"  # the datastash config folder for this run (DATASTASH_CONFIG_DIR)
st="$C/state"
mkdir -p "$D" "$H/.claude" "$W/cat/.claude-plugin" "$st"; git -C "$D" init -q
cat="$W/cat/.claude-plugin/marketplace.json"
pin(){ python3 -I - "$REPO/.claude-plugin/marketplace.json" "$cat" "$1" "$2" <<'PY'
import json,sys
c=json.load(open(sys.argv[1]))
for p in c["plugins"]: p["source"].update(ref=sys.argv[3],sha=sys.argv[4])
json.dump(c,open(sys.argv[2],"w"),indent=2)
PY
}
say "repo $REPO; check v$OLDV -> v$NEWV; throwaway folder $W"
pin "v$OLDV" "$(git -C "$REPO" rev-parse "v$OLDV^{commit}")"
python3 -I -c 'import json,sys; json.dump({"hasCompletedOnboarding":True,"theme":"dark","projects":{sys.argv[2]:{"hasTrustDialogAccepted":True}}},open(sys.argv[1],"w"))' "$H/.claude.json" "$D"
printf '{"permissions":{"allow":["mcp__plugin_datastash_datastash","Bash(datastash:*)","Bash(*datastash*)"]}}\n' > "$H/.claude/settings.json"
E=(env -i PATH="$(dirname "$CL"):/usr/local/bin:/usr/bin:/bin" HOME="$H" DATASTASH_CONFIG_DIR="$C")
"${E[@]}" "$CL" plugin marketplace add "$W/cat" >/dev/null 2>&1 && "${E[@]}" "$CL" plugin install datastash@datastash --scope user >/dev/null 2>&1 || fail "FAIL install (throwaway folder $W)"
iv(){ python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1]))["plugins"]["datastash@datastash"]; e=d[-1] if isinstance(d,list) else d; print(e.get("version",""))' "$H/.claude/plugins/installed_plugins.json" 2>/dev/null; }
say "installed: $(iv)"
# the self-update record in the datastash config folder: checked just now, current (no self-update during the check)
printf '{"checked_at": %s, "result": "current"}\n' "$(date +%s)" > "$st/self-update.json"
cat > "$W/launch.sh" <<'L'
#!/usr/bin/env bash
if [[ -n "${E2E_CLAUDE_ENV_FILE:-}" && -r "$E2E_CLAUDE_ENV_FILE" ]]; then
  tok="$(sed -n 's/^CLAUDE_CODE_OAUTH_TOKEN=//p' "$E2E_CLAUDE_ENV_FILE" | head -n 1 | tr -d '\r')"
  tok="${tok#\"}"; tok="${tok%\"}"; tok="${tok#\'}"; tok="${tok%\'}"
  [[ -n "$tok" ]] && export CLAUDE_CODE_OAUTH_TOKEN="$tok"
  unset tok
fi
unset E2E_CLAUDE_ENV_FILE
exec "$@"
L
chmod 700 "$W/launch.sh"
tmux new-session -d -s "$T" -x 200 -y 50 -c "$D" "env -i PATH='$(dirname "$CL"):/usr/local/bin:/usr/bin:/bin' HOME='$H' DATASTASH_CONFIG_DIR='$C' USER=tip LOGNAME=tip DATASTASH_DEVICE_NAME=ip-check TERM=xterm-256color LANG=C.UTF-8 ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 E2E_CLAUDE_ENV_FILE='$ENVF' '$W/launch.sh' '$CL' --permission-mode default"
for _ in $(seq 60); do tmux capture-pane -t "$T" -p | grep -qE "for shortcuts|shift\+tab" && break; sleep 1; done; sleep 12
send(){ tmux send-keys -t "$T" C-u; sleep .3; tmux send-keys -t "$T" -l -- "$1"; sleep .7; tmux send-keys -t "$T" Enter; }
say "session 1 started on $(iv); run-version records: $(ls "$st" | grep -c '^run-version-')"
pin "v$NEWV" "$(git -C "$REPO" rev-parse "v$NEWV^{commit}")"
# from outside: the running session is not told, no /reload-plugins
"${E[@]}" "$CL" plugin marketplace update datastash >/dev/null 2>&1; "${E[@]}" "$CL" plugin update datastash@datastash --scope user >/dev/null 2>&1
for _ in $(seq 180); do [[ "$(iv)" == "$NEWV" ]] && break; sleep 1; done
say "installed after the marketplace update (updated from outside while the session runs): $(iv)"
sleep 5; send "Run this exact command with the Bash tool and show its output: datastash doctor"
for _ in $(seq 30); do ls "$st" | grep -q '^run-version-' && break; sleep 2; done
sleep 10
say "run-version records: $(ls "$st" | grep '^run-version-' | sed 's/run-version-\(........\).*/run-version-\1.../')"
for f in "$st"/run-version-*.json; do [ -f "$f" ] && python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print("record: version=%s from=%s reload=%s" % (d.get("version"),d.get("from"),d.get("reload")))' "$f"; done
say "new-copy-only line (doctor prints 'update: this session runs datastash $NEWV; switched from $OLDV' only from the $NEWV copy; read from the session's saved transcript, the raw Bash tool output, not the screen):"
grep -rhoE "update: this session runs datastash [0-9.]+; switched from [0-9.]+[^\\\"]{0,60}" "$H/.claude/projects" 2>/dev/null | sort -u | head -4 | sed "s/^/    | /"
say "pane:"; tmux capture-pane -t "$T" -p -J | grep -v "^[[:space:]]*$" | tail -12 | sed "s/^/    | /"
say "state files: $(ls "$st" | tr "\n" " ")"
say "switch/update log lines (the datastash config folder):"; grep -rhiE "update:|switch" "$C" 2>/dev/null | cut -c1-200 | tail -6
say "log lines:"; grep -rhE "runs datastash $NEWRE from now on" "$C" 2>/dev/null | sed 's/session [0-9a-f]*/session <id>/' | head -3
NEWLINE=0; grep -rqE "update: this session runs datastash $NEWRE; switched from $OLDRE" "$H/.claude/projects" 2>/dev/null && NEWLINE=1; say "new-copy-only line seen: $NEWLINE"
LOGLINE=0; for _ in $(seq 30); do grep -rqE "runs datastash $NEWRE from now on \(loaded $OLDRE\)" "$C" 2>/dev/null && { LOGLINE=1; break; }; sleep 1; done; say "switch log line seen (retried up to 30 s): $LOGLINE"
R=FAIL; [ $NEWLINE = 1 ] && [ $LOGLINE = 1 ] && ls "$st" | grep -q '^run-version-' && grep -rqE "runs datastash $NEWRE from now on \(loaded $OLDRE\)" "$C" && R=PASS
# OBSERVATION ONLY (not part of the PASS rule): in the SAME still-running session, does the datastash shell command still resolve?
sleep 3; send "Run this exact command with the Bash tool and show its output: echo PATHCHK-BEGIN; command -v datastash || echo NOT-FOUND; datastash version; echo rc=\$?; echo \"\$PATH\" | tr : '\\n' | grep -i datastash | while read d; do [ -d \"\$d\" ] && echo \"dir-exists \$d\" || echo \"dir-MISSING \$d\"; done; ls \"\$HOME/.claude/plugins/cache/datastash/datastash/\"; echo PATHCHK-END"
for _ in $(seq 90); do tmux capture-pane -t "$T" -p | grep -qE "Do you want to proceed" && { tmux send-keys -t "$T" Enter; say "observation: a Bash permission dialog in the throwaway session, answered Yes"; }; grep -rq "PATHCHK-END" "$H/.claude/projects" 2>/dev/null && grep -rqE "rc=[0-9]+" "$H/.claude/projects" 2>/dev/null && break; sleep 2; done; sleep 5
say "PATH observation (raw Bash tool output from the session transcript, same running session, after the update):"
python3 -I - "$H/.claude/projects" "$H" <<'PY2'
import json, os, sys
root, home = sys.argv[1], sys.argv[2]
outs = []
for dp, _, fs in os.walk(root):
    for f in fs:
        if f.endswith(".jsonl"):
            for line in open(os.path.join(dp, f), errors="replace"):
                if "PATHCHK-BEGIN" in line and "tool_result" in line:
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    for c in (d.get("message", {}).get("content") or []):
                        if isinstance(c, dict) and c.get("type") == "tool_result":
                            t = c.get("content")
                            t = "".join(x.get("text", "") for x in t) if isinstance(t, list) else str(t)
                            outs.append(t)
for t in outs[-1:]:
    for l in t.replace(home, "<throwaway home>").splitlines():
        print("    | " + l)
if not outs:
    print("    | (no tool result with the marker found)")
PY2
say "pane after the PATH check:"; tmux capture-pane -t "$T" -p -J | grep -v "^[[:space:]]*$" | tail -14 | sed "s/^/    | /"
# OBSERVATION 2 ONLY (not part of the PASS rule): the old OLDV version folder moved away (as Claude Code's cleanup does
# later); does the command still resolve in this session (started on OLDV)? The folder is moved inside the throwaway folder.
OLDDIR="$H/.claude/plugins/cache/datastash/datastash/$OLDV"; mkdir -p "$W/removed"; [ -d "$OLDDIR" ] && mv "$OLDDIR" "$W/removed/" && say "observation 2: the $OLDV folder moved away"
sleep 2; send "Run this exact command with the Bash tool and show its output: echo PATHCHK2-BEGIN; command -v datastash || echo NOT-FOUND; command -v dds || echo DDS-NOT-FOUND; datastash version; echo rc=\$?; echo PATHCHK2-END"
for _ in $(seq 90); do tmux capture-pane -t "$T" -p | grep -qE "Do you want to proceed" && tmux send-keys -t "$T" Enter; grep -rq "PATHCHK2-END" "$H/.claude/projects" 2>/dev/null && break; sleep 2; done; sleep 8
say "PATH observation 2 (raw tool output, same session, $OLDV folder gone):"
grep -rhoE "PATHCHK2-BEGIN[^\"]{0,600}" "$H/.claude/projects" 2>/dev/null | grep -v "Run this exact" | tail -1 | sed "s#$H#<throwaway home>#g; s/\\\\n/\n    | /g; s/^/    | /"
tmux send-keys -t "$T" C-u; sleep .3; send "/exit"; sleep 4; tmux kill-session -t "$T" 2>/dev/null
say "one process, started on $OLDV; the next turn runs the $NEWV hooks, no restart"
say "throwaway folder kept for inspection: $W"
printf 'RESULT: %s\n' "$R"
[ "$R" = PASS ]
