#!/usr/bin/env python3
"""XLI-675: the plugin's old-key ratchet (the freeze on old per-agent key code; checklist 27a). Deletes nothing.
A static count (Python AST, no server, no network) of the uses of every old-key name in
plugins/datastash/scripts/datastash, checked against the committed baseline test/old_key_ratchet_baseline.json:
- a name used more often than its baseline (a new call to old-key code) fails;
- equal or lower passes; each delete part lowers the baseline in its own PR (--lower writes the lower counts, never a
  higher one);
- comments, docstrings and definition lines are not counted (only loads of the name and attribute reads of it).
The names: every name on the D-part delete lists (removal plan, parts D1..D11b; patterns with * are matched against the
script's top-level names), the switch of XLI-663/671 (removed by XLI-676) and the keyed readers only adopt_entries()
may call (all_agents, read_key). A rename to dodge the count is a review FAIL.
Run: python3 -m pytest -q test/test_old_key_ratchet.py   (lower the baseline: python3 -I test/test_old_key_ratchet.py --lower)"""
import ast
import fnmatch
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash")
sys.path.insert(0, HERE)  # -I leaves the test folder off the path
from plugin_source import plugin_source  # noqa: E402
BASELINE = os.path.join(HERE, "old_key_ratchet_baseline.json")

OLD_KEY_NAMES = {
    "D1": "cmd_auto_name auto_setup_wake auto_setup_due AUTO_SETUP_AI AUTO_SETUP_RETRY AUTO_SETUP_WAIT login_setup_kick "
          "fleet_setup_kick cmd_fleet_setup SETUP_REFUSED_LINE unlink_made_stray likely_stray _parent_without",
    "D2": "enroll advance _first_key _pickup _mint_lock _approval _approval_on_fresh_token _update_enrolled "
          "AGENT_APPROVAL_PATH APPROVAL_POLL_SECONDS _listen_waiting waiting_record login_approval_note APPROVAL_TOOL_RE "
          "APPROVAL_CODES LOGIN_APPROVE*",
    "D5": "self_bind pending_proof_path SELF_BIND_TIMEOUT",
    "D7": "cmd_link _mark_refused",
    "D11a1": "own_rekey _rekey _rekey_result REKEY_RETRY REKEY_WHY rekey_why_not rekey_possible _rekey_mark_path "
             "rekey_doctor_lines",
    "D11a2": "take_setup_run _setup_run_path cmd_key_heal key_heal_kick heal_due heal_claim _listen_heal key_heal "
             "_heal_told _heal_ask _replace_why_not _heal_replace _heal_mark_path _heal_result _heal_why "
             "HEAL_REPLACE_CODES HEAL_WHY HEAL_RUN_REFUSED_LINE HEAL_TRIES HEAL_RETRY_WAIT HEAL_AGAIN_STEPS _own_folder "
             "_move_status",
    "D12": "SIGNIN_LEGACY* SIGNIN_OLD* legacy_warning *legacy_deadline LEGACY_DAYS LEGACY_WARN_DAYS AI_LEGACY_NOTE "
           "old_inbox_check _old_inbox_path OLD_INBOX* clean_legacy_line CLEAN_LEGACY* _old_cli_entry OLD_CLI_GLOBS "
           "_jobs_old_paths* *jobs_old_tab JOBS_OLD_TAB JOBS_LEGACY*",
    "D4": "make_main_dir _main_on _main_finish _main_key_works _main_workbook APPROVAL_STEP MAIN_KEY_FILE MAIN_KEY_RE "
          "PERSON_KEY_RE MAIN_PICKUP_RE MAIN_CODE_TOOL MAIN_CODE_INPUT MAIN_CODE_KEYS main_code_answer_ok "
          "is_main_code_call is_main_code_input private_link_refusal",
    "D3": "_login_install_locked _login_install _auto_setup_stopped _linked_exactly _register _register_once _free_name "
          "enroll_folder _covered _folder_has_agent ENROLL_FILE _enrolled _set_enrolled _forget_enrolled "
          "_EnrollFileLock auto_name auto_setup_name claude_md_name fallback_name _next_name _name_gone_elsewhere "
          "_folder_uninstalled new_name_refused _known_name AGENT_REGISTER_PATH NEW_NAME_PATHS",
    "D9": "cmd_fetch agent_name_refused PICKUP_PATH AGENT_KEY_PATH collect_after_mint collect_key bind_session_agent "
          "save_agent save_agent_answer _replace_mark_path _replace_marks replaced_now",
    "D6": "_own_proof _own_register_proof INBOX_SELF_TOOLS NO_PROOF_TOOLS read_proof proof_path PROOF_RE "
          "proof_file_deny PROOF_DENY PROOF_FILE_RE",
    "D8a": "only_agent unlinked_agents _fallback_allowed _unreadable_agent_configs",
    "D8b": "_link_owner _links_into_main",
    "D10a": "drop_spares _standby _take_standby_lock standby_path STANDBY_GRACE_SECONDS _drop_standby_locks",
    "D11b": "read_agent_answer AGENT_ANSWER_RE",
    "switch": "adopt_entries _adopt_over_old_signin ADOPTED_FILE ADOPTED_LINE _ADOPTED_NOW ADOPT_RETIRED _record_adopted "
              "CLAIM_HEADER CLAIM_FILE CLAIM_NAME_RE _CLAIMS _claim_head _claim_answered remove_adopted_keys "
              "_move_old_agent_files _old_agent_dirs OLD_KEYS_TRASH",
    "keyed": "all_agents read_key",
}


