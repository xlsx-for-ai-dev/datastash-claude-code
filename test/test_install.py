#!/usr/bin/env python3
"""Offline tests for XLI-390 P1 (plugin 1.0.0): /datastash:install and /datastash:uninstall.
- Install: this agent's key only through collect (the connector call carries the S256 challenge of a verifier made
  here; no code or key in any hook output), saved mode 600 (the answer key in the keychain or mode 600), then the
  fixed-format list (name and public or private, no computer) and the removal line.
- Uninstall: XLI-511 (owner 11-30) replaced the list and the typed names with one question and the person's typed yes
  (test/test_xli511.py); the name parsing these tests still cover serves "make <names> private/public".
- Cleanup: every row of the cleanup table goes, and nothing else; the box goes with its last agent.
- 410 agent_removed: the listener confirms with the dead key and cleans up by itself; a plain 410 does not.
- Review 1 (cycle 2): the slash commands pass the typed check in the real Claude Code 2.1.330 shape
  (test/fixtures/slash-command-2.1.330.jsonl and -hooks.json: copied from a real interactive session on a throwaway
  plugin, only renamed to datastash and given placeholder ids and paths) and nothing like it; the list's 'visibility', the
  note proof's exact shape and the note call's exact fields (X2 #467); install notes only from a datastash result's
  _meta.datastash_note (the hook's tool_response or the transcript's mcpMeta) and only for this agent's own id; the
  signer goes last on its own key with the run id; the uninstall turn's own hooks make no folder again; the rotated log
  and the workbook's status copy go; no login path is left.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_install.py"""
import hashlib
import hmac
import io
import json
import os
import re
import stat
import subprocess
import sys
import time
import unittest
from unittest import mock
import uuid
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import BIN, ds  # noqa: E402  (the same harness and plugin copy)
import harness  # noqa: E402

WB = "11111111-2222-3333-4444-555555555555"
OWN, ALPHA, BETA = (str(uuid.UUID(int=i)) for i in (1, 2, 3))
MINT = str(uuid.UUID(int=9))
LIST_ID, RUN = str(uuid.UUID(int=0xA1)), str(uuid.UUID(int=0xB2))
FIXTURES = os.path.join(HERE, "fixtures")
ROOT_PLUGIN = os.path.join(os.path.dirname(HERE), "plugins", "datastash")
KEY, ANSWER = "ldgr_ag_" + "k" * 40, "A" * 43
LIST = {"list_id": LIST_ID, "expires_in_seconds": 600,
        "agents": [{"agent_id": OWN, "name": "web-app", "visibility": "public"},
                   {"agent_id": ALPHA, "name": "alpha", "visibility": "private"},
                   {"agent_id": BETA, "name": "beta", "visibility": "public"}]}
TOOL = "mcp__claude_ai_datastash__"
OWN_TOOL = "mcp__plugin_datastash_datastash__"  # the plugin's own connector (https://getdatastash.com/mcp): trusted by URL
PATCHED = ("CONF", "STATE", "PENDING", "OFF", "MAIN_DIR", "http", "_claude_chain", "_kc", "_stop_listener", "_gone_path", "hook_input",
           "spawn_detached", "_temp_roots", "here_list")


def real_entries(name):
    """The real Claude Code 2.1.330 transcript entries of one typed slash command (its own entry and its isMeta
    companion), from the fixture."""
    with open(os.path.join(FIXTURES, "slash-command-2.1.330.jsonl")) as f:
        rows = [json.loads(x) for x in f if x.strip()]
    own = [r for r in rows if isinstance(r["message"]["content"], str) and f"<command-name>/{name}</command-name>" in r["message"]["content"]][0]
    return own, [r for r in rows if r["promptId"] == own["promptId"] and r is not own][0]


def not_error_stripped(case, v):
    """XLI-530 item 2: every success or information line the prompt hook answers by blocking starts with
    ds.NOT_ERROR_HEAD (Claude Code shows it under "UserPromptSubmit operation blocked by hook:"); a refusal never does
    (review ruling 3). Checked here for every blocked answer, then taken off, so each test still compares the plugin's
    own line."""
    if isinstance(v, dict) and v.get("decision") == "block" and isinstance(v.get("reason"), str) \
            and (v.get("hookSpecificOutput") or {}).get("hookEventName") == "UserPromptSubmit":
        head = ds.NOT_ERROR_HEAD + "\n"
        if v["reason"].startswith(head):
            v = dict(v, reason=v["reason"][len(head):])
            case.assertFalse(ds.is_refusal_line(v["reason"]), v["reason"][:80])
        else:
            case.assertTrue(ds.is_refusal_line(v["reason"]), v["reason"][:80])
    return v


def signed_in_msg(rest=None, agent="web-app", failed=None):
    """XLI-530 item 2: the Stop hook's one success block after an accepted code (then the onboarding lines, `rest`), or,
    with `failed`, the block with the install's own failure line and no onboarding."""
    lines = [ds.SIGNED_IN_HEAD, ds.SIGNED_IN_COMPUTER.format(computer=ds._device_name())]
    lines += [failed] if failed else [ds.SIGNED_IN_AGENT.format(agent=agent)]
    lines.append(ds.NEXT_SESSION_LINE)
    return "datastash: " + ds._plain_typed("\n".join(lines)) + (("\n" + rest) if rest else "")


