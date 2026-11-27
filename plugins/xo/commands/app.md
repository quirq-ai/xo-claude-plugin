---
description: Start, stop, restart, roll back, open or delete an XO Launchpad app
argument-hint: "<start|stop|restart|rollback|open|delete|status> <app-name>"
allowed-tools: Bash(xo-launchpad app status *), Bash(xo-launchpad app releases *), Bash(xo-launchpad app list *)
---

Request: `$ARGUMENTS` (an action, then the app). Use the `launchpad` skill's "Run and manage" table.

- `status`, `start`, `restart`, `open`: run it, then show `xo-launchpad app status APP --json` in two lines.
- `stop`, `rollback`, `delete`: say what it does (stop takes the app offline; rollback runs an older release;
  delete removes the app, its data and its registry images and cannot be undone) and wait for a clear yes
  before running it. For rollback, list `xo-launchpad app releases APP` and ask which release. Before a delete,
  note the app's id; after it, run the skill's `xo_app.py forget APP_ID` with that id.
