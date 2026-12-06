# datastash add-on for Hermes (draft)

Draft wording: not for a listing until approved.

Install: ask Hermes "install the datastash add-on from https://github.com/xlsx-for-ai-dev/datastash-claude-code/tree/main/hermes".

Needs: Hermes connected to datastash as its MCP server named `datastash` (the add-on uses that connection; it has no key or sign-in of its own).

What it does:

- Start call: one datastash check-in at the start of each prompt you send, as the agent "Hermes".
- Previous turn: that call carries your last prompt and Hermes' reply, plus a short fixed note of tools used and hand-offs sent, so datastash saves the turn once (in your Chats while chat saving is on).
- Context line: Hermes sees how many messages and hand-offs wait for it and who sent them. Never the message text.
- Hand-offs: Hermes is told to say so in one line whenever it sends one.
- One chat: a Hermes session stays one chat in datastash.
- First prompt: if "Hermes" is new to your datastash account, the add-on sets it up once, after that reply, and saves that first turn with it.

What it does not do:

- No call between prompts: none on scheduled, background, helper, /loop or /goal turns.
- No files: it writes no file and changes no Hermes setting.
- No waiting: if datastash does not answer in 5 seconds, your prompt goes ahead without it.
- No memory across restarts: after Hermes restarts, the first check-in goes without the previous turn.