class Base(unittest.TestCase):
    CONNECTOR_SIGNED_IN = False  # 1.0.23 (card 1): the connector-install tests below set it

    def setUp(self):
        self.saved = {k: getattr(ds, k) for k in PATCHED}
        root = os.path.realpath(harness.tmpdir(self, prefix="install-", dir=harness.ROOT))
        ds._temp_roots = lambda: []  # the throwaway folders live in a temp folder; test_setup.py's TempAndSystem checks the real list
        # XLI-509 D1: these lists name agents set up on other computers too; the this-computer-only list is
        # tested in test_xli509.py (which keeps the real here_list)
        ds.here_list = lambda lst: lst
        ds.CONF, ds.MAIN_DIR = os.path.join(root, "datastash"), os.path.join(root, "datastash main")
        ds.STATE, ds.PENDING, ds.OFF = (os.path.join(ds.CONF, d) for d in ("state", "pending", "off"))
        self.env = os.environ.get("DATASTASH_CONFIG_DIR")
        os.environ["DATASTASH_CONFIG_DIR"] = ds.CONF
        self.folder = os.path.join(root, "web-app")
        os.makedirs(self.folder)
        self.calls, self.answers, self.kc = [], {}, {}
        ds._claude_chain = lambda: [[4242, "start-A"]]
        ds._stop_listener = lambda s: self.calls.append(("stop", s))
        gone = os.path.join(root, "gone-tombstone")
        ds._gone_path = lambda: gone
        self.spawned = []
        ds.spawn_detached = lambda argv, cwd: self.spawned.append((argv, cwd))

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            self.calls.append((method, path, key, body))
            got = self.answers.get(path, (404, {}))
            if got[0] >= 400:
                raise ds.ApiError(got[0], got[1])
            return got[0], "application/json", json.dumps(got[1])
        ds.http = fake_http
        self.kc_works = False  # the fake OS keychain: off (the mode-600 file) unless a test turns it on

        def fake_kc(op, account, value=None):
            if op == "put" and self.kc_works:
                self.kc[account] = value
            return self.kc_works if op == "put" else self.kc.get(account) if op == "get" else self.kc.pop(account, None)
        ds._kc = fake_kc
        # 1.0.23 (card 1): these tests run the connector's install, on a computer whose connector is signed in; one that
        # is not signed in gets the email sign-in line instead (test/test_email_signin.py)
        if self.CONNECTOR_SIGNED_IN:
            real_signed_in = ds.computer_signed_in
            ds.computer_signed_in = lambda deep=False: True
            self.addCleanup(setattr, ds, "computer_signed_in", real_signed_in)

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(ds, k, v)
        if self.env is None:
            os.environ.pop("DATASTASH_CONFIG_DIR", None)
        else:
            os.environ["DATASTASH_CONFIG_DIR"] = self.env

    def transcript(self, sid):
        d = os.path.join(ds.CLAUDE_DIR, "projects", "-install-" + self.id().rsplit(".", 1)[-1][:60])  # one per test
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, f"{sid}.jsonl")

    def typed(self, sid, text, pid, source="typed"):
        v = {"type": "user", "promptId": pid, "message": {"role": "user", "content": text}, "promptSource": source,
             "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())}
        if source == "typed":
            v["origin"] = {"kind": "human"}
        with open(self.transcript(sid), "a") as f:
            f.write(json.dumps(v) + "\n")

    def hook(self, fn, inp):
        ds.hook_input = lambda: inp
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(fn([]), 0)
        return not_error_stripped(self, json.loads(out.getvalue()) if out.getvalue().strip() else None)

    def prompt(self, text, sid="s1", source="typed", entry=None):
        pid = str(uuid.uuid4())
        v = self.hook(ds.cmd_prompt, {"session_id": sid, "prompt": text, "hook_event_name": "UserPromptSubmit",
                                      "cwd": self.folder, "prompt_id": pid, "transcript_path": self.transcript(sid)})
        if not (v or {}).get("decision"):
            self.typed(sid, entry or text, pid, source)  # Claude Code writes the entry after the prompt hook
        return v, pid

    def slash(self, text, sid="s1", **change):
        """The person types a slash command: the real hook input shape (fixture), then the real transcript entries
        Claude Code writes for it (its own entry and the isMeta companion), with `change` applied to its own entry."""
        name, _, args = text[1:].partition(" ")
        with open(os.path.join(FIXTURES, "slash-command-2.1.330-hooks.json")) as f:
            shapes = {h["prompt"].split(" ")[0]: h for h in json.load(f)}
        pid = str(uuid.uuid4())
        inp = dict(shapes["/datastash:uninstall" if "uninstall" in name else "/datastash:install"], session_id=sid,
                   prompt=text, cwd=self.folder, prompt_id=pid, transcript_path=self.transcript(sid))
        v = self.hook(ds.cmd_prompt, inp)
        own, meta = real_entries(name if name in ("datastash:install", "datastash:uninstall") else "datastash:install")
        c = f"<command-message>{name}</command-message>\n<command-name>/{name}</command-name>"
        own = dict(own, promptId=pid, sessionId=sid, message={"role": "user", "content": c + (
            f"\n<command-args>{args}</command-args>" if args else "")},
                   timestamp=time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()))
        for k, val in change.items():
            if val is None:
                own.pop(k, None)
            else:
                own[k] = val
        with open(self.transcript(sid), "a") as f:
            f.write(json.dumps(own) + "\n" + json.dumps(dict(meta, promptId=pid, sessionId=sid)) + "\n")
        return v, pid

    def tool(self, event, name, tool_input=None, answer=None, sid="s1"):
        inp = {"session_id": sid, "hook_event_name": event, "tool_name": TOOL + name, "tool_input": tool_input or {},
               "cwd": self.folder}
        if answer is not None:
            inp["tool_response"] = [{"type": "text", "text": json.dumps(answer)}]
        return self.hook(ds.cmd_agent_tool, inp)

    def installed(self):
        """XLI-556: this folder's agent record on this computer (no key, proof or link of its own)."""
        ds.ensure_dirs()
        ds.write_private(ds.conf_path("web-app"), json.dumps({"name": "web-app", "agent_id": OWN, "workbook_id": WB,
                                                              "projects": [os.path.realpath(self.folder)]}))


