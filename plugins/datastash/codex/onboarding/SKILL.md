---
name: datastash-setup
description: The datastash setup steps for Codex, shown once after the plugin is installed.
---

# Set up datastash in Codex (draft: the wording is the owner's)

Tell the person these steps in plain words, one line each, and stop:

1. Sign datastash in for Codex if Codex has not asked yet: `codex mcp login datastash`.
2. Turn on the datastash check-in. At the next start Codex shows this screen:

       Hooks need review
       1 hook is new or changed.
       Hooks can run outside the sandbox after you trust them.


     › 1. Review hooks
       2. Trust all and continue
       3. Continue without trusting (hooks won't run)

       enter confirm · esc skip

   Pick "2. Trust all and continue" (Down, then Enter). Codex asks again after each datastash update; pick Trust all and continue again.
   "Trust all" also trusts any other plugin's hooks that are waiting for review, not only datastash's.
3. Start a new Codex session in the folder you work in, and type **dds sync** there.

Each folder's Codex sessions are one datastash agent, named "codex-" plus the folder's name. Never sign in, trust hooks or change a Codex setting for the person.
