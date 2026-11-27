---
description: Show an XO Launchpad app's logs and recent events, and explain any failure
argument-hint: "<app-name>"
allowed-tools: Bash(xo-launchpad app logs *), Bash(xo-launchpad app events *), Bash(xo-launchpad app status *), Bash(xo-launchpad app list *)
---

App: `$ARGUMENTS`. With no app given, run `xo-launchpad app list` and ask which one.

Run `xo-launchpad app status APP --json`, `xo-launchpad app logs APP --tail 200` and
`xo-launchpad app events APP`. If the current release failed or the app is restarting, also read
`xo-launchpad app logs APP --previous`. Summarize what is happening in a few lines, quote only the log lines
that matter, and propose a fix using the `launchpad` skill's "When a release fails" section.