def proof_ok(p, kind, targets, pid, typed, own=OWN, answer=ANSWER):
    """X2's checkNoteProof, line for line: exactly these 7 fields, and the MAC over its 9-line proofInput."""
    if sorted(p) != ["agent_id", "iat", "mac", "prompt_id", "typed_at", "typed_sha256", "v"] or p["v"] != 1:
        return False
    if p["agent_id"] != own or p["prompt_id"] != pid or not 0 <= p["iat"] - p["typed_at"] <= 125000:
        return False
    lines = ["datastash-agents-note/v1", own, LIST_ID.lower(), kind, ",".join(sorted(t.lower() for t in targets)), pid,
             hashlib.sha256(typed.encode()).hexdigest(), str(p["typed_at"]), str(p["iat"])]
    return hmac.compare_digest(p["mac"], hmac.new(answer.encode(), "\n".join(lines).encode(), hashlib.sha256).hexdigest())


class Install(Base):

    def test_a_list_without_visibility_shows_private(self):
        lst = ds.norm_list({"list_id": LIST_ID.upper(), "agents": [{"agent_id": ALPHA, "name": "a"},
                                                                  {"agent_id": BETA, "name": "b", "visibility": "public"}]})
        self.assertEqual(lst["list_id"], LIST_ID)
        self.assertEqual([a["shut"] for a in lst["agents"]], [True, False])
        self.assertIsNone(ds.norm_list({"list_id": "list-1", "agents": []}))  # X2's list ids are uuids


    def result_entry(self, sid, tool, note, sidechain=False, tid=None):
        """A datastash connector call and its result as Claude Code writes them to the transcript (after the
        PostToolUse hook): the assistant's tool_use, then the user entry whose mcpMeta holds the server's _meta."""
        tid = tid or "toolu_" + uuid.uuid4().hex[:20]
        call = {"type": "assistant", "isSidechain": sidechain, "uuid": str(uuid.uuid4()), "message": {
            "role": "assistant", "content": [{"type": "tool_use", "id": tid, "name": tool, "input": {"agent_id": OWN}}]}}
        res = {"type": "user", "isSidechain": sidechain, "uuid": str(uuid.uuid4()), "sourceToolAssistantUUID": call["uuid"],
               "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid,
                                                       "content": [{"type": "text", "text": "{}"}]}]},
               "toolUseResult": [{"type": "text", "text": "{}"}], "mcpMeta": {"_meta": {ds.NOTE_FIELD: note}}}
        with open(self.transcript(sid), "a") as f:
            f.write(json.dumps(call) + "\n" + json.dumps(res) + "\n")

    def post(self, sid="s1", tool="ledger_rows_read", response=None, via=OWN_TOOL):
        inp = {"session_id": sid, "hook_event_name": "PostToolUse", "tool_name": via + tool, "tool_input": {},
               "cwd": self.folder, "transcript_path": self.transcript(sid),
               "tool_response": response if response is not None else [{"type": "text", "text": "{}"}]}
        return self.hook(ds.cmd_agent_tool, inp)

    def known_no_key(self):
        """This folder's agent is known here (its record and id) but has no key yet: the agent an install note is for."""
        ds.save_agent("web-app", OWN, KEY, WB, self.folder)
        ds._drop(ds.key_path("web-app"))


AX, AX2, AX3 = (str(uuid.UUID(int=i)) for i in (0x51, 0x52, 0x53))
AX_LIST = dict(LIST, agents=LIST["agents"] + [{"agent_id": AX, "name": "alex", "visibility": "public"},
                                              {"agent_id": AX2, "name": "alex-2", "visibility": "public"}])
A, B, C, BC, SP = (str(uuid.UUID(int=i)) for i in (0x61, 0x62, 0x63, 0x64, 0x65))


def plain(*names, ids=None):
    """A list with these names only (ids in order, made up)."""
    ids = ids or [str(uuid.UUID(int=0x70 + i)) for i in range(len(names))]
    return {"list_id": LIST_ID, "expires_in_seconds": 600,
            "agents": [{"agent_id": i, "name": n, "visibility": "public"} for i, n in zip(ids, names)]}


ABC_LIST = plain("a", "b", "c", "bc", ids=[A, B, C, BC])


def picks_of(text, lst, own=None, reserved=True):
    return ds.resolve_picks(text, ds.norm_list(lst), own, reserved)


class StrictNames(Base):
    """1.0.11 review 1: ONE strict parser for every command that takes agent names. Tokens split at whitespace, commas and
    "and"; a name with spaces only in double quotes; never joined, never a prefix or a fuzzy match; each token equals
    exactly one listed name ignoring case; "all" only alone; any unknown or ambiguous token refuses the whole command."""
    def setUp(self):
        super().setUp()
        self.installed()

    def picks(self, args, lst=AX_LIST):
        self.slash("/datastash:uninstall " + args)
        return self.tool("PostToolUse", "ledger_agents_list", {}, lst)

    def targets(self):
        return self.tool("PreToolUse", "ledger_agents_note", {})["hookSpecificOutput"]["updatedInput"]["targets"]

    def refused(self, out, word):
        self.assertTrue(out["systemMessage"].startswith(f'Not done: "{word}"'), out["systemMessage"])
        self.assertIn("Nothing was removed.", out["systemMessage"])
        self.assertEqual(out["hookSpecificOutput"]["additionalContext"], ds.PICK_REFUSED_AI)
        self.assertEqual(self.tool("PreToolUse", "ledger_agents_note", {})["hookSpecificOutput"]["permissionDecision"], "deny")

    # reviewer CRITICAL 1: tokens are never joined into a longer name


    # reviewer HIGH 1: "all" only as the single token

    # hyphenated pairs

    # names that contain spaces (1.0.11 final: an old-style name, never picked by name, quoted or not)


    # case differences

    # duplicate tokens
    # an empty input


    # any unknown token refuses the whole command

    # reviewer HIGH 2: public/private share the parser and never take "all"


