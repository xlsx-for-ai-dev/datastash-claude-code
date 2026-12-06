# Sourced by e2e scripts (XLI-693): start a CLI session in tmux with its start recorded, and wait for its ready prompt.
# When the prompt never shows, say why in one line and keep the evidence under <rec>.* in the run dir:
#   <rec>.started  the start time (UTC)          <rec>.tmux    tmux new-session's exit status
#   <rec>.out      the pane's raw output while starting (stdout and stderr, as the terminal got them)
#   <rec>.report   the line, the start time, the exit status or pid, the output tail and the screen
#   <rec>.exit     the CLI's own exit code, written by the started command (tmux's status is a fallback)
# No retry and no longer wait: the caller still fails its check.

start_session() {  # start_session <target> <dir> <rec> <command>: a 200x50 session; remain-on-exit and the output pipe
  # are set in the same tmux command list, so a CLI that exits at once still leaves its pane, exit status and output
  local t="$1" d="$2" rec="$3" cmd="$4" st
  date -u +%Y-%m-%dT%H:%M:%SZ > "$rec.started"
  # argv form (no default-shell): the wrapper writes the CLI's exit code to $0 = <rec>.exit before the pty closes
  tmux new-session -d -s "$t" -x 200 -y 50 -c "$d" /bin/sh -c "$cmd
rc=\$?; printf '%s\n' \"\$rc\" > \"\$0\"; exit \"\$rc\"" "$rec.exit" \; set-option -t "$t" remain-on-exit on \
    \; pipe-pane -t "$t" -o "cat >> '$rec.out'"
  st=$?; printf '%s\n' "$st" > "$rec.tmux"; return "$st"
}

start_wait() {  # start_wait <target> <rec> <seconds> <ready ERE>: 0 when the prompt shows (recording then turned off);
  # else prints "CLI did not start: exit N" / "CLI alive, no prompt after Ns" (+ output tail), writes <rec>.report, 1
  local t="$1" rec="$2" secs="$3" re="$4" end line dead code i st sig
  end=$(( $(date +%s) + secs ))
  while (( $(date +%s) < end )); do
    if tmux capture-pane -t "$t" -p -J 2>/dev/null | grep -qE "$re"; then
      tmux set-option -t "$t" remain-on-exit off 2>/dev/null; tmux pipe-pane -t "$t" 2>/dev/null
      return 0
    fi
    [[ -f "$rec.exit" && -s "$rec.exit" ]] && break
    [[ "$(tmux display-message -p -t "$t" '#{pane_dead}' 2>/dev/null)" == 1 ]] && break
    sleep 0.3
  done
  dead="$(tmux display-message -p -t "$t" '#{pane_dead}|#{pane_dead_status}|#{pane_dead_signal}|#{pane_pid}' 2>/dev/null)"
  if [[ "$dead" == 1\|* ]]; then  # dead pane: the record is normally there already; wait 2 s at most for its write
    for (( i = 0; i < 20; i++ )); do [[ -f "$rec.exit" && -s "$rec.exit" ]] && break; sleep 0.1; done
  fi
  code="$(cat "$rec.exit" 2>/dev/null)"
  if [[ "$code" =~ ^[0-9]+$ ]]; then
    if (( code > 128 )); then line="CLI did not start: killed by signal $(( code - 128 ))"
    else line="CLI did not start: exit $code"; fi
  elif [[ -z "$dead" ]]; then line="CLI did not start: no tmux session (tmux new-session exit $(cat "$rec.tmux" 2>/dev/null || echo '?'))"
  elif [[ "$dead" == 1\|* ]]; then
    IFS='|' read -r _ st sig _ <<<"$dead"
    if [[ -n "$st" ]]; then line="CLI did not start: exit $st"
    elif [[ -n "$sig" ]]; then line="CLI did not start: killed by signal $sig"
    else line="CLI did not start: exit unknown (no exit record, tmux gave no status)"; fi
  else line="CLI alive, no prompt after ${secs}s (pid $(cut -d'|' -f4 <<<"$dead"))"; fi
  {
    printf '%s\nstarted: %s\ntmux new-session exit: %s\noutput tail:\n' "$line" "$(cat "$rec.started" 2>/dev/null || echo never)" \
      "$(cat "$rec.tmux" 2>/dev/null || echo '?')"
    start_out_tail "$rec" 20
    printf 'screen:\n'; tmux capture-pane -t "$t" -p -J 2>/dev/null | grep -v '^[[:space:]]*$' | tail -n 20
  } > "$rec.report"
  printf '%s\n' "$line"
  start_out_tail "$rec" 5 | sed 's/^/    output | /'
  return 1
}

start_out_tail() {  # start_out_tail <rec> <n>: the last n non-blank lines of the recorded output, terminal codes dropped
  [[ -r "$1.out" ]] || return 0
  sed -E $'s/\x1b\\[[0-9;?<>=]*[ -\\/]*[@-~]//g; s/\x1b\\][^\x07]*\x07//g; s/\x1b[()=>][0-9A-Za-z]?//g; s/\r//g' "$1.out" \
    | grep -v '^[[:space:]]*$' | tail -n "$2"
}
