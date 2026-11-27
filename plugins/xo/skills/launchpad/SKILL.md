---
name: launchpad
description: Create, deploy and run apps on XO Launchpad, the app hosting behind app.xo.builders. Use when the user wants to deploy, host, ship, publish or run a project, Dockerfile or container on XO; create an app from an XO template (Agents Hub, GitHub repo, n8n and others); or check, start, stop, restart, roll back, configure (env vars, port, health check, disk, custom domains), read the logs of, or delete an XO app. Drives the xo-launchpad CLI and this skill's xo_app.py helper.
---

# XO Launchpad apps

A Launchpad app is one container that XO runs and serves at its own HTTPS URL. A **blank** app runs an image
the user builds and pushes to `registry.xo.builders`; a **template** app runs an image its template pins
(Agents Hub, n8n, ...) or builds from a GitHub repository. Each user has 5 apps by default.

Everything goes through the `xo-launchpad` CLI, whose default API is `https://launchpad-beta-api.xo.builders`
(`xo-launchpad config` shows the one in use), and this skill's helper for the multi-step parts:
`python3 ${CLAUDE_SKILL_DIR}/scripts/xo_app.py`. If `${CLAUDE_SKILL_DIR}` appears unfilled, the same file is at
`${CLAUDE_PLUGIN_ROOT}/skills/launchpad/scripts/xo_app.py`.

**Start here, every time:** run `python3 ${CLAUDE_SKILL_DIR}/scripts/xo_app.py doctor` before anything else in
the session, including when the user only asks whether they are set up. It checks the CLI, the sign-in and
Docker in one call and changes nothing. Do not probe the machine by hand (`which`, config folders, env vars).

## Ground rules

- **Secrets never pass through you.** Never ask for, print, or write into a command an XO API key, a registry
  password, or a secret template or env value. Sign-in belongs to the user: they run `xo-launchpad auth login`
  in their own terminal. The helper writes registry passwords straight into a private Docker config and never prints them.
- **Ask before anything that removes or revokes:** `app delete`, `app stop`, `app rollback`, `env replace`,
  `env unset`, `domains remove`, `credentials rotate`, and the helper's `--rotate`. Say what it does and wait
  for a clear yes. Deploying, restarting and reading are fine to do when asked.
- Keep the default API. Change `--url` or `XO_LAUNCHPAD_URL` only when the user asks.
- `APP` in any command is the app's name, slug or id. Add `--json` when you need to read a result.

## 1. Check the setup

`python3 ${CLAUDE_SKILL_DIR}/scripts/xo_app.py doctor` prints JSON with one entry per check and a `fix` for
each failure. Report each check in one line. For failures:

| Failed check | Fix |
| --- | --- |
| `xo-launchpad` | Offer to install it: `python3 -m pip install "xo-launchpad @ git+https://github.com/quirq-ai/launchpad.git"` (or `uv tool install ...` with the same spec). It needs Python 3.11+ and the `xo` CLI (`pip install "quirq-xo @ git+https://github.com/quirq-ai/xo"`). |
| `sign-in` | Tell the user to run `xo-launchpad auth login` in their terminal, then re-run doctor. |
| `docker`, `buildx` | Only needed to deploy a folder. Ask the user to start Docker Desktop. |

## 2. Deploy a project folder

1. **Find how the app serves HTTP**: the start command and port (package.json scripts, a `uvicorn`/`gunicorn`
   line, `EXPOSE`, `PORT` defaults). The server must listen on `0.0.0.0`, not `localhost`.
2. **Make sure there is a Dockerfile** at the project root. If there is none, write one from
   [references/dockerfiles.md](references/dockerfiles.md) and a `.dockerignore` that excludes `.git`, `.env*`,
   `node_modules` and build output, so no secrets go into the image. Show the user what you wrote.
3. **Pick the app name**: lowercase letters, digits and hyphens. Use the name the user gave, else the folder
   name. Check `xo-launchpad app list` first: reusing a name redeploys that app.
4. **Run the helper** from the project folder (it builds for linux/amd64 and can take several minutes, so give
   the Bash call a 10 minute timeout or run it in the background):

   ```sh
   python3 ${CLAUDE_SKILL_DIR}/scripts/xo_app.py up NAME --port PORT --context .
   ```

   Options: `--dockerfile PATH`, `--tag TAG`, and on create only `--health-path /healthz`,
   `--storage-path /data --storage-size GB` (a disk that survives restarts), `--size xo.small`.
   It creates the app if it is new, saves its push login for this machine under
   `~/.config/xo-plugin/docker/<app id>`, builds and pushes, then waits for the release the push started (or
   deploys explicitly) until the app is ready.