KEPT, X, Y = (str(uuid.UUID(int=i)) for i in (0x81, 0x82, 0x83))
WORDS = ("all", "this", "and")
# spellings that read as a pick word: case, spaces, dashes, dots, look-alike digits, fullwidth and Cyrillic letters
WORD_SPELLINGS = ("all", "ALL", " All ", "a-ll", "A L L", "a.l.l", "a11", "ａｌｌ", "\u0430ll", "this", "THIS", "th1s",
                  "Th-is", "thi5", "and", "AND", "a n d", "\u0430nd")
NOT_WORDS = ("alley", "all-2", "all-agent", "this-app", "thistle", "android", "band", "andy", "ball", "web-app")


def with_kept(name, *others):
    """A list where one agent (KEPT) already has `name` (made before names were checked), beside web-app and others."""
    return plain(name, "web-app", *others, ids=[KEPT, OWN] + [X, Y][:len(others)])


class ReservedWords(Base):
    """1.0.11 review 2 HIGH: "all", "this" and "and" are words of the name commands, never agent names. Every naming path
    refuses them (or picks the next free name with the install suffix rule, -2), and an agent that already has such a name
    is never picked by name: the command is refused and says the agent must be renamed first."""
    def setUp(self):
        super().setUp()
        self.installed()

    def picks(self, args, lst):
        self.slash("/datastash:uninstall " + args)
        return self.tool("PostToolUse", "ledger_agents_list", {}, lst)

    def denied(self):
        return self.tool("PreToolUse", "ledger_agents_note", {})["hookSpecificOutput"]["permissionDecision"] == "deny"

    def kept_refusal(self, line, word, name):
        self.assertIn(f'"{word}" is a word this command keeps, never a name, and your agent "{name}" is named like it',
                      line)
        self.assertTrue(line.startswith(("Not done: ", '"')), line)
        self.assertIn("so that agent can't be picked by name", line)
        self.assertNotIn("agents page", line)  # stored-name HIGH: the agents page is gone (410)
        if line.startswith("Not done: "):
            self.assertTrue(line.endswith(ds._plain_typed(ds.OLD_STYLE_LINE)), line)

    def mkdir(self, name):
        d = os.path.join(os.path.dirname(self.folder), name)
        os.makedirs(d, exist_ok=True)
        return d

    # 1. the words and their spellings


    # 2. every naming path


    # 3. an agent that already has such a name


    # 4. the attacks of review 1 and review 2, again

    # 5. the three LOWs of review 2


LOOKALIKES = ("\u13aall", "\u1d00\u029f\u029f", "\uab7all", "\u1d1bhis", "\u1d1b\u029c\u026a\ua731", "\u13a2his",
              "\u0430ll", "\u0430nd", "th\u0456s", "\uff41\uff4c\uff4c", "\uff54\uff48\uff49\uff53", "a\u200bll",
              "al\u200dl", "\u2060this", "all\u3164", "a\u01c1", "all\u0301")  # Ꭺll ᴀʟʟ ꭺll ᴛhis ᴛʜɪꜱ Ꭲhis, Cyrillic, fullwidth, zero-width


class PlainNames(Base):
    """1.0.11 final (PM ruling after the redesign review HIGH): agent names are plain ASCII (a-z, 0-9, "-", "_", "."),
    everywhere. Every naming path makes a folder name plain; typed names are ASCII tokens only; an existing agent whose
    stored name is not plain ASCII is never picked by name, and while one that may read as "all", "this" or "and" is
    listed those words are refused too."""
    def setUp(self):
        super().setUp()
        self.installed()

    def mkdir(self, name):
        d = os.path.join(os.path.dirname(self.folder), name)
        os.makedirs(d, exist_ok=True)
        return d

    def picks(self, args, lst):
        self.slash("/datastash:uninstall " + args)
        return self.tool("PostToolUse", "ledger_agents_list", {}, lst)

    def denied(self):
        return self.tool("PreToolUse", "ledger_agents_note", {})["hookSpecificOutput"]["permissionDecision"] == "deny"

    # 1. the rule that makes a folder name plain


    # 2. names sent for a new agent


    # 3. typed names
    # 4. an agent whose stored name is not plain ASCII


# 1.0.11 final review CRITICAL: names prod allows today that hold a separator next to a pick word, and other old-style ones
OLD_WORDLIKE = ("all,", ",all", "all ,", "all and", "and all", "this,", "ALL,", '"all"')
OLD_PLAIN = ("a b", "x;y", "my agent", "web/app", "alpha!", "(beta)")


class OldStyleNames(Base):
    """1.0.11 final (PM ruling after the final review CRITICAL): a STORED agent name is picked by name only when the whole
    name matches ^[a-z0-9._-]+$ (ignoring case) and is not a pick word. Any other stored name ("all,", "all and", "this,",
    "a b", "x;y", a look-alike) is an old-style name, never picked by name: the command is refused with a plain line
    (it has an old-style name and can't be removed by name; "all" still removes it, unless it may read as a pick word).
    Typed tokens must match the same rule."""
    def setUp(self):
        super().setUp()
        self.installed()

    def picks(self, args, lst):
        self.slash("/datastash:uninstall " + args)
        return self.tool("PostToolUse", "ledger_agents_list", {}, lst)

    def denied(self):
        return self.tool("PreToolUse", "ledger_agents_note", {})["hookSpecificOutput"]["permissionDecision"] == "deny"

    def targets(self):
        return self.tool("PreToolUse", "ledger_agents_note", {})["hookSpecificOutput"]["updatedInput"]["targets"]


