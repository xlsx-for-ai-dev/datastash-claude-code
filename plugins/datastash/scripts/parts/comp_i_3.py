# The person's typed /datastash:install (always all agents, owner 11-23) or /datastash:uninstall (the list, then names or
# "all"); the typed phrases "datastash install" / "datastash uninstall" are the fallback. The key comes through the
# person's connector: the call carries only the S256 challenge; the plugin collects the key with the verifier. Notes carry
# a typed proof over agent ids from the list id (EPM MUST 2); install notes come only from one dedicated answer field
# (MUST 3); an uninstall reaches an agent only as 410 agent_removed, and cleanup touches only the fixed paths (note b).
# XLI-470 (owner): the install command takes only an email (INSTALL_EMAIL_RE); any other argument is never a name
# XLI-530: also "datastash:install" without its slash (review A state 10: it did nothing) and "dds install"
INSTALL_RE = re.compile(r"\s*(?:/?datastash:install|(?:datastash|dds)\s+install)(?:\s+(\S.{0,299}?))?\s*",
                        re.I | re.S)
UNINSTALL_RE = re.compile(r"\s*(?:/datastash:uninstall|(?:datastash|dds)\s+uninstall)(?:\s+(\S.*?))?\s*", re.I | re.S)
# X6: the person's whole typed prompt "make <name> private" / "make <name> public" (names as the list shows them; "all"
# and "this" are not names here, so "make this private" stays an ordinary prompt).
VISIBILITY_RE = re.compile(r"\s*make\s+(\S[^\n]{0,199}?)\s+(private|public)\s*[.!]?\s*", re.I)
VIS_KINDS = ("private", "public")
# The transcript entry Claude Code 2.1.330 writes for a typed plugin slash command (read from a real interactive session,
# test/fixtures/slash-command-2.1.330.jsonl): the message tag first, then the name, then the args only when there are
# some; origin.kind "human", no promptSource, never isMeta (the command's expanded text is a separate isMeta entry with
# the same promptId) or a side chain, entrypoint "cli".
CMD_TAG_RE = re.compile(r"<command-message>(datastash:(?:un)?install)</command-message>\n<command-name>/(datastash:"
                        r"(?:un)?install)</command-name>(?:\n<command-args>([^<]*)</command-args>)?")
CMD_MAX_AGE = 1800  # a command's list and pick are good for this long in the session that showed them
COLLECT_PATH = "/api/v1/agent/collect"  # X1: {verifier, mint_id} -> {agent_id, name, key, answer_key, workbook_id?}
UNINSTALL_SELF_PATH = "/api/v1/agent/uninstall"  # X2: {run_id?} on the agent's own key
UNINSTALL_CONFIRM_PATH = "/api/v1/agent/uninstall/confirm"  # X2: the dead key's one allowed call after 410
NOTE_PROOF_LABEL = "datastash-agents-note/v1"
NOTE_FIELD = "datastash_note"  # the one field of a datastash tool answer an install note is read from (EPM MUST 3)
