# XLI-582: plugin usage map (install 8, read-only)

Repo datastash-claude-code at the deploy/main pin 2eacfc97 (1.0.102), worktree ~/x/wt-582. plugins/datastash/scripts/datastash: 35,639 lines, 3,059 top-level names.
STATUS: COMPLETE for the area map, verdicts, surprises and D-part plan. PARTIAL (marked "check at part start") for branch-level deletes inside kept trunk functions and for naming each test case (the map lists test FILES; xli-556b-failures.md has the class-(a) groups).
Fix round 1 (review ~/x/ops/proofs/xli-582-review-1.md, FAIL at 2eacfc97): H1 (E0 added), M1 (order and borders redone, re-checked), M2 (folder discovery kept), M3 (skill, help and test text per part), M4 (gate G1), M5 (R2 parked as XLI-608).

## Final part list (in build order; one card each, strictly one after the other)

| id | what | ~lines | depends on |
|---|---|---|---|
| E0 | e2e piece: e2e-install.sh step 5 stops calling `datastash auto-name` (exact change below) | ~30 | - |
| G1 | gate (process, no code): every fleet computer signed in on plugin 1.0.97+ (our agents reinstalled) before D1 | 0 | - |
| D1 | auto-setup leaves (auto-name, fleet-setup, strays) | ~730 | E0, G1 |
| D2 | enroll / approval leaves (+ the enroll() call in _login_poll_loop) | ~780 | D1 |
| D5 | self-bind leaves | ~350 | D2 |
| D7 | link leaves (cmd_link; cmd_watch and cmd_share kept) | ~360 | D5 |
| D11a1 | rekey family | ~300 | D7 |
| D11a2 | key-heal family (+ take_setup_run, _setup_run_path) | ~540 | D11a1 |
| D12 | pre-1.0.92 compat (device-flow login kept) | ~600 | D11a2 |
| D4 | main KEY parts (+ is_main_code_input, APPROVAL_STEP) | ~440 | D12 |
| R1 | rewire: back_on/add and the not-signed-in path without auto_name | ~100 | D4 |
| D3 | register + naming trunk (folder discovery kept) | ~760 | R1 |
| D9 | key ask / pickup leaves (pickup_form kept) | ~740 | D3, D11a2 |
| D6 | proof trunk | ~440 | D3, D9 |
| D8a | link trunk 1: only-agent / fallback | ~600 | D6 |
| D8b | link trunk 2: keyed link records (linkable, agent_for, listen_target kept) | ~650 | D8a |
| D10a | listener keyed branches, spares, standby | ~700 | D8b |
| D10b | read_key agent branch and key_path users | ~800 | D10a |
| D11b | per-agent answer keys, keyed stage codes, keyed doctor lines | ~450 | D9, D10b |

Parked, not in the line: R2 (dds watch / dds share on the new sign-in) = XLI-608, after XLI-600; owner approves or rejects it then. R0 is gone (D2 removes the enroll() call instead; review L2).

## How the verdicts were made
- Static call graph of every top-level name (AST; a caller is any function that names it). "Callers" below are those functions.
- New path = 1.0.97+ computer sign-in (the login record marked computer), each folder is datastash's folder agent (folder and session headers; no per-agent key, enroll, proof or answer file), plus the person's "datastash main" folder or dds-main session, plus the not-signed-in state before the first sign-in.
- Seeds marked DEAD by reading their gate: each returns early on computer_cred(), or only acts on per-agent key / enroll / proof / made / heal files the new path never writes: cmd_auto_name, cmd_fetch, cmd_link, cmd_key_heal, cmd_fleet_setup, login_setup_kick, auto_setup_wake, _login_install_locked, enroll, _login_poll_loop, key_heal_kick, own_rekey, _listen_heal, self_bind, unlink_made_stray, likely_stray, login_approval_note, make_main_dir (no caller at all), _main_on, _main_key_works, _listen_waiting, waiting_record, rekey_doctor_lines.
- Then a name is DEAD when every caller is DEAD (repeated to a fixpoint). "live caller" = at least one caller is not dead; those were checked by hand, with the results under "Verdict per area" and "STILL USED".
- A DEAD name's call site inside a kept function is part of its delete (one or two lines in that caller).

## STILL USED surprises (each stops the delete part named until a small rewire piece lands first)
1. LOW 3a, manual `dds watch` (cmd_watch, line 8561): without --person it needs listen_target(), i.e. the keyed link / only-agent resolution (A5), and dies "no agent is linked to this folder" on a folder agent TODAY. RARE CASE, PARKED (XLI-608, after XLI-600; owner approves or rejects it then): it does not stop any delete. D7, D8a and D8b keep cmd_watch's code and its die line as they are, and keep listen_target (they may drop only its keyed branches, which already return None on the new path, so the command dies exactly as today).
2. LOW 3b, `dds share TAB --with X` with no --workbook (cmd_share, 8169): takes the workbook from agent_for() (keyed link record) and dies "no agent workbook is linked ... (datastash link NAME ...)" on a folder agent TODAY. RARE CASE, PARKED (XLI-608): D7, D8a and D8b keep cmd_share's code and die lines (8177, wording included) as they are, and keep agent_for.
3. Typed "put NAME back on dds" (back_on) and "add NAME to dds" (add_ds), both in TYPED_COMMANDS: cmd_status_verify -> install_answer (16207) -> enroll_folder -> _register -> _register_once -> POST /api/v1/agent/register with the login token. enroll_folder checks only signed_in(), which is true on the computer sign-in, so a typed line still registers an OLD keyed agent on the new path. Stops D3. Rewire: on computer_cred(), back_on/add only clear the off mark (datastash makes the folder agent on its next call).
4. Not-signed-in session start: cmd_check -> no_agent_setup_note (33846) -> auto_setup_name -> auto_name, linkable, throwaway_folder, _name_gone_elsewhere, _folder_uninstalled, _next_name. On a fresh computer (no sign-in yet, computer_cred() false) this chain yields NOT_SIGNED_IN_AI, the "not signed in" line. _install_prompt (typed /datastash:install before sign-in) and login_step_prompt also call auto_name for the shown name. Stops D3 (auto_name, _next_name, the "-2" names). _sets_up_here (1812) also calls auto_setup_name and feeds _listen_start, _no_agent_notices and doctor_agent_line on the not-signed-in path. Rewire (R1): the not-signed-in line, _install_prompt, login_step_prompt and _sets_up_here must not need a computed agent name.
5. `dds login` / `datastash login` (cmd_login, device flow, still in command_table): its --poll helper (_login_poll_loop) saves a NON-computer login and then calls enroll(), which registers keyed agents for every recent folder. Rare case (no skill or typed line runs it). DECIDED: D2 deletes the enroll() call in _login_poll_loop (one line); the device-flow login itself (cmd_login, _login_poll, _login_poll_loop, _start_code, device_sign_in) is KEPT. No R0.
6. PKCE helpers are shared with lookups: new_challenge, verifier_path, read_verifier, challenge_of, PENDING, pickup_form and _pickup_secret are used by lookup_setup (the "do K" feed setup, 1.0.99; lookup_setup -> _pickup_secret -> pickup_form). D9 deletes only the ledger_agent_key branch of pickup_binding, PICKUP_PATH and AGENT_KEY_PATH, never these helpers. (D4 deletes is_main_code_input, their other user.)
7. The person's "datastash main" FOLDER and marker are on the new path: computer_headers, folder_agent_here, _listen_start, dds_folder_agent, cmd_api and auto_setup_name call main_root() (MAIN_DIR, MAIN_CONF, MAIN_MARKER, _marker_token, _main_default) so that folder sends no folder header and stays the person's. D4 may delete only the main KEY parts. Removing the main folder itself is a behaviour change: an owner/XPM decision, not a delete.
8. Security strips run on every connector call: proof_binding removes any agent_proof the AI sends; pickup_binding/strip_challenge remove any code_challenge the AI sends. On the new path nothing is ADDED, but the strip still runs. D6 may delete _own_proof / read_proof (the adding) and must keep the strip until server S1 drops agent_proof and S3 drops pickup codes.
9. Per-agent answer keys (read_agent_answer) still have 5 callers: sync_typed_input (26296), note_input (27695, 27702), note_signers (27636), login_uninstall (24844), _install_prompt (27488, 27509). On the folder-agent path each signs with the computer login's answer key first (cards 5-6, 1.0.98/1.0.99) and the per-agent read sits in the keyed branch. Check at D11b start, per typed action (install note, uninstall, "make NAME public/private", dds remove, do N): if any still reaches read_agent_answer on the computer sign-in, the shared-table rule "a typed action still signed by a per-agent key: stop" applies.
10. Host proof (host_proof_lines, cmd_host_proof) is reached from `dds doctor --host-proof`, a documented CLI step (1.0.75), and is not tied to per-agent keys. Deleting it removes a feature: confirm before D11b, else drop it from D11.
11. "Sticky fleet mark": the only fleet mark at this pin is FLEET_LOGIN_FILE / fleet_login(), and it is STILL USED (the fleet-key sign-in is kept: computer_step, computer_step_prompt, fleet_step, fleet_step_prompt, remove_prompt, _agent_remove, _un_server, signed_in_block). No separate "sticky" mark exists. D10 deletes nothing fleet-related unless the card names the symbol.
12. "heal" in D7-D8: heal_scopes (6316, called by self_update; test/e2e-scopes-heal.sh) is the connector-scope heal, kept. The key heal is A7 (D11). Nothing link-related is called heal.
13. auto_setup_check (6101) is the doctor-findings printer (setup_findings) used by cmd_api and cmd_status, not auto-setup: kept. Only its cmd_auto_name caller dies.
14. collect_after_mint, collect_key, save_agent, save_agent_answer, bind_session_agent run from command_tool (PostToolUse) only after a ledger_agent_key call. The new path never makes that call but the connector tool still exists on the server: delete in D9 together with pickup_binding's agent-key branch (a key the server still mints until S3 is then not saved, which is the new rule).
15. Folder discovery is STILL USED (review M2): recent_folders (2793), _transcript_cwd (2771) and known_folders (2788). Typed "leave NAME off dds" uses _leave_folders (16545-16561), whose only source on a folder-agent computer is recent_folders(); typed "add NAME to dds" uses _known_match (11750) -> known_folders -> recent_folders. KEPT: in no delete list. linkable (recent_folders filters with it) is kept too.
16. Precondition (review M4): every DEAD verdict holds only for logins made by 1.0.97+ (login.json "computer": true). A computer signed in by email code or fleet key before 1.0.97 still runs the whole keyed path (login_setup_kick, 25208, gates on `email_login() and not computer_cred()`), and no code moves it over. Hence gate G1 before D1.