class AllConfirm(Base):
    """1.0.11 stored-name HIGH (PM ruling): "all" alone never blocks. It lists every agent by its shown name, old-style
    names too, and asks the person to type exactly "remove all N" (N = the count shown). Only that reply, typed by the
    person (the same typed proof as any pick), removes them; any other reply removes nothing and closes the step."""
    OLD_LIST = plain("web-app", "alex", "alex-2", "all,", "a b", "\u13aall", "all and", "x;y",
                     ids=[OWN, AX, AX2] + [str(uuid.UUID(int=0x500 + i)) for i in range(5)])

    def setUp(self):
        super().setUp()
        self.installed()

    def open_step(self, lst=LIST, slash=False):
        if slash:
            self.slash("/datastash:uninstall all")
            return self.tool("PostToolUse", "ledger_agents_list", {}, lst)["systemMessage"]
        self.prompt("/datastash:uninstall")
        self.tool("PostToolUse", "ledger_agents_list", {}, lst)
        v, _ = self.prompt("all")
        self.assertEqual(v["decision"], "block")  # the reply goes to the person only, never to the model
        return v["reason"]

    def note(self):
        return self.tool("PreToolUse", "ledger_agents_note", {})["hookSpecificOutput"]


class RealSlashShape(Base):
    """Review 1 HIGH 1: the real Claude Code 2.1.330 entry of a typed slash command passes; nothing else like it does."""

    def setUp(self):
        super().setUp()
        self.installed()

    def note_after(self, **change):
        self.slash("/datastash:uninstall alpha beta web-app", **change)
        self.tool("PostToolUse", "ledger_agents_list", {}, LIST)
        return self.tool("PreToolUse", "ledger_agents_note", {})


    def chains(self, chain, app="STAND_IN_APP_CHAIN"):
        """XLI-420: the hooks see this process chain (test/fixtures/desktop-process-chains.json) and desktop app part."""
        with open(os.path.join(FIXTURES, "desktop-process-chains.json")) as f:
            fx = json.load(f)
        saved = (ds.process_chain, ds.DESKTOP_APP_CHAIN)
        self.addCleanup(lambda: (setattr(ds, "process_chain", saved[0]), setattr(ds, "DESKTOP_APP_CHAIN", saved[1])))
        ds.process_chain = lambda: fx[chain] if isinstance(chain, str) else chain
        ds.DESKTOP_APP_CHAIN = tuple(tuple(x) for x in fx[app]) if app else ()

    def desktop_entry(self):
        with open(os.path.join(FIXTURES, "desktop-code-tab-2.1.332.jsonl")) as f:
            own = [json.loads(x) for x in f if x.strip()][0]
        self.assertEqual((own["origin"], own["entrypoint"], own["turnOrigin"], "promptSource" in own, own["isSidechain"]),
                         ({"kind": "human"}, "claude-desktop", "human", False, False))
        return {k: own[k] for k in ("entrypoint", "turnOrigin", "version", "userType")}


class NothingLeft(Base):
    """Review 1 MEDIUM and LOW: the uninstall turn's own hooks make no folder again; no login path; the rotated log and
    the workbook's status copy go."""

    def remove_all(self):
        self.installed()
        self.answers[ds.UNINSTALL_SELF_PATH] = (200, {"result": "removed", "run_id": RUN})
        self.slash("/datastash:uninstall")
        self.tool("PostToolUse", "ledger_agents_list", {}, dict(LIST, agents=LIST["agents"][:1]))
        self.prompt("this")
        got = self.tool("PreToolUse", "ledger_agents_note", {})["hookSpecificOutput"]["updatedInput"]
        out = self.tool("PostToolUse", "ledger_agents_note", got, {"run_id": RUN, "kind": "uninstall", "targets": 1,
                                                                    "removed": [], "this_agent_last": True})
        self.assertEqual(out["systemMessage"], "Done. Datastash is uninstalled from web-app. Your datastash connector in "
                         "Claude is unchanged.")
        self.assertFalse(os.path.exists(ds.CONF))


    def test_no_login_path_is_left(self):
        for text in (ds.LOGIN_STEP, ds.notice_text("waiting", agent={"name": "x"})):
            self.assertNotIn("datastash login", text)
            self.assertNotIn(ds.AGENTS_URL, text)
        self.assertFalse(hasattr(ds, "LOGIN_FIRST"))
        src = open(ds.__file__).read()
        keep = src[src.index("def cmd_keep("):src.index("def ", src.index("def cmd_keep(") + 10)]
        self.assertNotIn("cmd_login(", keep)


class Cleanup(Base):
    def walk(self, s):
        made = [ds._fill(t, s) for t in ds.AGENT_FILES]
        for p in made:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            if not os.path.exists(p):
                ds.write_private(p, "x\n")
        return made


class Removed410(Base):
    def listen(self, err):
        agent = dict(ds.read_json(ds.conf_path("web-app"), {}), slug="web-app")
        saved = {k: getattr(ds, k) for k in ("fetch_page", "start_beat", "start_hello", "start_status_refresher",
                                             "start_map_refresher", "_sleep")}
        self.addCleanup(lambda: [setattr(ds, k, v) for k, v in saved.items()])
        ds.fetch_page = lambda *a, **k: (_ for _ in ()).throw(err)
        ds.start_beat = ds.start_hello = ds.start_status_refresher = ds.start_map_refresher = lambda *a, **k: None
        ds._sleep = lambda *a: (_ for _ in ()).throw(KeyboardInterrupt)
        lines = []
        try:
            rc = ds._listen_loop(agent, "web-app", "s1", lines.append)
        except KeyboardInterrupt:
            rc = "kept polling"
        return rc, lines


