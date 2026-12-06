# datastash hooks for Cursor

A before-prompt hook for Cursor (editor and CLI). Before each prompt it hands Cursor's model the datastash check-in instruction, so you don't paste a User Rule.

## Install
- Needs: Cursor already connected to datastash, and Python 3.
- Install: from this repo's folder, run **`[ -e ~/.cursor/hooks.json ] && echo "Not installed: ~/.cursor/hooks.json already exists. Nothing was changed." || { mkdir -p ~/.cursor && cp cursor/datastash-hook cursor/hooks.json ~/.cursor/ && chmod 755 ~/.cursor/datastash-hook && echo "Installed. Restart Cursor."; }`**
- Already have hooks: the command refuses and changes nothing if ~/.cursor/hooks.json already exists.
- Remove: delete ~/.cursor/hooks.json and ~/.cursor/datastash-hook.

## What it does
- Each prompt: adds the datastash check-in instruction in front of your prompt, for the model only.
- The call: Cursor's model makes the one check-in call on Cursor's own datastash connection.
- Chat key: adds "Your chat key is ..." only when one is already stored in ~/.cursor/datastash-state/.

## What it does NOT do
- No network: the hook itself never calls datastash or anything else.
- No keys: it reads and stores no key or sign-in.
- No turn numbers: datastash counts turns, not the hook.
- Never blocks: on any error it adds nothing and your prompt goes on.
- Your chat stays out of it: it does not use or keep your prompt text or the model's replies.