def top_names(tree):
    """The script's top-level names (functions, classes, assigned names)."""
    out = set()
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(n.name)
        elif isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                out.update(x.id for x in ast.walk(t) if isinstance(x, ast.Name))
    return out


def resolve(tree, extra=()):
    """{part: sorted names}: each pattern matched against the script's top-level names (and any names in `extra`)."""
    known = top_names(tree) | set(extra)
    out = {}
    for part, pats in OLD_KEY_NAMES.items():
        names = set()
        for p in pats.split():
            names.update(fnmatch.filter(known, p) if "*" in p else [p])
        out[part] = sorted(names)
    return out


def count_uses(tree, names):
    """{name: uses}: loads of the name and attribute reads of it. Definitions, comments and docstrings never count."""
    want = set(names)
    counts = dict.fromkeys(want, 0)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in want:
            counts[node.id] += 1
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and node.attr in want:
            counts[node.attr] += 1
    return counts


def load_baseline():
    with open(BASELINE, encoding="utf-8") as f:
        return {k: v for k, v in json.load(f).items() if not k.startswith("_")}


def over_baseline(source, baseline):
    """[(part, name, uses, allowed)] for every name used more often than the baseline allows."""
    tree = ast.parse(source)
    flat = {n for names in baseline.values() for n in names}
    over = []
    for part, names in resolve(tree, flat).items():
        uses = count_uses(tree, names)
        for n in names:
            allowed = baseline.get(part, {}).get(n, 0)
            if uses[n] > allowed:
                over.append((part, n, uses[n], allowed))
    return over


def read_script():
    return plugin_source()  # the whole program, its parts pasted back in place


class OldKeyRatchet(unittest.TestCase):
    def test_real_script_passes_at_the_committed_baseline(self):
        baseline = load_baseline()
        self.assertEqual(over_baseline(read_script(), baseline), [],
                         "a new use of old per-agent key code (frozen, checklist 27a): STOP and report to XPM")
        tree = ast.parse(read_script())
        for part, names in resolve(tree).items():
            missing = sorted(set(names) - set(baseline.get(part, {})))
            self.assertEqual(missing, [], "names with no baseline entry in %s" % part)
        self.assertEqual(sorted(baseline), sorted(OLD_KEY_NAMES))

    def test_one_extra_old_key_call_fails(self):
        fixture = read_script() + "\n\ndef _ratchet_probe(folder):\n    return _register(folder)\n"
        over = over_baseline(fixture, load_baseline())
        self.assertEqual([(p, n) for p, n, _, _ in over], [("D3", "_register")])

    def test_comments_docstrings_and_definitions_not_counted(self):
        snippet = ('def _register(folder):\n    """Calls _register(folder) and enroll()."""\n'
                   '    # _register(folder); read_key("x")\n    return folder\n\nAGENT_KEY_PATH = "/x"\n')
        counts = count_uses(ast.parse(snippet), ["_register", "enroll", "read_key", "AGENT_KEY_PATH"])
        self.assertEqual(counts, {"_register": 0, "enroll": 0, "read_key": 0, "AGENT_KEY_PATH": 0})
        fixture = read_script() + ('\n\ndef _ratchet_probe():\n    """_register(x); enroll(); read_key(y)"""\n'
                                   '    # _register(x)\n    return None\n')
        self.assertEqual(over_baseline(fixture, load_baseline()), [])


def lower_baseline():
    """Write the baseline at today's counts, never above the committed one (a delete part lowers it in its own PR)."""
    tree = ast.parse(read_script())
    old = load_baseline() if os.path.exists(BASELINE) else None
    flat = {n for names in (old or {}).values() for n in names}
    out = {"_about": "XLI-675 old-key ratchet: uses per name in plugins/datastash/scripts/datastash; "
                     "lower only (test/test_old_key_ratchet.py)"}
    for part, names in resolve(tree, flat).items():
        uses = count_uses(tree, names)
        out[part] = {n: (uses[n] if old is None else min(uses[n], old.get(part, {}).get(n, 0))) for n in names}
    with open(BASELINE, "w", encoding="utf-8") as f:
        f.write("{\n" + ",\n".join(" %s: %s" % (json.dumps(k), json.dumps(v)) for k, v in out.items()) + "\n}\n")


if __name__ == "__main__":
    if sys.argv[1:] == ["--lower"]:
        lower_baseline()
    else:
        unittest.main()