# The owner's first real install (plugin 1.0.1, 11-23, a Mac, the home folder): the model's own note inputs, exactly.
REAL_NOTE_1 = {"kind": "install", "list_id": "7fe71587-7b74-4a3c-8c0a-750ee057dd41", "targets": [],
               "agent_id": "08514494-d4b4-4cc5-a84e-1433390bd078"}
REAL_NOTE_2 = {"kind": "install", "agent_id": "c02bb852-9f70-4d18-8149-ee8f167dff25"}


KEY_A, ANSWER_A = "ldgr_ag_" + "a" * 40, "a" * 43
KEY_B, ANSWER_B = "ldgr_ag_" + "b" * 40, "b" * 43


def two_agents_elsewhere(t):
    """alpha and beta set up on this computer, each in its own folder (key and answer key); the test's session folder
    has no agent."""
    root = os.path.dirname(t.folder)
    for name, aid, key, ans in (("alpha", ALPHA, KEY_A, ANSWER_A), ("beta", BETA, KEY_B, ANSWER_B)):
        os.makedirs(os.path.join(root, name))
        ds.save_agent(name, aid, key, WB, os.path.join(root, name))  # set up here, in its own folder
        c = ds.read_json(ds.conf_path(name), {})
        c["answer_store"] = ds.save_agent_answer(name, ans)
        ds.write_private(ds.conf_path(name), json.dumps(c))
    t.assertIsNone(ds._own({"cwd": t.folder, "session_id": "s1"}))  # this session: no agent key of its own


class UninstallNoKey(Base):
    """1.0.13 (found on the owner's computer): /datastash:uninstall typed in a session that is no agent of its own (the
    person's main or SPM session, a folder with no agent) was refused before anything was sent, with "Type
    /datastash:install again", which would make one more agent. Now the person's typed names are signed by one of their
    agents still set up on this computer (its own answer key; the proof bound to the named agent ids), and only when
    there is none is the fixed line said, which never sends the person to /datastash:install."""

    def setUp(self):
        super().setUp()
        two_agents_elsewhere(self)

    def note(self, text, source="typed"):
        self.prompt("/datastash:uninstall")
        self.tool("PostToolUse", "ledger_agents_list", {}, LIST)
        _, pid = self.prompt(text, source=source)
        return self.tool("PreToolUse", "ledger_agents_note", {"targets": [OWN], "typed_proof": {"v": 1}}), pid


class UninstallNoBox(Base):
    def test_a_computer_with_no_agent_at_all_says_what_to_do(self):
        v, _ = self.prompt("/datastash:uninstall")
        self.assertEqual(v["reason"], ds._plain_typed(ds.UNINSTALL_SIGN_IN_LINE))  # XLI-511 (1.0.82): not signed in
        self.assertNotIn("did not answer", v["reason"])


class HomeFolderInstall(Base):
    """XLI-390 install fix. 1.0.1 run in the home folder (the folder an agent can't be linked to) named the agent after
    the computer's user, could not find it again (so ledger_agents_note was denied with "datastash refused it" before
    anything was sent) and made a new "-2" agent on every retry. Now: a sensible name, the session's own agent found
    again (note sent with the plugin's own list id, targets and proof), one line with the reason on any refusal."""

    def setUp(self):
        super().setUp()
        self.home_saved = ds.HOME
        self.folder = os.path.join(os.path.dirname(self.folder), "home-user")  # the person's home folder (its name is the computer's user)
        os.makedirs(self.folder)
        ds.HOME = self.folder
        self.user = mock.patch("getpass.getuser", return_value="home-user")  # 1.0.16: the home agent is the user's name
        self.user.start()
        self.addCleanup(self.user.stop)

    def tearDown(self):
        ds.HOME = self.home_saved
        super().tearDown()

    def mint(self, name, agent_id=OWN, sid="s1"):
        self.tool("PostToolUse", "ledger_agent_register", {"name": name}, {"agent_id": agent_id, "notes_tabs": [{"workbook_id": WB}]}, sid=sid)
        self.tool("PreToolUse", "ledger_agent_key", {"name": name, "agent_id": agent_id, "only_if_no_key": True}, sid=sid)
        self.answers[ds.COLLECT_PATH] = (200, {"agent_id": agent_id, "name": name, "workbook_id": WB, "key": KEY,
                                               "answer_key": ANSWER})
        out = self.tool("PostToolUse", "ledger_agent_key", {"name": name}, {"collect": "ready", "mint_id": MINT, "name": name}, sid=sid)
        self.assertEqual(out["systemMessage"], ds.MINT_LINE.format(name=name))

    def list_and_note(self, real_input, pid, sid="s1", own=OWN):
        self.assertIsNone(self.tool("PostToolUse", "ledger_agents_list", {}, LIST, sid=sid))
        note = self.tool("PreToolUse", "ledger_agents_note", real_input, sid=sid)["hookSpecificOutput"]
        self.assertNotEqual(note.get("permissionDecision"), "deny", note)
        got = note["updatedInput"]
        others = sorted({OWN, ALPHA, BETA} - {own})
        self.assertEqual(sorted(got), ["kind", "list_id", "targets", "typed_proof"])  # the model's agent_id is gone
        self.assertEqual((got["kind"], got["list_id"], got["targets"]), ("install", LIST_ID, others))
        self.assertTrue(proof_ok(got["typed_proof"], "install", others, pid, "/datastash:install", own=own))
        return got

    def go(self, name):
        """The person's next session runs in this folder ("home" is the home folder)."""
        home = self.folder if os.path.realpath(self.folder) == os.path.realpath(ds.HOME) else ds.HOME
        self.folder = home if name == "home" else os.path.join(os.path.dirname(home), name)
        os.makedirs(self.folder, exist_ok=True)

    def install(self, sid, register=None, own=OWN, real=REAL_NOTE_1):
        """/datastash:install in this session: `register` is the new agent's name the plugin asks for (None: it reuses
        this session's agent and registers nothing); then the install note goes out signed by `own`."""
        v, pid = self.slash("/datastash:install", sid=sid)
        ai = v["hookSpecificOutput"]["additionalContext"]
        if register is None:
            self.assertNotIn("ledger_agent_register", ai)
        else:
            self.assertIn(f'ledger_agent_register with name "{register}"', ai)
            self.mint(register, agent_id=own, sid=sid)
        self.list_and_note(real, pid, sid=sid, own=own)

    def agents(self):
        return {a["name"]: [os.path.basename(p) for p in a.get("projects") or []] for a in ds.all_agents()}


    def cli(self, fn, args, stdin=None):
        """A datastash command run in self.folder (CLAUDE_PROJECT_DIR): (exit code, stdout)."""
        orig, env = sys.stdin, os.environ.get("CLAUDE_PROJECT_DIR")
        sys.stdin = io.StringIO(stdin or "")
        os.environ["CLAUDE_PROJECT_DIR"] = self.folder
        try:
            with redirect_stdout(io.StringIO()) as out:
                try:
                    rc = fn(args)
                except SystemExit as e:
                    rc = e.code
        finally:
            sys.stdin = orig
            if env is None:
                os.environ.pop("CLAUDE_PROJECT_DIR", None)
            else:
                os.environ["CLAUDE_PROJECT_DIR"] = env
        return rc, out.getvalue()


