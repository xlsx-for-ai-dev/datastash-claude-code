---
description: Turn datastash on for all your agents (the plugin does every step and shows the list)
disable-model-invocation: true
argument-hint: "[email]"
---
Do only what this turn's datastash note (install and uninstall, or the email sign-in; the plugin's own steps) says, in order, and nothing else. Never call the datastash connector's authenticate or complete_authentication tool: that is Claude Code's browser sign-in, which datastash does not use. Say nothing about the steps while they run. When the plugin's note gives its result, your whole reply is that text, word for word: no step narration, no summary, nothing before or after it. When the note says the plugin has already shown its line, end your turn with no reply text at all. Only if this turn has no datastash note at all, say only: "datastash did not answer. Start a fresh session; datastash sets itself up there."
