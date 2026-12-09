def _jobs_ago(t, now):
    if not _jobs_num(t):
        return "unknown"
    m = int(max(0, now - t) // 60)
    return "under a minute ago" if m < 1 else f"{m} min ago" if m < 120 else f"{m // 60} h ago"


def _jobs_line(rec, n, now, me):
    """One job in the session start's words: every value from the job quoted and escaped (review L3)."""
    kind = JOBS_KIND_WORDS.get(rec.get("kind"), "job")
    out = f'{n}) {kind} {_jobs_q(_jobs_say(rec.get("what")) or kind)}'
    if rec.get("card"):
        out += f" on {_jobs_q(rec['card'], 40)}"
    out += f", started {_jobs_ago(rec.get('started'), now)}, last seen {_jobs_ago(rec.get('last_seen'), now)}"
    if rec.get("last_step"):
        out += f", last step: {_jobs_q(_jobs_say(rec['last_step']))}"
    if rec.get("local_path"):
        out += f", {'output file' if rec.get('kind') == 'shell' else 'transcript'} {_jobs_q(rec['local_path'], 1000)}"
    if rec.get("computer") and rec.get("computer") != me:
        out += f", on computer {_jobs_q(rec['computer'], 60)}"
    return out


def jobs_board_text(running, died, now=None):
    """The AI-only words for the session start (and `datastash jobs`), or "" when nothing is open."""
    now = time.time() if now is None else now
    if not running and not died:
        return ""
    me, n, parts = _device_name(), 0, [JOBS_NOTE + ":"]
    if running:
        lines = []
        for r in running:
            n += 1
            lines.append(_jobs_line(r, n, now, me))
        parts.append("Still running: keep waiting on each (its result comes back to you; read its transcript or output "
                     "file to see where it is) and never start a second copy: " + "; ".join(lines) + ".")
    if died:
        lines = []
        for r in died:
            n += 1
            lines.append(_jobs_line(r, n, now, me))
        parts.append("Died before it finished (its Claude Code session ended): re-run each from its last step (its "
                     "transcript or output file shows what was done), unless that work is no longer needed: "
                     + "; ".join(lines) + ".")
    return " ".join(parts)