class FreshHome(Base):
    """Release 1.0.2 review HIGH: on a fresh macOS/Linux computer (empty HOME, no datastash login) the connector's
    helper sent "Bearer signed-out", which hid Claude Code's /mcp Authenticate, and no hook starts a sign-in, so a new
    person could never sign in. Now (XLI-390: identity rides on the connector's own OAuth sign-in) the helper sends no
    header there; an earlier 0.9.x datastash login still gets its token (and the placeholder only while it fails)."""

    def helper(self, home, entry="cli"):
        """`token --header` exactly as Claude Code runs the connector's headersHelper, in a clean environment."""
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home, "CLAUDE_CODE_ENTRYPOINT": entry,
               "CLAUDE_CODE_MCP_SERVER_URL": ds.CONNECTOR_URL, "CLAUDE_CONFIG_DIR": os.path.join(home, ".claude"),
               "DATASTASH_CONFIG_DIR": os.path.join(home, ".config", "datastash"),  # the default under HOME, named for the harness
               "DATASTASH_NO_NETWORK": "1"}
        r = subprocess.run([sys.executable, "-I", BIN, "token", "--header"], capture_output=True, text=True, env=env,
                           timeout=20, cwd=home)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return json.loads(r.stdout)

    def test_an_empty_home_sends_no_placeholder_so_mcp_authenticate_shows(self):
        home = harness.tmpdir(self, prefix="empty-home-", dir=harness.ROOT)
        self.assertEqual(os.listdir(home), [])
        self.assertEqual(self.helper(home), {})  # no Authorization: Claude Code offers its own OAuth sign-in
        self.assertEqual(self.helper(home), {})  # and on every later run (the device mode is recorded by then)
        with open(os.path.join(home, ".config", "datastash", "signin-mode.json")) as f:
            self.assertEqual(json.load(f)["mode"], ds.SIGNIN_DEVICE)


    def tool(self, event, name, tool_input=None, answer=None, sid="s1"):
        """The plugin's own connector (signed in by /mcp Authenticate), not a claude.ai one."""
        inp = {"session_id": sid, "hook_event_name": event, "tool_name": OWN_TOOL + name, "tool_input": tool_input or {},
               "cwd": self.folder}
        if answer is not None:
            inp["tool_response"] = [{"type": "text", "text": json.dumps(answer)}]
        return self.hook(ds.cmd_agent_tool, inp)


