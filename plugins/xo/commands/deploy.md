---
description: Deploy the current project to XO Launchpad as an app, creating the app if it is new
argument-hint: "[app-name] [--port PORT]"
---

Deploy this project to XO Launchpad with the `launchpad` skill, following its "Deploy a project folder" steps.

Arguments: `$ARGUMENTS`. The first word, if any, is the app name; otherwise use this folder's name, lowercased
with hyphens. A `--port` value is the port the server listens on; otherwise find it in the project.

Run the skill's setup check first. If you write a Dockerfile or `.dockerignore`, show it before building. When
it finishes, reply with the app URL, its status and the release number, or with the error and the fix.
