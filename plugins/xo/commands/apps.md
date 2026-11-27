---
description: List your XO Launchpad apps with their status and URLs
allowed-tools: Bash(xo-launchpad app list *), Bash(xo-launchpad app status *)
---

Run `xo-launchpad app list --json` and show one short table: name, status, URL, template. If an app's status is
not `running` or `stopped`, run `xo-launchpad app status APP --json` for it and add one line on why.
If the command fails because the user is not signed in, tell them to run `xo-launchpad auth login` in their
terminal. Use the `launchpad` skill for anything else.
