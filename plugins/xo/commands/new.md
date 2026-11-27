---
description: Create an XO Launchpad app from a template (Agents Hub, GitHub repo, n8n, ...)
argument-hint: "[template] [app-name]"
allowed-tools: Bash(xo-launchpad templates *), Bash(xo-launchpad templates), Bash(xo-launchpad app list *)
---

Create a Launchpad app from a template with the `launchpad` skill, following its "Create from a template"
section. Arguments: `$ARGUMENTS` (template, then app name).

With no template given, run `xo-launchpad templates` and ask which one. Read the template's parameters with
`xo-launchpad templates TEMPLATE`, ask for the plain ones you cannot infer, and never take secret values
yourself: hand the user the exact command to run for those. For a blank app built from this folder, use
`/xo:deploy` instead.