class FirstSessionInNewFolder(Base):
    """1.0.14 (real e2e, 11-25, bug A): in a folder Claude Code never ran in, the first session's
    ~/.claude/projects/<folder> does not exist yet when the prompt hooks run (Claude Code makes it with the transcript,
    after them), so /datastash:install and :uninstall got no note ("datastash did not answer"). That missing folder is
    accepted only when it is the one Claude Code names for the session's own cwd; every later read checks the real file
    again, so a typed check still needs the person's own typed entry in that file."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(ds.CLAUDE_DIR, "projects"), exist_ok=True)

    def new_folder_transcript(self, sid, cwd=None):
        name = re.sub(r"[^A-Za-z0-9]", "-", cwd or self.folder)
        d = os.path.join(ds.CLAUDE_DIR, "projects", name)
        self.assertFalse(os.path.lexists(d))
        return d, os.path.join(d, f"{sid}.jsonl")

    def hook_input(self, text, sid, tp, pid, cwd=None):
        return {"session_id": sid, "prompt": text, "hook_event_name": "UserPromptSubmit", "cwd": cwd or self.folder,
                "prompt_id": pid, "transcript_path": tp}


    def test_a_missing_folder_that_is_not_this_sessions_own_is_still_refused(self):
        sid = "s-new-3"
        other = os.path.join(os.path.dirname(self.folder), "elsewhere")
        _, tp = self.new_folder_transcript(sid, cwd=other)  # the folder name of another cwd
        self.assertIsNone(self.hook(ds.cmd_prompt, self.hook_input("/datastash:install", sid, tp, str(uuid.uuid4()))))
        self.assertIsNone(ds.hook_shape(self.hook_input("/datastash:install", sid, tp, str(uuid.uuid4()))))
        for bad in ("..", ".", "a/b"):  # never a path out of projects/, whatever cwd says
            self.assertIsNone(ds.hook_shape(self.hook_input("/datastash:install", sid, os.path.join(
                ds.CLAUDE_DIR, "projects", bad, f"{sid}.jsonl"), str(uuid.uuid4()))))
        no_cwd = self.hook_input("/datastash:install", sid, self.new_folder_transcript(sid)[1], str(uuid.uuid4()))
        no_cwd.pop("cwd")
        self.assertIsNone(ds.hook_shape(no_cwd))

    def test_a_new_claude_code_with_no_projects_folder_yet(self):
        root = os.path.join(ds.CLAUDE_DIR, "projects")
        aside = root + ".aside-" + uuid.uuid4().hex[:8]
        os.rename(root, aside)
        try:
            sid, pid = "s-new-6", str(uuid.uuid4())
            _, tp = self.new_folder_transcript(sid)
            self.assertIsNotNone(ds.hook_shape(self.hook_input("/datastash:install", sid, tp, pid)))
        finally:
            os.rename(aside, root)

    def test_a_link_in_place_of_the_folder_is_refused(self):
        sid = "s-new-4"
        d, tp = self.new_folder_transcript(sid)
        os.makedirs(os.path.join(os.path.dirname(self.folder), "target"))
        os.symlink(os.path.join(os.path.dirname(self.folder), "target"), d)
        self.assertIsNone(ds.hook_shape(self.hook_input("/datastash:install", sid, tp, str(uuid.uuid4()))))
        dangling = os.path.join(ds.CLAUDE_DIR, "projects", re.sub(r"[^A-Za-z0-9]", "-", self.folder) + "-x")
        os.symlink(os.path.join(os.path.dirname(self.folder), "nowhere"), dangling)  # a dangling link is no new folder
        self.assertFalse(ds._transcript_ok(os.path.join(dangling, f"{sid}.jsonl"), sid, must_exist=False,
                                           cwd=self.folder + "-x"))

    def test_the_checker_waits_for_the_folder_and_then_reads_the_real_file(self):
        sid, pid = "s-new-5", str(uuid.uuid4())
        d, tp = self.new_folder_transcript(sid)
        shape = ds.hook_shape(self.hook_input("keep this", sid, tp, pid))
        self.assertEqual(shape.cwd, self.folder)
        self.assertTrue(ds.start_check(shape, "keep", "keep this", {}))
        rec = ds.read_json(ds._pending_path(pid), {})
        self.assertEqual(rec["cwd"], self.folder)
        self.assertTrue(ds._transcript_ok(rec["tp"], sid, must_exist=False, cwd=rec["cwd"]))
        self.assertFalse(ds._transcript_ok(rec["tp"], sid))  # the real read needs the real file


class Commands(unittest.TestCase):
    def test_the_commands_are_the_persons_only_and_no_hook_starts_a_login(self):
        for n in ("install", "uninstall"):
            with open(os.path.join(HERE, "..", "plugins", "datastash", "commands", n + ".md")) as f:
                self.assertIn("\ndisable-model-invocation: true\n", f.read())
        self.assertFalse(ds.hooks_offer_sign_in())
        self.assertIsNone(ds.UNINSTALL_RE.fullmatch("please datastash uninstall"))
        self.assertEqual(ds.show_name("a\u202eb\x07c\n"), "abc")


class ReinstallKeepsTheName(Base):
    """1.0.16 (owner's Mac, 11-25): /datastash:install right after an uninstall in the same session brought back
    "agent", not the session's own agent's name. The uninstall leaves a non-secret record of the names it removed; the
    install reuses this session's (else this folder's) name, else the folder's or the computer's user name, else asks.
    Never "agent". The install's result is plain lines the model relays word for word."""

    def setUp(self):
        super().setUp()
        ds.save_agent("robin", OWN, KEY, WB, self.folder)
        c = ds.read_json(ds.conf_path("robin"), {})
        c["answer_store"] = ds.save_agent_answer("robin", ANSWER)
        ds.write_private(ds.conf_path("robin"), json.dumps(c))
        ds.bind_session_agent("s1", "robin", OWN)

    def uninstall(self):
        self.answers[ds.UNINSTALL_SELF_PATH] = (200, {"result": "removed", "run_id": RUN})
        lst = dict(LIST, agents=[{"agent_id": OWN, "name": "robin", "visibility": "public"}])
        self.prompt("/datastash:uninstall")
        self.tool("PostToolUse", "ledger_agents_list", {}, lst)
        self.prompt("robin")
        got = self.tool("PreToolUse", "ledger_agents_note", {})["hookSpecificOutput"]["updatedInput"]
        out = self.tool("PostToolUse", "ledger_agents_note", got, {"run_id": RUN, "kind": "uninstall", "targets": 1,
                                                                    "removed": [], "this_agent_last": True})
        self.assertTrue(out["systemMessage"].startswith("Done. Datastash is uninstalled from robin."))
        self.assertFalse(os.path.exists(ds.CONF))


# 1.0.23 (card 1): this file's tests run the connector's install on a computer whose connector is signed in (a computer
# with no sign-in gets the email sign-in line instead: test/test_email_signin.py). Files that import Base keep the real check.
for _c in [v for v in list(globals().values()) if isinstance(v, type) and issubclass(v, Base) and v is not Base and v.__module__ == __name__]:
    _c.CONNECTOR_SIGNED_IN = True


if __name__ == "__main__":
    unittest.main()