## Typed person actions and e2e steps per area
- A1 register/enroll/approval: "put NAME back on dds", "add NAME to dds" (STILL USED, surprise 3); `dds login` (surprise 5); /datastash:install on a NON-computer login (_login_install, dead on the new path). e2e: none of the release scripts (e2e-install.sh, e2e-uninstall.sh, e2e-subfolder-agent.sh, e2e-real.sh) registers; they assert "no per-agent key file", which stays green.
- A2 auto-setup/naming/-2: session start before sign-in (surprise 4); /datastash:install before sign-in (_install_prompt -> auto_name); `dds auto-name` (model CLI, dead). e2e: e2e-install.sh step 5 (lines 225-235) RUNS `datastash auto-name` in the not-signed-in home and fails unless it prints `name: <want>` (review H1): E0 removes that check before D1; its other comments describe "no -2" reuse (text only); e2e-uninstall.sh and e2e-subfolder-agent.sh assert labels "FOLDER · COMPUTER", never "-2".
- A3 main: "dds main"/"datastash main" (cmd_main status lines; read_key(PERSON_SLUG) is the login token; dds_main_mark is the 1.0.101 path); `dds watch --person` (person_for/_person_conf, kept). e2e: person-wake-test.sh copies a main key (OLD, not in the release set; retire with D4).
- A4 proofs: none typed; every connector call's PreToolUse (proof_binding, proof_file_deny). e2e: none.
- A5 links: `dds link` (CLI, dead), `dds watch` and `dds share` (surprises 1-2), "leave NAME off" / "put NAME back on" (record_back_on, linkable). e2e: e2e_waits_501.py drives `datastash watch` in a folder LINKED to a keyed agent and reads a per-agent key file (OLD, not in the release set; retire or rewrite before D8).
- A6 keys: connector ledger_agent_key (model), `dds fetch` (CLI, dead), "do K" (lookup_setup, kept PKCE helpers), dds update / DDS tab (dds_key: folder branch kept, keyed read_key branch dead). e2e: wake-test.sh and person-wake-test.sh need per-agent key files (OLD); e2e-connector-454.sh, e2e-connector-signedin.sh, e2e-email-timing.sh, e2e-implement.sh list per-agent key files only to clean up (harmless; drop the loops in D10b).
- A7 heal/rekey/answer keys/host proof: `dds key-heal` (refused by hand; dead), `dds doctor` (rekey_doctor_lines, doctor_agent_line, --host-proof), /datastash:uninstall, dds remove NAME, make NAME public/private, do N (surprise 9). e2e: e2e-uninstall.sh (typed yes, dds remove) must stay green after D11b.
- A8 compat: `dds login` (device flow), the session-start legacy sign-in warning, the listener's old-inbox check, the PATH clean-up of old CLI copies, the 1.0.83/84 jobs-tab clean-up. e2e: none.

