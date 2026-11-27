# XO plugin for Claude Code

Create, deploy and run apps on [XO Launchpad](https://app.xo.builders) from Claude Code. Ask Claude to "deploy
this to XO" and it writes a Dockerfile if needed, creates the app, builds for `linux/amd64`, pushes to
`registry.xo.builders`, waits for the release and gives you the URL.

## Install

```sh
# in Claude Code
/plugin marketplace add quirq-ai/xo-claude-plugin     # or a local path: /plugin marketplace add ./xo-claude-plugin
/plugin install xo@xo-builders
```

Prerequisites on your machine:

1. The XO Launchpad CLI (Python 3.11+) and the `xo` CLI it signs in with:

   ```sh
   python3 -m pip install "quirq-xo @ git+https://github.com/quirq-ai/xo"
   python3 -m pip install "xo-launchpad @ git+https://github.com/quirq-ai/launchpad.git"
   ```

2. An XO account and its API key (`ak_...`; ask the XO team if you don't have one). Sign in once, in your
   own terminal: `xo-launchpad auth login` (it runs `xo login`, which asks for the key).
3. Docker Desktop (or Docker Engine with buildx), running, to deploy a local folder.

Check everything with `/xo:apps`, or ask Claude to "check my XO setup".

## Use

| Command | What it does |
| --- | --- |
| `/xo:deploy [name] [--port N]` | Deploy the current project as an app; creates it on first run, redeploys after |
| `/xo:apps` | Your apps with status and URL |
| `/xo:new [template] [name]` | Create an app from a template (Agents Hub, GitHub repo, n8n, ...) |
| `/xo:logs <app>` | Logs and events, with a diagnosis when a release fails |
| `/xo:app <action> <app>` | start, stop, restart, rollback, open, delete, status |

Plain requests work too ("set NODE_ENV=production on my-app", "add demo.example.com to my-app", "roll back
my-app"): the `launchpad` skill loads on its own.

## How it works

- Every call goes through `xo-launchpad`, whose default API is `https://launchpad-beta-api.xo.builders`. Point
  it elsewhere with `xo-launchpad --url URL auth login` or `XO_LAUNCHPAD_URL`.
- `skills/launchpad/scripts/xo_app.py up NAME` does the multi-step deploy. A new app's one-time registry
  password goes straight from `xo-launchpad`'s output into a private Docker config file; it is never printed,
  so it never enters the conversation. The login is kept per app in `~/.config/xo-plugin/docker/<app id>`
  (folder 0700, file 0600). `docker login` is deliberately not used: it would put the password in your
  system credential store (the macOS keychain) and change your own Docker logins.
- If the registry webhook starts a release for the pushed image, the helper waits for that release; otherwise it
  deploys the pushed digest explicitly. Either way it waits until the app is ready.
- On another machine, or after 90 days, an existing app needs a new push login. Claude asks before running
  `--rotate`, which revokes the app's previous push credentials.
- Claude is told never to handle your XO API key, registry passwords or secret values, and to ask before
  stop, rollback, delete, env replacement and credential rotation.

## Layout

```
.claude-plugin/marketplace.json          marketplace "xo-builders"
plugins/xo/.claude-plugin/plugin.json    plugin "xo"
plugins/xo/commands/                     /xo:deploy, /xo:apps, /xo:new, /xo:logs, /xo:app
plugins/xo/skills/launchpad/SKILL.md     how Claude drives Launchpad
plugins/xo/skills/launchpad/scripts/     xo_app.py (doctor, up, login, forget)
plugins/xo/skills/launchpad/references/  Dockerfile recipes
tests/                                   helper tests with fake xo-launchpad and docker
```

## Develop

```sh
python3 -m unittest discover -s tests -v       # no network, no Docker
claude plugin validate .                         # marketplace manifest
claude plugin validate plugins/xo                # plugin, skills and commands
claude --plugin-dir plugins/xo                   # try it without installing
```

## License

[MIT](LICENSE)