5. **Read the JSON** and report `url`, `status` and the release number. On failure it holds `error` and
   usually `hint`. Exit code 2 is a setup problem, 3 means this machine has no push login for an existing app:
   explain that `--rotate` issues new push credentials and revokes the old ones (other machines and CI pushing
   this app must log in again), and re-run with `--rotate` only after the user agrees.

Runtime settings for a deployed app:

```sh
xo-launchpad app env set APP LOG_LEVEL=info NODE_ENV=production   # plain values
xo-launchpad app env set APP --from-env API_KEY=API_KEY --sensitive API_KEY
xo-launchpad app port set APP 8080
xo-launchpad app health set APP --path /healthz
xo-launchpad app storage resize APP 5                               # grow only, GB
```

`--from-env` reads a variable already set in the environment that runs the command; when the user has not
set it there, give them the command to run in their own terminal instead of handling the value. Env, port and
health changes re-apply the app.

## 3. Create from a template

```sh
xo-launchpad templates            # catalog
xo-launchpad templates NAME       # parameters, which are secret, which are required
xo-launchpad app create NAME --template TEMPLATE --param key=value ...
```

Plain parameters go in `--param`. For a parameter of type `secret`, never take the value yourself: give the
user the full command with `--param-env PARAM=ENV_VAR` to run in their own terminal after setting the variable
(`read -s ENV_VAR && export ENV_VAR`), or point them to the Launchpad page on app.xo.builders. Template apps
take no pushed image; manage them with the commands in section 4.

A GitHub-backed app builds and deploys on every push to its branch:

```sh
xo-launchpad app create NAME --template github --port 3000 \
  --param repoUrl=https://github.com/OWNER/REPO --param branch=main --param-env githubToken=GITHUB_TOKEN
```

## 4. Run and manage

| Goal | Command |
| --- | --- |
| List apps with status and URL | `xo-launchpad app list` |
| Live state and current release | `xo-launchpad app status APP --json` |
| Logs (add `--previous` after a crash) | `xo-launchpad app logs APP --tail 200` |
| What happened (rollouts, restarts, pushes) | `xo-launchpad app events APP` |
| Start, stop, restart | `xo-launchpad app start\|stop\|restart APP` |
| Redeploy an image already pushed | `xo-launchpad app deploy APP --tag latest --wait` |
| Release history and rollback | `xo-launchpad app releases APP`, then `xo-launchpad app rollback APP RELEASE_ID --wait` |
| Custom domain | `xo-launchpad app domains add APP HOST --json` returns the DNS `records` the user must create; then `xo-launchpad app domains verify APP DOMAIN_ID` |
| Open in the browser | `xo-launchpad app open APP` |
| Delete the app and its data | Note its id (`app list`), run `xo-launchpad app delete APP --yes` (ask first), then `python3 ${CLAUDE_SKILL_DIR}/scripts/xo_app.py forget APP_ID` (the id: the name no longer resolves) |

A stopped app keeps its release: a push to it waits until an explicit deploy, and `start` runs the release from
before the stop.

## 5. When a release fails

Read `app logs APP --previous` and `app events APP`, then fix the cause and run `up` again.

- **Health check fails or the app never gets ready**: the server listens on `127.0.0.1` or another port. Bind
  `0.0.0.0` and match the app port (`xo-launchpad app port set APP PORT`, or `up --port PORT`).
- **`exec format error`**: the image was built for ARM. Deploy through the helper's `up`, which always builds
  `linux/amd64`.
- **Crash at start**: usually a missing env var; set it (section 2) and restart.
- **409 "another change to this app is in progress"**: wait a few seconds and retry.
- **Push refused (unauthorized)**: the push login expired (they last 90 days) or was rotated elsewhere; ask,
  then re-run with `--rotate`.
- **App limit reached**: reuse an existing app name, or ask the user which app to delete.
- **Build cannot pull a private base image**: the helper's Docker login only knows registry.xo.builders. Use a
  public base image, or have the user build and push with their own Docker login (`xo-launchpad app docker APP`
  prints the commands) and then run `xo-launchpad app deploy APP --tag latest --wait`.