## Verdict per area (summary; full symbol tables at the end)
- A1 register/enroll/approval wait: 19 DEAD, 18 with a live caller. The live callers are only (a) surprise 3 (install_answer -> enroll_folder -> _register -> _register_once, _free_name, _covered, ENROLL_FILE, _enrolled, _set_enrolled), (b) _enrolled readers in kept trunks that find nothing on the new path (_no_agent_notices, install_update_lines, turn_off, _leave_folders, _known_name, status_prompt_context, _forget_login, remove_agent_here), (c) approval_url (load_status, send_typed_answer, send_typed_clear: the agents-page link, kept). Verdict: DEAD except approval_url; STILL USED via surprise 3.
- A2 auto-setup/auto-name/-2: 19 DEAD. Live: surprise 4 (auto_setup_name and the naming chain); login_install (kept trunk: on the computer sign-in it returns folder_install_note or Done); setup_in_flight/_auto_mark_path/_FolderSetupLock (cmd_check, _listen_start, doctor read a mark only the dead setup writes); spares (drop_spares, _is_spare, spare_*: listener + drop_junk; act only on keyed agents); the collect_after_mint chain (surprise 14). Verdict: DEAD except surprise 4; the spare and setup-mark readers are dead by data (delete with their call sites).
- A3 main: 5 DEAD (make_main_dir, _main_on, _main_key_works, _main_finish, private_link_refusal). Live: the main folder (surprise 7, STILL USED); read_main_key and read_key's main-key / person-key file fallbacks (after login_token(): dead by data); _main_workbook (cmd_main --workbook: old); main_code_answer_ok / is_main_code_call / MAIN_CODE_* (the clean-session check of the old main pickup call: dead by data); private_helper_header (cmd_token: hands an agent's own key in a private folder; dead by data).
- A4 proofs/self-bind: 3 DEAD (self_bind, pending_proof_path, SELF_BIND_TIMEOUT). Live: proof_binding (surprise 8: strip kept, adding dead); read_proof / proof_path / PROOF_RE (also _own_agent_record and save_agent: keyed); own_id_part (_check_counts: keyed or person session start; check at part start); proof_file_deny (guard on proof-file names; harmless; delete in D6).
- A5 links: 2 DEAD (cmd_link, agent_name_refused). Live: surprises 1-2; resolve / _resolve / _link_owner / _links_into_main / only_agent / unlinked_agents / _fallback_allowed / linked_folder are TRUNK (cmd_check, cmd_main, cmd_status_set, welcome_here, implement_prompt_context, listen_target, session_agent call them); on the new path they return None for a folder agent but still resolve the person's main (_person_conf). linkable: setup_row_cells (kept Setup row), install_answer, record_back_on. _mark_refused (cmd_status_send, outbox_send) marks a refused agent KEY (dead by data). heal_scopes kept (surprise 12).
- A6 keys: 6 DEAD (PICKUP_PATH, AGENT_KEY_PATH, cmd_fetch, _replace_mark_path, _replace_marks, HEAL_REPLACE_CODES). Live: PKCE helpers (surprise 6, STILL USED); pickup_binding (surprise 8); save_agent (surprise 14); read_key (71 callers: the person branch is login_token, kept; the agent branch is dead by data; TRUNK); key_path (12 callers); dds_key / _dds_key (folder branch kept, keyed branch dead); key_works, PARK_CHECK_SECONDS (listener keyed park; the person listener uses them too: check at part start); replaced_now (_prompt_hook; reads the dead replace mark: dead by data); fleet_login (surprise 11, STILL USED).
- A7 heal/rekey/answer keys/host proof: 22 DEAD (the whole key-heal and rekey family). Live: rekey_why_not / rekey_possible / _rekey_mark_path (_check_counts: keyed); doctor_agent_line (cmd_doctor: kept trunk, keyed branches dead); setup_state / SETUP_STAGES (Setup-row stage codes, kept for the folder agent's row, XLI-576; only the "key" stage codes are dead: check at part start); read_agent_answer / save_agent_answer / AGENT_ANSWER_RE (surprise 9); host proof (surprise 10). STUCK_KINDS is person asks, not install: out of scope.
- A8 pre-1.0.92 compat: 1 DEAD (_login_poll_loop). Every other name has a live caller in a kept trunk (session_sign_in, _listen_loop, cmd_check, put_on_path / _ds_session_path / path_line, the jobs board): each delete is a branch removal there. They fire only on computers upgraded from old versions (old files), never on a fresh new-path computer.

Counts (289 names mapped in the 8 areas): DEAD 77 by the call graph. Of the 212 with a live caller: about 41 are STILL USED on the new path (surprises 1-14: main folder 6, PKCE 5, naming chain 9, register by a typed line 8, strips 4, fleet 2, answer keys 3, host proof 2, scope heal 1, setup check 1); the other ~171 are dead by data (they act only on per-agent key / enroll / proof / made / heal / old files) or are trunks whose keyed branch is dead.

## Delete parts D1-D12: lists, sizes, order
Each part also: deletes its class-(a) tests (xli-556b-failures.md), adds a "nothing still calls this" test (the names below absent from the script, AND every command it removes absent from SKILL.md, the script's docstring/help text and test/*.sh), keeps the "no key/link/proof file" e2e check green, leaves old files on disk alone. Sizes are changed lines (code + tests + text), estimated from the map. Every part below is at or under 800.

Execution order (leaves before trunks; the plan's numbers kept as names; fix round 1, review M1):
E0 -> G1 -> D1 -> D2 -> D5 -> D7 -> D11a1 -> D11a2 -> D12 -> D4 -> R1 -> D3 -> D9 -> D6 -> D8a -> D8b -> D10a -> D10b -> D11b.
Order check (fix round 1): an AST call graph of all 3,059 top-level names over this order and these lists finds 0 cases where a part deletes a name that a LATER part's function still calls. Moves made to get there: take_setup_run and _setup_run_path D1 -> D11a2; _linked_exactly D1 -> D3; APPROVAL_STEP D2 -> D4; agent_name_refused D7 -> D9; is_main_code_input added to D4; D11a and D3 now run before D9, and D3 and D9 before D6; D11a split so the rekey family (rekey_doctor_lines reads _heal_mark_path and HEAL_AGAIN_STEPS) goes first; pickup_form, recent_folders, _transcript_cwd, known_folders, linkable, _login_poll_loop taken out of every delete list (kept callers). Each builder re-runs this check at part start.
Rewire pieces (not deletes; own card each): R1 only (below). R0 is gone (surprise 5 decided). R2 is parked (XLI-608).

- E0 e2e piece before D1 (~30, test/e2e-install.sh only; review H1). Exact change: in check_install_hook (step 5), delete the agent-name check, lines 225-235 (the "Review 1 LOW (XLI-420)" comment, the ds_script lookup, the `python3 -I "$ds_script" auto-name` run and its pass/fail "the agent name picked here is ..."). Put in its place one check of the same step: after the not-signed-in /datastash:install, the HOME's datastash config folder holds no per-agent key file, no enroll record and no made marker ("step 5: the not-signed-in install registered no agent"). Drop the now-unused `want` argument: run_folder lines 131, 138, 142 and check_install_hook's calls (182, 206) and signature (211). The "dds sync you@email.com" check (215-224) stays as is. Nothing loosened: the one check removed tests code D1 deletes; the new one tests what the new path promises.
- G1 gate before D1 (process, no code; review M4): every fleet computer signed in on plugin 1.0.97+ (our agents reinstalled) before D1. Checked with the fleet read (each computer's version and a login marked computer); one that is not gets a typed dds sync first.
- D1 auto-setup leaves (~730: code ~310, tests ~410, text ~10). Delete: cmd_auto_name + "auto-name" table entry (35470); auto_setup_wake, auto_setup_due, AUTO_SETUP_AI/RETRY/WAIT and the call in _listen_start; login_setup_kick, fleet_setup_kick, cmd_fleet_setup + "fleet-setup" table entry (35482), SETUP_REFUSED_LINE and the call in cmd_check; unlink_made_stray, likely_stray, _parent_without and their calls in cmd_check / doctor_agent_line. NOT here (moved): take_setup_run, _setup_run_path (D11a2), _linked_exactly (D3). Text (review M3): docstring auto-name (scripts/datastash:9-11) and fleet-setup (170-171), so command_usage() stops listing them; "auto-name" in CLEAN_DS_MAIN_OK (12650); the "datastash auto-name" hint in cmd_status_set's die line (14852). Tests: test_setup SelfSetup/TempAndSystem/WhoAreYou/SetupRow auto-setup cases, test_xli493 fleet-setup cases, test_fleet_key fleet_setup cases, test_refused_key_heals and test_xli515 stray cases; test_xli477.py:268 (HOOK_ONLY "fleet-setup --name a --folder /x"), :277 (BY_HAND "auto-name") and :316 ("fleet-setup" in the not-allowed list).
- D2 enroll / approval leaves (~780: code ~375, tests ~400). Delete: enroll, advance, _first_key, _pickup, _mint_lock, _approval, _approval_on_fresh_token, _update_enrolled, AGENT_APPROVAL_PATH, APPROVAL_POLL_SECONDS; the enroll() call in _login_poll_loop (10844; the device-flow login stays, surprise 5); _listen_waiting + waiting_record and their calls in _listen_start, cmd_check, _here_root, is_private; login_approval_note + APPROVAL_TOOL_RE / APPROVAL_CODES / LOGIN_APPROVE_* and its call in cmd_agent_tool. NOT here: APPROVAL_STEP (its user _main_on goes in D4). Tests: test_plugin Xli375 + approval cases, test_keys enroll cases, test_off NoCallsWhenOff, test_private Recording, test_proof enroll cases.
- D5 self-bind leaves (~350: code ~90, tests ~260). Delete: self_bind, pending_proof_path, SELF_BIND_TIMEOUT and the call in _check_counts; own_id_part if the person path of _check_counts does not use it (check at start). Tests: test_xli498 (most), test_xli472 own_id_part cases.
- D7 link leaves (~360: code ~115, tests ~230, text ~15). Delete: cmd_link + "link" table entry (35468), the "datastash link" wording in LINK_NOTE users (cmd_check, _resolve), in cmd_api's die line (8123) and in _timer_workbook's die line (8435), _mark_refused (cmd_status_send, outbox_send keyed). NOT here: agent_name_refused (cmd_fetch still calls it; D9). KEEP (R2 parked, XLI-608): cmd_watch and cmd_share code, cmd_share's die lines (8177) word for word, listen_target, agent_for. Text (M3): docstring link (scripts/datastash:12-13); "link" in CLEAN_DS_MAIN_OK (12650); SKILL.md:98 (step 2 "If this folder is not linked yet: `datastash link ...`") and SKILL.md:240 ("Link this folder to datastash agent <name>.": `datastash link ...`). Tests: test_install / test_off / test_plugin / test_private / test_status cmd_link cases (LinkRefusals, LinkGate).
- D11a1 rekey family (~300: code ~175, tests ~125). Delete: own_rekey (+ its _listen_loop call), _rekey, _rekey_result, REKEY_RETRY, REKEY_WHY, rekey_why_not, rekey_possible (+ its _check_counts call), _rekey_mark_path, rekey_doctor_lines (+ the cmd_doctor call). Tests: test_xli504 rekey cases, test_refused_key_heals rekey/doctor cases.
- D11a2 key-heal family (~540: code ~330, tests ~200 = rest of test_refused_key_heals, text ~10). Delete: take_setup_run, _setup_run_path (moved from D1); cmd_key_heal + "key-heal" table entry (35482), key_heal_kick (calls in cmd_check, cmd_prompt), heal_due, heal_claim, _listen_heal (+ its _listen_loop call), key_heal, _heal_told, _heal_ask, _replace_why_not, _heal_replace, _heal_mark_path, _heal_result, _heal_why, HEAL_REPLACE_CODES, HEAL_WHY, HEAL_RUN_REFUSED_LINE, HEAL_TRIES, HEAL_RETRY_WAIT, HEAL_AGAIN_STEPS, _own_folder, _move_status. Text (M3): docstring key-heal (scripts/datastash:172-174); the key-heal sentence in WHATS_NEW (33204). Tests: test_refused_key_heals (rest of the file, 577 in all with D11a1), test_plugin _heal_ask case.
- D12 pre-1.0.92 compat (~600). Delete: the SIGNIN_LEGACY / SIGNIN_OLD branches, legacy_warning, _legacy_deadline, LEGACY_DAYS, LEGACY_WARN_DAYS, AI_LEGACY_NOTE; old_inbox_check, _old_inbox_path, OLD_INBOX_*; clean_legacy_line, CLEAN_LEGACY_*; _old_cli_entry, OLD_CLI_GLOBS; _jobs_old_paths_*, _jobs_old_tab, JOBS_OLD_TAB, JOBS_LEGACY_*. KEEP: the device-flow login (cmd_login, _login_poll, _login_poll_loop, _start_code, device_sign_in; surprise 5). Tests: test_plugin legacy cases, test_clean / test_xli477 legacy line, test_xli508 old inbox, test_xli435 / test_xli517 / polish old CLI, test_xli397 / test_xli511 jobs old paths.
- D4 main KEY parts only (~440: code ~180, tests ~250, text ~10). Delete: make_main_dir; _main_on, _main_finish, _main_key_works, _main_workbook and cmd_main's --on / --workbook / --key branches; APPROVAL_STEP (moved from D2; only _main_on used it); MAIN_KEY_FILE, MAIN_KEY_RE, PERSON_KEY_RE and their fallbacks in read_key / read_main_key; MAIN_PICKUP_RE, MAIN_CODE_TOOL/INPUT/KEYS, main_code_answer_ok, is_main_code_call (+ its use in tool_carries_datastash), is_main_code_input (9003; review M1); private_link_refusal, private_helper_header's keyed branch. NOT: MAIN_DIR, MAIN_MARKER, MAIN_CONF, main_root, _marker_token, _main_default, _person_conf (surprise 7). Text (M3): docstring main --on / --workbook (scripts/datastash:139-142); person_setup's docstring line naming main --on (8584); SKILL.md:253-254 (step 2 "Run `datastash main --on`" and step 3) and the "several agent workbooks" sentence of SKILL.md:255. Tests: test_plugin main-key / main-code / marker-key cases, test_onboarding read_main_key cases, test_xli434 helper-key case. e2e: retire person-wake-test.sh.
- R1 rewire before D3 (~100; own card; review R1). Exact scope: (1) typed "put NAME back on dds" and "add NAME to dds" on computer_cred(): install_answer / record_back_on only clear the off mark, never call enroll_folder (datastash makes the folder agent on its next call); (2) the not-signed-in path stops needing a computed agent name: no_agent_setup_note's not-signed-in line, _install_prompt, login_step_prompt and _sets_up_here (1812) no longer call auto_name / auto_setup_name; (3) recent_folders / known_folders stay as the source for leave/add (surprise 15). Tests: the typed back_on/add lines on the computer sign-in fixture register nothing; the not-signed-in line and /datastash:install text are unchanged. Not to touch: the keyed path (D3 deletes it).
- D3 register + naming trunk (~760; split D3a register / D3b naming if over at start). After R1. Delete: _login_install_locked, _login_install, _auto_setup_stopped, _linked_exactly (moved from D1), _register, _register_once, _free_name, enroll_folder, _covered, _folder_has_agent, ENROLL_FILE / _enrolled / _set_enrolled / _forget_enrolled / _EnrollFileLock and the _enrolled reads in kept trunks; auto_name, auto_setup_name, claude_md_name, fallback_name, _next_name, _name_gone_elsewhere, _folder_uninstalled, new_name_refused / _known_name (cmd_api and command_tool guards), AGENT_REGISTER_PATH / NEW_NAME_PATHS; the save_agent / save_agent_answer / PICKUP_PATH / AGENT_KEY_PATH / pickup_form call sites die with _login_install here. KEEP: recent_folders, _transcript_cwd, known_folders (surprise 15). Tests: test_install ReservedWords / PlainNames / OldStyleNames / FreshHome / HomeFolderInstall, test_xli436 HomeNameIsAutomatic, test_xli470, test_xli515 naming cases, test_xli509 Junk.
- D9 key ask / pickup leaves (~740: code ~330, tests ~400, text ~10). After D3 and D11a2 (their callers are gone by then). Delete: cmd_fetch + "fetch" table entry (35468); agent_name_refused (moved from D7); pickup_binding's ledger_agent_key branch, PICKUP_PATH, AGENT_KEY_PATH; collect_after_mint, collect_key, bind_session_agent, save_agent, save_agent_answer and the command_tool call; _replace_mark_path, _replace_marks, replaced_now and its _prompt_hook call; the call sites in login_install (kept); the keyed read_key branch of dds_key and _dds_key. KEEP new_challenge, verifier_path, read_verifier, challenge_of, PENDING, pickup_form, _pickup_secret, strip_challenge (surprises 6, 8). Text (M3): docstring fetch (scripts/datastash:5-8); "fetch" in CLEAN_DS_MAIN_OK (12650); SKILL.md:91-97 (section "A new key on this computer": ledger_agent_key, `datastash fetch`; step 2 at :98 already went in D7) and SKILL.md:238 (the "Get dds agent <name> a new key on this computer." notice line that points to that section). Tests: test_install install-collect cases, test_plugin PickupBinding, test_xli509/511 save_agent cases; test_skill.py:52 (asserts "datastash fetch" IS in Part 2: drop that needle); test_chatstash / test_setup use save_agent as a FIXTURE: class (b), move them, never delete.
- D6 proof trunk (~440: code ~145, tests ~300). After D3 (_enrolled read PROOF_RE) and D9 (save_agent read proof_path). Delete: _own_proof, _own_register_proof, INBOX_SELF_TOOLS, NO_PROOF_TOOLS, read_proof, proof_path, PROOF_RE, the proof read in _own_agent_record, proof_file_deny + PROOF_DENY + PROOF_FILE_RE and its call in cmd_agent_tool. KEEP proof_binding as the strip of an AI-sent agent_proof (surprise 8). Tests: test_proof, test_xli530 proof cases, test_xli504/515 proof_path cases, test_key_guards proof-file cases.
- D8 link trunk: SPLIT (resolve() has ~10 kept callers; not writable in 10 lines). R2 is NOT needed first (parked, XLI-608).
  - D8a (~600): only_agent, unlinked_agents, _fallback_allowed, _unreadable_agent_configs and their uses in cmd_check, listen_target, session_agent, welcome_here, implement_prompt_context, _no_agent_notices, _listen_start, login_agent. KEEP listen_target itself and cmd_watch's die line (R2 parked): on the new path it still returns None. Tests: test_plugin only-agent / fallback cases, test_xli503 fallback, test_xli515 unlinked.
  - D8b (~650): _link_owner, _links_into_main and the keyed link records in _resolve / linked_folder / agent_for (keep the person's _person_conf route and main_root). KEEP: linkable (recent_folders and setup_row_cells call it), agent_for itself and cmd_share's code and die lines (R2 parked). Tests: test_plugin MainFolderIdentity / Files link cases, test_status link cases.
- D10 listener key path + read_key agent branch: SPLIT (read_key has 71 callers).
  - D10a (~700): _listen_loop's keyed branches (refused-key park, key_works; the own_rekey / _listen_heal calls are gone after D11a1/D11a2), drop_spares + the spare family, the keyed standby (_standby, _take_standby_lock, standby_path, STANDBY_GRACE_SECONDS, _drop_standby_locks), PARK_CHECK only where keyed; keep the person listener. Tests: test_plugin Xli374 keyed, test_wake park cases, test_xli504 spares.
  - D10b (~800, may need D10c): read_key's ldgr_ag agent branch and the key_path() users (cmd_api, cmd_status, cmd_status_set, notice_text, park_agent, remove_local_targets and the other keyed readers); the e2e clean-up loops over per-agent key files; retire wake-test.sh and e2e_waits_501.py. Check at start: group the 71 callers so each part is <= 800.
- D11b (~450): read_agent_answer, AGENT_ANSWER_RE (its other user collect_key went in D9) and the keyed branches in sync_typed_input, note_input, note_signers, login_uninstall, _install_prompt (surprise 9 check first); setup_state's "key" stage codes; doctor_agent_line's keyed lines; host_proof_lines + cmd_host_proof only if surprise 10 is cleared. Tests: test_email_signin / test_install / test_onboarding answer-key cases, test_xli508 key-stage cases, test_xli489 host-proof cases (if deleted).

Total delete (map estimate): code ~3,500-4,000 lines + tests ~4,500. The plan's ~10,000 counted the keyed branches inside trunks; those are in D3, D8, D10 and D11b, which is why those parts split.

## Full symbol tables (static callers; callers that are not dead are in bold; "live caller" rows are explained above)
### A1 register / enroll / approval wait

| symbol (line, lines) | verdict | callers (live ones in **bold**) | unit tests |
|---|---|---|---|
| AGENT_REGISTER_PATH (2740, 1) | live caller | **NEW_NAME_PATHS**, _login_install, **_register_once**, _rekey, self_bind | dds_main_name_private email_signin fleekey install off plugin plugin_polish_1201 private refused_key_heals signin_batch x470 x492 x493 x494 x498 x504 x509 x511  |
| NEW_NAME_PATHS (2742, 1) | live caller | **cmd_api** | - |
| ENROLL_FILE (2746, 1) | live caller | **_enrolled**, **_forget_enrolled**, **_set_enrolled**, _update_enrolled | off plugin proof |
| APPROVAL_POLL_SECONDS (2748, 1) | DEAD | _listen_waiting | plugin |
| recent_folders (2793, 38) | STILL USED (surprise 15) | **_leave_folders**, enroll, **known_folders** | off plugin private |
| _transcript_cwd (2771, 15) | STILL USED (surprise 15) | **recent_folders** | - |
| known_folders (2788, 3) | STILL USED (surprise 15) | **_known_match** | off |
| _enrolled (2833, 12) | live caller | **_covered**, _first_key, **_free_name**, **_known_name**, **_leave_folders**, **_no_agent_notices**, **_set_enrolled**, _update_enrolled, advance, enroll, **install_update_lines**, **turn_off**, wait | off plugin |
| _forget_enrolled (2847, 11) | live caller | **_forget_login** | - |
| _set_enrolled (2860, 13) | live caller | _first_key, **_register_once**, advance, **remove_agent_here** | off private |
| _update_enrolled (2875, 8) | DEAD | _first_key, advance | - |
| _EnrollFileLock (2885, 15) | live caller | **_forget_enrolled**, **_set_enrolled**, _update_enrolled | - |
| waiting_record (2902, 17) | DEAD | **_here_root**, **_listen_start**, **cmd_check**, **is_private** | off plugin |
| _covered (2921, 5) | live caller | enroll, **enroll_folder**, **status_prompt_context** | - |
| _folder_has_agent (2928, 3) | live caller | _first_key, advance, **install_update_lines** | - |
| _register (2946, 8) | live caller | _first_key, enroll, **enroll_folder** | - |
| _register_once (2956, 31) | live caller | **_register** | install |
| enroll (2993, 42) | DEAD | _login_poll_loop | keys off plugin private proof |
| enroll_folder (3037, 29) | live caller | **install_answer** | - |
| install_answer (16207, 20) | live caller | **cmd_status_verify** | - |
| record_back_on (11618, 12) | live caller | **install_answer** | - |
| _mint_lock (3068, 12) | DEAD | advance | - |
| advance (3109, 55) | DEAD | _listen_waiting, enroll | plugin private |
| _first_key (3166, 60) | DEAD | advance | plugin |
| _pickup (3228, 5) | DEAD | _first_key | - |
| _listen_waiting (3627, 50) | DEAD | **_listen_start** | - |
| AGENT_APPROVAL_PATH (2744, 1) | DEAD | _approval | plugin private |
| _approval (3082, 11) | DEAD | _approval_on_fresh_token, advance | - |
| _approval_on_fresh_token (3095, 12) | DEAD | advance | - |
| approval_url (8844, 8) | live caller | _main_key_works, **load_status**, login_approval_note, **send_typed_answer**, **send_typed_clear** | plugin |
| APPROVAL_STEP (8839, 3) | DEAD | _main_on | plugin |
| login_approval_note (9955, 46) | DEAD | **cmd_agent_tool** | plugin |
| APPROVAL_TOOL_RE (9945, 1) | DEAD | login_approval_note | - |
| APPROVAL_CODES (9946, 1) | DEAD | login_approval_note | - |
| LOGIN_APPROVE_OPENED (9948, 1) | DEAD | login_approval_note | plugin |
| LOGIN_APPROVE_LINK (9949, 1) | DEAD | login_approval_note | plugin |
| LOGIN_APPROVE_NONE (9951, 2) | DEAD | login_approval_note | plugin x530 |

### A2 auto-setup / auto-name / -2 names

| symbol (line, lines) | verdict | callers (live ones in **bold**) | unit tests |
|---|---|---|---|
| cmd_auto_name (8861, 46) | DEAD | command_table | off plugin private status |
| auto_name (8793, 44) | live caller | **_install_prompt**, **auto_setup_name**, cmd_auto_name, **login_step_prompt** | install plugin signin_batch x436 x470 x504 x509 x511 x515 |
| claude_md_name (8742, 21) | live caller | **_install_prompt**, _login_install_locked, **auto_name** | x515 |
| _folder_name (8765, 4) | live caller | **_free_name**, **_session_name**, **auto_name**, likely_stray, **setup_row_cells** | install |
| fallback_name (8771, 7) | live caller | **_free_name**, **auto_name** | install |
| _next_name (8780, 6) | live caller | **_free_name**, _login_install, **auto_name**, **auto_setup_name**, **command_tool** | - |
| _free_name (2933, 11) | live caller | **_register_once** | install x436 x470 |
| new_name_refused (8709, 8) | live caller | **cmd_api**, **command_tool** | - |
| _known_name (8703, 4) | live caller | **new_name_refused** | - |
| auto_setup_check (6101, 17) | live caller | **cmd_api**, cmd_auto_name, **cmd_status** | outbox plugin repeats share timer x416 |
| auto_setup_name (33778, 40) | live caller | **_sets_up_here**, auto_setup_wake, cmd_fleet_setup, login_setup_kick, **no_agent_setup_note** | setup x504 x509 x511 x515 x556 |
| auto_setup_due (33820, 3) | DEAD | auto_setup_wake, login_setup_kick | - |
| auto_setup_wake (33825, 19) | DEAD | **_listen_start** | fleekey plugin setup x493 x556 |
| AUTO_SETUP_AI (33097, 7) | DEAD | auto_setup_wake | setup x493 |
| AUTO_SETUP_RETRY (33066, 1) | DEAD | auto_setup_due | setup |
| AUTO_SETUP_WAIT (33067, 1) | DEAD | auto_setup_wake | setup x493 |
| no_agent_setup_note (33846, 12) | live caller | **cmd_check** | setup x493 |
| _keyed_agents (33860, 2) | live caller | **fleet_step_prompt**, **no_agent_setup_note**, **signin_ask_due** | - |
| _auto_mark_path (33553, 2) | live caller | auto_setup_due, auto_setup_wake, login_setup_kick, **setup_in_flight** | x493 x515 |
| setup_in_flight (33645, 28) | live caller | **_listen_start**, **cmd_check**, **doctor_agent_line** | x515 |
| login_setup_kick (25208, 18) | DEAD | **cmd_check**, fleet_setup_kick | plugin_polish_1201 x493 x504 x515 |
| fleet_setup_kick (25279, 1) | DEAD | (none) | fleekey |
| cmd_fleet_setup (25260, 17) | DEAD | command_table | fleekey refused_key_heals x493 |
| take_setup_run (25237, 21) | DEAD | cmd_fleet_setup, cmd_key_heal | - |
| _setup_run_path (25233, 2) | DEAD | key_heal_kick, login_setup_kick, take_setup_run | x493 |
| SETUP_REFUSED_LINE (25229, 2) | DEAD | cmd_fleet_setup | - |
| login_install (23456, 21) | live caller | cmd_fleet_setup, **login_step_verify**, **signed_in_block** | plugin plugin_polish_1201 signin_batch x470 x493 x504 x515 x556 |
| _login_install_locked (23479, 25) | DEAD | **login_install** | - |
| _login_install (23511, 115) | DEAD | _heal_replace, _login_install_locked | plugin refused_key_heals |
| _auto_setup_stopped (23506, 3) | DEAD | _login_install | - |
| _made_path (33560, 2) | live caller | _heal_replace, **_install_prompt**, _login_install, _login_install_locked, login_install, unlink_made_stray | plugin_polish_1201 refused_key_heals x515 |
| unlink_made_stray (33582, 36) | DEAD | **cmd_check** | refused_key_heals x515 |
| likely_stray (33620, 20) | DEAD | **doctor_agent_line** | - |
| _parent_without (33569, 11) | DEAD | likely_stray, unlink_made_stray | refused_key_heals |
| _linked_exactly (33564, 3) | DEAD | _login_install_locked, _parent_without, likely_stray, unlink_made_stray | - |
| _name_gone_elsewhere (33538, 13) | live caller | _login_install, **auto_setup_name** | x493 |
| _folder_uninstalled (33530, 6) | live caller | _auto_setup_stopped, _replace_why_not, **auto_setup_name** | x493 x511 |
| _FolderSetupLock (23414, 31) | live caller | _heal_replace, _login_install_locked, heal_claim, key_heal, own_rekey, **setup_in_flight** | x493 x515 |
| collect_after_mint (27742, 23) | live caller | **command_tool** | - |
| collect_key (27730, 10) | live caller | **collect_after_mint** | - |
| bind_session_agent (26607, 5) | live caller | **collect_after_mint** | install |
| _session_agent_path (26603, 2) | live caller | **_drop_session_agents**, **_enrolled_names_of**, **_remember_name**, **bind_session_agent**, **session_agent** | - |
| spare_agents (24219, 9) | live caller | **drop_spares** | x504 |
| _is_spare (24230, 16) | live caller | **_still_spare**, **spare_agents** | - |
| _still_spare (24383, 4) | live caller | **drop_spares** | - |
| drop_spares (24389, 35) | live caller | **_listen_loop**, **drop_junk** | x504 |
| _remove_spare (24363, 18) | live caller | **drop_junk**, **drop_spares** | - |
| spare_unused_on_server (24282, 49) | live caller | **drop_junk**, **drop_spares** | x504 |
| spare_trash_dir (24333, 2) | live caller | **_trash_agent_files**, **forget_folder_agents_here** | refused_key_heals x504 x509 x511 |
| _spare_check_path (24278, 2) | live caller | **_trash_agent_files**, **drop_spares** | x504 |
| SPARE_STATE_FILES (24214, 3) | live caller | **_is_spare** | - |
| _standby_names_of (24248, 8) | live caller | **_is_spare**, **_trash_agent_files** | - |
| _enrolled_names_of (24258, 13) | live caller | **_is_spare**, **_trash_agent_files** | - |

### A3 main folder / marker / main key / person key / private key branch

| symbol (line, lines) | verdict | callers (live ones in **bold**) | unit tests |
|---|---|---|---|
| MAIN_DIR (317, 1) | live caller | **_fill**, **_key_roots**, **_main_default**, make_main_dir | install key_guards keys x556 |
| MAIN_MARKER (318, 1) | live caller | **BOX_FILES**, **_key_roots**, **_marker_token**, make_main_dir | key_guards keys plugin |
| MAIN_CONF (319, 1) | live caller | **_key_roots**, **main_root**, make_main_dir, **person_setup** | plugin |
| MAIN_KEY_FILE (320, 1) | live caller | _main_on, **read_key**, **read_main_key** | plugin / e2e: person-wake-test.sh |
| MAIN_KEY_RE (263, 1) | live caller | **read_key**, **read_main_key** | - |
| PERSON_KEY_RE (258, 1) | live caller | **read_key** | - |
| MAIN_PICKUP_RE (266, 1) | live caller | **main_code_answer_ok** | plugin |
| MAIN_CODE_TOOL (268, 1) | live caller | **is_main_code_call** | plugin |
| MAIN_CODE_INPUT (269, 1) | live caller | **is_main_code_input** | - |
| MAIN_CODE_KEYS (270, 1) | live caller | **main_code_answer_ok** | - |
| _marker_token (1541, 14) | live caller | **main_root**, make_main_dir | plugin |
| main_root (1557, 26) | live caller | **_acts_as_agent**, **_fallback_allowed**, _listen_heal, **_listen_start**, **_listener_line**, _replace_why_not, **_resolve**, **auto_name**, **auto_setup_name**, **cmd_api**, **cmd_check**, cmd_link | refused_key_heals x503 x515 |
| _main_default (1535, 4) | live caller | **main_root** | - |
| _person_conf (1585, 8) | live caller | _parent_without, **_resolve**, **person_for** | - |
| _links_into_main (1595, 4) | live caller | **_resolve** | - |
| make_main_dir (8610, 25) | DEAD | (none) | plugin |
| read_main_key (516, 3) | live caller | _main_on, **_person_call**, **cmd_filter** | onboarding plugin |
| _main_key_works (10518, 14) | DEAD | _main_on | - |
| _main_on (10448, 22) | DEAD | **cmd_main** | - |
| _main_finish (10534, 31) | DEAD | _main_on | - |
| _main_workbook (10567, 12) | live caller | **cmd_main** | - |
| main_code_answer_ok (8988, 13) | live caller | **is_main_code_call** | - |
| is_main_code_call (9015, 13) | live caller | **tool_carries_datastash** | - |
| private_helper_header (11890, 26) | live caller | **cmd_token** | x434 |
| private_link_refusal (11931, 15) | DEAD | cmd_link | - |
| PRIVATE_LINK (11786, 1) | live caller | **private_answer** | - |

### A4 session proofs / proof binding / self-bind

| symbol (line, lines) | verdict | callers (live ones in **bold**) | unit tests |
|---|---|---|---|
| PROOF_RE (2750, 1) | live caller | **_enrolled**, **read_proof**, self_bind | - |
| proof_path (2754, 2) | live caller | **read_proof**, **save_agent**, self_bind | proof refused_key_heals x498 x504 x515 |
| read_proof (9127, 3) | live caller | _heal_ask, **_own_agent_record**, **_own_proof**, **_own_register_proof**, self_bind | x498 x504 x530 |
| pending_proof_path (3988, 3) | DEAD | self_bind | x498 |
| SELF_BIND_TIMEOUT (3993, 1) | DEAD | self_bind | - |
| self_bind (3996, 55) | DEAD | **_check_counts** | x498 |
| own_id_part (3981, 5) | live caller | **_check_counts** | x472 |
| PROOF_ARG (9119, 1) | live caller | **cmd_agent_tool**, **proof_binding** | x530 |
| NO_PROOF_TOOLS (9120, 1) | live caller | **_own_proof** | - |
| PROOF_DENY (9121, 2) | live caller | **proof_file_deny** | x435 |
| PROOF_FILE_RE (9123, 1) | live caller | **proof_file_deny** | x498 |
| _proof_server (9153, 5) | live caller | **_own_proof**, **proof_binding** | - |
| _own_proof (9160, 21) | live caller | **proof_binding** | - |
| INBOX_SELF_TOOLS (9183, 1) | live caller | **_own_proof** | - |
| _own_register_proof (9186, 11) | live caller | **_own_proof** | - |
| proof_binding (9199, 16) | live caller | **cmd_agent_tool** | x530 |
| proof_file_deny (9217, 17) | live caller | **cmd_agent_tool** | key_guards |

### A5 folder links / linkable / link-unlink / refused folders / heal

| symbol (line, lines) | verdict | callers (live ones in **bold**) | unit tests |
|---|---|---|---|
| linkable (2758, 11) | live caller | _login_install, _replace_why_not, **auto_setup_name**, **install_answer**, **recent_folders**, **save_agent**, **setup_row_cells** | plugin setup x509 |
| LINK_NOTE (2322, 1) | live caller | **_resolve**, **cmd_check** | plugin |
| cmd_link (4928, 56) | DEAD | command_table | install off plugin private status |
| _link_owner (1790, 20) | live caller | _parent_without, **_resolve** | - |
| unlinked_agents (2399, 5) | live caller | **_listen_start**, **_no_agent_notices**, **only_agent** | x515 |
| only_agent (2406, 5) | live caller | **cmd_check**, **implement_prompt_context**, **listen_target**, **session_agent**, **welcome_here** | plugin |
| _fallback_allowed (2429, 5) | live caller | **_no_agent_notices**, **cmd_check**, **implement_prompt_context**, **listen_target**, **session_agent**, **welcome_here** | x503 |
| linked_folder (13638, 9) | live caller | **_here_root**, **_listen_loop**, **_status_remind**, **own_status_missing**, **private_helper_header**, **save_own_status**, **setup_state** | - |
| _mark_refused (10141, 8) | live caller | **cmd_status_send**, **outbox_send** | - |
| heal_scopes (6316, 24) | live caller | **self_update** | - |
| agent_name_refused (8719, 6) | DEAD | cmd_fetch, cmd_link | - |
| _no_agent_in_main (4877, 4) | live caller | **cmd_api**, cmd_fetch, cmd_link, **cmd_status_set** | - |

### A6 key ask / pickup / PKCE / dds key / listener key / pending replace / fleet mark

| symbol (line, lines) | verdict | callers (live ones in **bold**) | unit tests |
|---|---|---|---|
| PICKUP_PATH (251, 1) | DEAD | _heal_ask, _login_install, _pickup, _rekey, cmd_fetch | email_signin fleekey install plugin plugin_polish_1201 refused_key_heals x493 x504 x511 x515 x556 |
| PENDING (349, 1) | live caller | **_fill**, **_lookup_code_path**, **lookup_setup**, **new_challenge**, **verifier_path** | fingerprint install lookups plugin x493 |
| PICKUP_TOOL_RE (350, 1) | live caller | **pickup_binding**, **strip_challenge** | plugin |
| pickup_form (447, 2) | STILL USED (surprise 6) | _heal_ask, _login_install, _pickup, **_pickup_secret**, _rekey, cmd_fetch | - |
| pickup_binding (451, 14) | live caller | **cmd_agent_tool** | plugin |
| strip_challenge (467, 7) | live caller | **cmd_agent_tool**, **pickup_binding** | - |
| new_challenge (424, 12) | live caller | **lookup_setup**, **pickup_binding** | plugin |
| verifier_path (420, 2) | live caller | cmd_fetch, **collect_after_mint**, **new_challenge**, **read_verifier** | install plugin |
| read_verifier (438, 7) | live caller | cmd_fetch, **collect_after_mint**, **is_main_code_input**, **lookup_setup** | plugin |
| challenge_of (415, 3) | live caller | _first_key, _heal_ask, _login_install, _rekey, **is_main_code_input**, **new_challenge** | email_signin install lookups plugin |
| AGENT_KEY_PATH (2743, 1) | DEAD | _first_key, _heal_ask, _login_install, _rekey | email_signin fleekey plugin refused_key_heals x493 x504 x515 x556 |
| cmd_fetch (4883, 43) | DEAD | command_table | install plugin |
| save_agent (3347, 29) | live caller | _first_key, _heal_ask, _login_install, _rekey, **collect_after_mint** | chatstash fleekey install refused_key_heals setup x470 x504 x508 x509 x511 x556 |
| key_path (391, 4) | live caller | **cmd_api**, **cmd_check**, cmd_fetch, **cmd_status**, **cmd_status_set**, **notice_text**, **park_agent**, **person_setup**, **read_key**, **remove_local_targets**, **save_agent**, **setup_findings** | e2e_waits_501 chatstash install off plugin proof refused_key_heals status time_per_card x493 x498 x504 x515 / e2e: e2e-real.sh e2e_waits_501 |
| read_key (508, 6) | live caller | **_check_item**, **_dds_key**, **_dds_update_agent**, **_est_server_off**, **_held_agent**, **_install_prompt**, **_is_spare**, **_jobs_clean_tab**, **_keyed_agents**, **_keyed_here**, **_listen_loop* | e2e_waits_501 command_table email_signin fleekey hello key_guards keys off outbox plugin private refused_key_heals repeats setup share status step_heartbeat tim / e2e: e2e_waits_501 |
| dds_key (34433, 6) | live caller | **cmd_dds**, **cmd_dds_implement**, **write_dds_rows**, **write_setup_row** | - |
| _dds_key (21110, 11) | live caller | **_asks_read** | onboarding |
| key_works (2625, 5) | live caller | **_check_counts**, **_listen_loop** | chatstash plugin x472 |
| PARK_CHECK_SECONDS (280, 1) | live caller | **_beat_loop**, **_park**, **_standby**, **status_refresher** | plugin wake x521 |
| _replace_mark_path (23771, 2) | DEAD | _heal_replace, _replace_why_not, login_install | refused_key_heals |
| _replace_marks (23775, 12) | DEAD | rekey_doctor_lines | - |
| replaced_now (2609, 9) | live caller | **_prompt_hook** | - |
| HEAL_REPLACE_CODES (23751, 1) | DEAD | _replace_why_not | - |
| fleet_login (25158, 7) | live caller | **_agent_remove**, **_un_server**, **computer_step**, **computer_step_prompt**, **fleet_step**, **fleet_step_prompt**, **remove_prompt**, **signed_out_setup_rows**, **uninstall_ask** | fleekey x556 |
| FLEET_LOGIN_FILE (25074, 1) | live caller | **fleet_join**, **fleet_login** | fleekey x493 x530 |

### A7 repair / doctor stuck states / key heal / rekey / per-agent answer keys / host proof

| symbol (line, lines) | verdict | callers (live ones in **bold**) | unit tests |
|---|---|---|---|
| STUCK_KINDS (11021, 1) | live caller | **_person_asks_of**, **norm_person_asks** | - |
| setup_state (7623, 80) | live caller | **setup_state_kick** | x508 |
| SETUP_STAGES (7509, 1) | live caller | **setup_for_status** | - |
| rekey_doctor_lines (23685, 50) | DEAD | **cmd_doctor** | refused_key_heals x504 |
| doctor_agent_line (6120, 58) | live caller | **cmd_doctor** | x475 x504 x515 x556 |
| key_heal_kick (23809, 21) | DEAD | **cmd_check**, **cmd_prompt** | refused_key_heals |
| heal_due (23832, 18) | DEAD | heal_claim | - |
| heal_claim (23852, 18) | DEAD | _listen_heal, key_heal_kick | - |
| _listen_heal (23872, 18) | DEAD | **_listen_loop** | refused_key_heals |
| cmd_key_heal (23892, 17) | DEAD | command_table | refused_key_heals |
| key_heal (23911, 41) | DEAD | _listen_heal, cmd_key_heal | refused_key_heals |
| _heal_told (23954, 8) | DEAD | key_heal | - |
| _heal_ask (23964, 61) | DEAD | key_heal | plugin |
| _replace_why_not (24037, 22) | DEAD | key_heal | - |
| _heal_replace (24066, 48) | DEAD | key_heal | - |
| _heal_mark_path (23767, 2) | DEAD | _heal_result, heal_claim, heal_due, key_heal, rekey_doctor_lines | refused_key_heals |
| _heal_result (23793, 14) | DEAD | key_heal | - |
| _heal_why (23789, 2) | DEAD | _heal_replace, key_heal | - |
| HEAL_TRIES (23763, 1) | DEAD | _listen_heal, heal_due, key_heal | - |
| HEAL_WHY (23752, 10) | DEAD | _heal_why | - |
| _own_folder (24027, 8) | DEAD | _heal_replace, _replace_why_not | - |
| _move_status (24116, 13) | DEAD | _heal_replace | - |
| own_rekey (24131, 27) | DEAD | **_listen_loop** | x504 |
| _rekey (24160, 52) | DEAD | own_rekey | plugin |
| _rekey_result (23671, 12) | DEAD | _rekey, own_rekey | - |
| _rekey_mark_path (23631, 2) | live caller | _rekey_result, own_rekey, rekey_doctor_lines, **rekey_why_not** | x504 |
| rekey_why_not (23635, 20) | live caller | **rekey_possible** | - |
| rekey_possible (23657, 2) | live caller | **_check_counts**, own_rekey | - |
| REKEY_WHY (23661, 8) | DEAD | _rekey | - |
| save_agent_answer (26734, 7) | live caller | _heal_ask, _login_install, _rekey, **collect_after_mint** | install x509 x511 |
| read_agent_answer (26743, 4) | live caller | **_install_prompt**, **login_uninstall**, **note_input**, **note_signers**, **sync_typed_input** | email_signin install onboarding |
| AGENT_ANSWER_RE (20745, 1) | live caller | **collect_key**, **read_agent_answer** | - |
| host_proof_lines (15726, 37) | live caller | **cmd_host_proof** | x489 |
| cmd_host_proof (15765, 4) | live caller | **cmd_doctor** | - |

### A8 pre-1.0.92 compat

| symbol (line, lines) | verdict | callers (live ones in **bold**) | unit tests |
|---|---|---|---|
| SIGNIN_LEGACY (5086, 1) | live caller | **_change_signin**, **_decide_signin**, **_signin_ok**, **effective_signin**, **legacy_warning**, **session_sign_in**, **setup_state**, **signin_doctor_line** | plugin |
| SIGNIN_OLD (5088, 1) | live caller | **_decide_signin**, **_signin_ok**, **hooks_offer_sign_in** | plugin |
| legacy_warning (5230, 24) | live caller | **session_sign_in** | - |
| _legacy_deadline (5188, 2) | live caller | **effective_signin**, **legacy_warning**, **signin_doctor_line** | - |
| LEGACY_DAYS (5089, 1) | live caller | **_legacy_deadline** | - |
| LEGACY_WARN_DAYS (5090, 1) | live caller | **legacy_warning** | - |
| AI_LEGACY_NOTE (5069, 4) | live caller | **session_sign_in** | plugin |
| CLEAN_LEGACY_KEY (11997, 1) | live caller | **clean_legacy_line** | - |
| CLEAN_LEGACY_TOLD (12064, 1) | live caller | **clean_legacy_line** | - |
| CLEAN_LEGACY_LINE (12065, 1) | live caller | **clean_legacy_line** | - |
| clean_legacy_line (12068, 16) | live caller | **cmd_check** | clean x477 |
| OLD_INBOX_EVERY (3240, 1) | live caller | **_listen_loop** | - |
| OLD_INBOX_PAGES (3241, 1) | live caller | **old_inbox_check** | - |
| _old_inbox_path (3279, 2) | live caller | **old_inbox_check** | - |
| OLD_INBOX_LINE (3283, 2) | live caller | **old_inbox_check** | x508 |
| old_inbox_check (3287, 58) | live caller | **_listen_loop** | x508 |
| OLD_CLI_GLOBS (5814, 2) | live caller | **_old_cli_entry**, **path_line** | - |
| _old_cli_entry (5818, 2) | live caller | **_ds_session_path**, **put_on_path** | plugin_polish_1201 x435 x517 |
| JOBS_OLD_TAB (30854, 1) | live caller | **_jobs_old_tab** | - |
| JOBS_LEGACY_JOB (30872, 1) | live caller | **_jobs_update** | - |
| JOBS_LEGACY_ST (30873, 1) | live caller | **_jobs_update** | - |
| _jobs_old_paths_path (30895, 2) | live caller | **_jobs_old_paths_move** | - |
| _jobs_old_paths_move (30904, 23) | live caller | **_jobs_old_paths_here**, **_jobs_update**, **jobs_board** | - |
| _jobs_old_paths_here (30929, 6) | live caller | **_trash_agent_files**, **remove_agent_here** | x511 |
| _jobs_old_tab (31358, 10) | live caller | **_jobs_clean_due**, **_jobs_clean_tab** | x397 |
| cmd_login (10705, 33) | live caller | **command_table** | install plugin |
| _login_poll (10775, 20) | live caller | **cmd_login** | plugin |
| _login_poll_loop (10800, 48) | DEAD | **_login_poll** | plugin |
| device_sign_in (5485, 22) | live caller | **cmd_login**, **session_sign_in**, **sign_in_followup** | - |
| _start_code (5411, 61) | live caller | **cmd_login**, **device_sign_in** | plugin |
