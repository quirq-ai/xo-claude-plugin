#!/usr/bin/env python3
"""The XO plugin's helper for Launchpad apps (served by xo-launchpad's API, launchpad-beta-api.xo.builders by default).

  doctor            check xo-launchpad, the XO sign-in and Docker
  up NAME           create the app if it is new, build this folder for linux/amd64, push, deploy and wait
  login NAME        save a Docker push login for an existing app (rotates its push credentials)
  forget NAME       delete the push login this machine saved for an app

Registry passwords go from xo-launchpad's output straight into a private Docker config file; this script never
prints them. Each app's push login lives in its own DOCKER_CONFIG (~/.config/xo-plugin/docker/<app id>, mode
0700, file 0600), so the system credential store (macOS keychain) is never read or changed, and a locked
keychain cannot stall a build. Every result is one JSON object on stdout; progress goes to stderr.
"""
import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

CLI = os.environ.get("XO_LAUNCHPAD_BIN", "xo-launchpad")
DOCKER = os.environ.get("XO_DOCKER_BIN", "docker")
SECRET_ENV = re.compile(r"(?:KEY|TOKEN|PASSWORD|SECRET)$", re.I)
APP_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,63}")
INSTALL = ('python3 -m pip install "xo-launchpad @ git+https://github.com/quirq-ai/launchpad.git" '
           '(or: uv tool install "xo-launchpad @ git+https://github.com/quirq-ai/launchpad.git")')
FAILED_ROLLOUT = ("failed", "timeout", "superseded", "stopped")


class Fail(Exception):
    def __init__(self, message, code=1, hint=None):
        super().__init__(message)
        self.code, self.hint = code, hint


def log(message):
    print(message, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- xo-launchpad

def lp(*args, timeout=180, secret=False):
    """Run `xo-launchpad ARGS --json` and return its JSON. With secret=True stdout holds a password: never echo it."""
    try:
        p = subprocess.run([CLI, *args, "--json"], capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise Fail("xo-launchpad is not installed", 2, hint=INSTALL) from None
    except subprocess.TimeoutExpired:
        raise Fail(f"xo-launchpad {' '.join(args[:2])} did not finish in {timeout}s; check `xo-launchpad app list`") from None
    if p.returncode != 0:
        message = (p.stderr or "").strip().removeprefix("Error: ") or f"xo-launchpad {' '.join(args[:2])} failed"
        hint = None
        if re.search(r"\b401\b|not signed in|sign in|log ?in|credential", message, re.I):
            hint = "The user signs in with `xo-launchpad auth login` in their own terminal (it opens XO sign-in)."
        raise Fail(message, 1, hint=hint)
    try:
        return json.loads(p.stdout) if p.stdout.strip() else {}
    except json.JSONDecodeError:
        raise Fail("xo-launchpad answered something that is not JSON" + ("" if secret else ": " + p.stdout[:300])) from None


def find_app(name):
    for app in lp("app", "list").get("apps", []):
        if name in (app.get("id"), app.get("name"), app.get("slug")):
            return app
    return None


def app_detail(app_id):
    data = lp("app", "get", app_id)
    return data.get("app", data)


# ---------------------------------------------------------------- Docker

def config_root():
    if os.environ.get("XO_PLUGIN_HOME"):
        return Path(os.environ["XO_PLUGIN_HOME"]).expanduser()
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "xo-plugin"


def docker_dir(app_id, create=True):
    """This app's private DOCKER_CONFIG: the user's Docker context and CLI plugins (buildx), never their credentials."""
    if not APP_ID.fullmatch(app_id or ""):
        raise Fail(f"unexpected app id {app_id!r}")
    d = config_root() / "docker" / app_id
    if not create:
        return d
    d.mkdir(parents=True, exist_ok=True)
    for p in (config_root(), config_root() / "docker", d):
        os.chmod(p, 0o700)
    user = Path(os.environ.get("DOCKER_CONFIG") or Path.home() / ".docker").expanduser()
    cfg = d / "config.json"
    data = read_json(cfg)
    current = read_json(user / "config.json").get("currentContext")
    if current:
        data["currentContext"] = current
    data.pop("credsStore", None)
    data.pop("credHelpers", None)
    write_private(cfg, data)
    for name in ("contexts", "cli-plugins"):
        src, dst = user / name, d / name
        if src.exists() and not dst.exists() and not dst.is_symlink():
            dst.symlink_to(src)
    return d


def read_json(path):
    try:
        with open(path) as f:
            value = json.load(f)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def write_private(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2)
    os.chmod(path, 0o600)


def has_login(d, server):
    return bool((read_json(d / "config.json").get("auths") or {}).get(server, {}).get("auth"))


def docker_env(d):
    env = {k: v for k, v in os.environ.items() if not SECRET_ENV.search(k)}
    env["DOCKER_CONFIG"] = str(d)
    return env


def save_login(d, registry, fallback_repository=None):
    """Write the push login into this app's private config.json, as `docker login` would without a credential store.

    `docker login` is not used on purpose: with a config that holds no logins yet, Docker falls back to the
    system credential store (the macOS keychain), saves the password there and leaves an empty entry in the
    file, so the build then pushes with no credentials. Writing the entry keeps the login in this file only.
    """
    password = registry.get("password")
    repository = registry.get("repository") or fallback_repository or ""
    server = registry.get("server") or repository.split("/", 1)[0]
    if not (password and registry.get("username") and server):
        raise Fail("Launchpad did not return push credentials for this app")
    token = base64.b64encode(f"{registry['username']}:{password}".encode()).decode()
    cfg = d / "config.json"
    data = read_json(cfg)
    data.setdefault("auths", {})[server] = {"auth": token}
    write_private(cfg, data)
    return server


def check_docker():
    try:
        p = subprocess.run([DOCKER, "version", "--format", "{{.Server.Version}}"], capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        raise Fail("Docker is not installed", 2, hint="Install Docker Desktop (or Docker Engine) and start it.") from None
    except subprocess.TimeoutExpired:
        raise Fail("Docker did not answer in 30s", 2, hint="Start Docker Desktop and wait until it says it is running.") from None
    if p.returncode != 0 or not p.stdout.strip():
        raise Fail("The Docker engine is not running", 2, hint="Start Docker Desktop (or the docker service) and retry.")
    return p.stdout.strip()


def build_and_push(d, context, dockerfile, ref, timeout):
    """docker buildx build --push for linux/amd64. Returns the pushed digest when buildx reports it."""
    meta = d / "last-build.json"
    build_log = d / "last-build.log"
    meta.unlink(missing_ok=True)
    cmd = [DOCKER, "buildx", "build", "--platform", "linux/amd64", "--provenance=false", "--push",
           "-t", ref, "--metadata-file", str(meta), "-f", str(dockerfile), str(context)]
    log(f"Building {context} for linux/amd64 and pushing {ref} (log: {build_log}) ...")
    with open(build_log, "w") as out:
        try:
            p = subprocess.run(cmd, stdout=out, stderr=subprocess.STDOUT, env=docker_env(d), timeout=timeout)
        except subprocess.TimeoutExpired:
            raise Fail(f"docker build did not finish in {timeout}s; nothing was deployed", hint=f"See {build_log}.") from None
    if p.returncode != 0:
        tail = build_log.read_text(errors="replace").splitlines()[-40:]
        log("\n".join(tail))
        refused = any(re.search(r"unauthorized|authentication required|denied", line, re.I) for line in tail)
        raise Fail("docker build or push failed; nothing was deployed", 1,
                   hint=("The registry refused the push login: it expired or was rotated elsewhere. "
                         "Ask the user, then re-run with --rotate." if refused else f"Full log: {build_log}"))
    digest = read_json(meta).get("containerimage.digest")
    return digest if isinstance(digest, str) and digest.startswith("sha256:") else None


# ---------------------------------------------------------------- releases

def wait_for(app_id, release_id, timeout, interval=3):
    deadline = time.monotonic() + timeout
    while True:
        status = lp("app", "status", app_id)
        release = status.get("release") or {}
        if release.get("id") != release_id:
            raise Fail("Another deploy replaced this release while waiting", hint="Run `xo-launchpad app status APP`.")
        if (status.get("app") or {}).get("status") == "running" and release.get("rollout_status") == "ready":
            return status
        if release.get("rollout_status") in FAILED_ROLLOUT:
            raise Fail("The release did not become ready: " + str(release.get("failure") or release.get("rollout_reason")
                                                               or release.get("rollout_status")),
                       hint="Read `xo-launchpad app logs APP --previous` and `xo-launchpad app events APP`.")
        if time.monotonic() >= deadline:
            raise Fail(f"Still rolling out after {timeout}s; the deploy continues on the server",
                       hint="Check `xo-launchpad app status APP` in a minute.")
        time.sleep(interval)


def webhook_release(app_id, digest, seconds):
    """The release the registry webhook started for this digest, if one shows up within `seconds`."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        for release in lp("app", "releases", app_id).get("releases", []):
            if release.get("digest") == digest:
                return release
        time.sleep(3)
    return None


def summary(status, created, ref, digest, how):
    app = status.get("app") or {}
    release = status.get("release") or {}
    return {"ok": True, "created": created, "app": app.get("name"), "id": app.get("id"),
            "url": app.get("public_url") or app.get("url"), "status": app.get("status"), "image": ref, "digest": digest,
            "deployed_by": how, "release": {k: release.get(k) for k in ("number", "rollout_status", "source")}}


# ---------------------------------------------------------------- commands

def cmd_doctor(_args):
    checks = []

    def check(name, fn, fix):
        try:
            checks.append({"check": name, "ok": True, "detail": fn()})
        except Fail as e:
            checks.append({"check": name, "ok": False, "detail": str(e), "fix": e.hint or fix})

    def cli():
        if not shutil.which(CLI):
            raise Fail("xo-launchpad is not on PATH")
        p = subprocess.run([CLI, "--version"], capture_output=True, text=True, timeout=30)
        return (p.stdout or p.stderr).strip()

    def signed_in():
        data = lp("auth", "status", timeout=60)
        if not data.get("authenticated"):
            raise Fail("not signed in")
        return f"signed in to {data.get('url')} ({data.get('credential_source')})"

    def buildx():
        p = subprocess.run([DOCKER, "buildx", "version"], capture_output=True, text=True, timeout=30)
        if p.returncode:
            raise Fail("docker buildx is missing")
        return p.stdout.strip()

    check("xo-launchpad", cli, INSTALL)
    if checks[-1]["ok"]:
        check("sign-in", signed_in, "The user runs `xo-launchpad auth login` in their own terminal.")
    check("docker", lambda: "engine " + check_docker(), "Start Docker Desktop.")
    if checks[-1]["ok"]:
        check("buildx", buildx, "Update Docker Desktop, or install the buildx plugin.")
    return {"ok": all(c["ok"] for c in checks), "checks": checks}


def cmd_up(a):
    context = Path(a.context).expanduser().resolve()
    dockerfile = Path(a.dockerfile).expanduser().resolve() if a.dockerfile else context / "Dockerfile"
    if not context.is_dir():
        raise Fail(f"{context} is not a folder", 2)
    if not dockerfile.is_file():
        raise Fail(f"No Dockerfile at {dockerfile}", 2,
                   hint="Write one first (the launchpad skill's references/dockerfiles.md has recipes). "
                        "The server must listen on 0.0.0.0 and the app's port.")
    check_docker()

    app = find_app(a.name)
    created = False
    if app is None:
        if a.port is None:
            raise Fail("--port is required to create an app: the port the server listens on inside the container", 2)
        args = ["app", "create", a.name, "--template", "blank", "--port", str(a.port)]
        for flag, value in (("--size", a.size), ("--health-path", a.health_path),
                            ("--storage-path", a.storage_path), ("--storage-size", a.storage_size)):
            if value is not None:
                args += [flag, str(value)]
        log(f"Creating Launchpad app {a.name} ...")
        result = lp(*args, timeout=300, secret=True)
        app = result.get("app") or {}
        try:
            save_login(docker_dir(app.get("id")), result.get("registry") or {}, app.get("image"))
        except Fail as e:
            raise Fail(f"Created {a.name}, but saving its push login failed: {e}", 1,
                       hint="Fix Docker, then ask the user and re-run with --rotate (the first password is gone).") from None
        finally:
            result = None                               # drop the only reference to the one-time password
        d = docker_dir(app["id"])
        created = True
        log(f"Created {app.get('name')} ({app.get('id')}); push login saved for this machine.")
        app = app_detail(app["id"])
    else:
        app = app_detail(app["id"])
        if app.get("source") != "user-image":
            raise Fail(f"{a.name} runs the {app.get('template')} template's own image; only blank apps take a pushed image", 2,
                       hint="Use `xo-launchpad app restart|env|logs` for template apps, or pick a new name.")
        d = docker_dir(app["id"])
        server = (app.get("image") or "").split("/", 1)[0]
        if not has_login(d, server):
            if not a.rotate:
                raise Fail(f"This machine has no saved push login for {a.name}", 3,
                           hint="Ask the user, then re-run with --rotate: it issues new push credentials and revokes "
                                "the old ones, so other machines or CI pushing this app must log in again.")
            rotate(app, d)
        if a.port is not None and a.port != app.get("port"):
            log(f"Changing the app port from {app.get('port')} to {a.port} ...")
            lp("app", "port", "set", app["id"], str(a.port), "--yes")
            app = app_detail(app["id"])

    if not app.get("image"):
        raise Fail("Launchpad did not return an image repository for this app")
    ref = f"{app['image']}:{a.tag}"
    digest = build_and_push(d, context, dockerfile, ref, a.build_timeout)
    log(f"Pushed {ref}" + (f" ({digest})" if digest else ""))

    app = app_detail(app["id"])
    stopped = app.get("replicas") == 0 or app.get("status") == "stopped"
    release = None
    if digest and app.get("auto_deploy") and not stopped and a.webhook_wait > 0:
        log("Waiting for the registry webhook to start the release ...")
        release = webhook_release(app["id"], digest, a.webhook_wait)
    if release:
        how = "webhook"
        log(f"Release {release.get('number')} started by the push; waiting for it to be ready ...")
        status = wait_for(app["id"], release["id"], a.timeout)
    else:
        how = "deploy"
        log("Deploying ...")
        image = ["--digest", digest] if digest else ["--tag", a.tag]
        try:
            lp("app", "deploy", app["id"], *image, "--wait", "--wait-timeout", str(a.timeout), timeout=a.timeout + 120)
        except Fail as e:
            e.hint = e.hint or f"Read `xo-launchpad app logs {a.name} --previous` and `xo-launchpad app events {a.name}`."
            raise
        status = lp("app", "status", app["id"])
    return summary(status, created, ref, digest, how)


def rotate(app, d):
    log(f"Rotating push credentials for {app.get('name')} ...")
    result = lp("app", "credentials", "rotate", app["id"], "--yes", secret=True)
    save_login(d, result.get("registry") or {}, app.get("image"))
    log("New push login saved for this machine; the previous credentials are revoked.")


def cmd_login(a):
    app = find_app(a.name)
    if app is None:
        raise Fail(f"No app named {a.name}", 2, hint="List apps with `xo-launchpad app list`.")
    app = app_detail(app["id"])
    if app.get("source") != "user-image":
        raise Fail(f"{a.name} does not take pushed images", 2)
    if not a.rotate:
        raise Fail("login needs --rotate: Launchpad shows a push password only once, so a new one must be issued", 2,
                   hint="Ask the user first: rotation revokes the app's current push credentials.")
    rotate(app, docker_dir(app["id"]))
    return {"ok": True, "app": app.get("name"), "id": app.get("id"), "login_saved": True}


def cmd_forget(a):
    app = find_app(a.name)
    ids = [app["id"]] if app else ([a.name] if APP_ID.fullmatch(a.name) else [])
    removed = []
    for app_id in ids:
        d = docker_dir(app_id, create=False)
        if d.is_dir():
            shutil.rmtree(d)
            removed.append(str(d))
    return {"ok": True, "removed": removed}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xo_app.py", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="Check xo-launchpad, the XO sign-in and Docker")

    up = sub.add_parser("up", help="Create (if new), build, push, deploy and wait")
    up.add_argument("name", help="App name (created if you have no app with this name, id or slug)")
    up.add_argument("--port", type=int, help="Port the server listens on; required to create")
    up.add_argument("--context", default=".", help="Build context folder (default: .)")
    up.add_argument("--dockerfile", help="Dockerfile path (default: CONTEXT/Dockerfile)")
    up.add_argument("--tag", default="latest")
    up.add_argument("--size", choices=["xo.mini", "xo.small", "xo.medium", "xo.large"], help="On create only")
    up.add_argument("--health-path", help="On create only; HTTP path that answers 200 when healthy")
    up.add_argument("--storage-path", help="On create only; persistent disk mount path such as /data")
    up.add_argument("--storage-size", type=int, metavar="GB", help="On create only; 1 to 20")
    up.add_argument("--rotate", action="store_true", help="Issue new push credentials if this machine has none")
    up.add_argument("--timeout", type=int, default=600, help="Seconds to wait for the rollout")
    up.add_argument("--build-timeout", type=int, default=1800)
    up.add_argument("--webhook-wait", type=int, default=30, help="Seconds to wait for a push-started release")

    login = sub.add_parser("login", help="Save a push login for an existing app (rotates credentials)")
    login.add_argument("name")
    login.add_argument("--rotate", action="store_true")

    forget = sub.add_parser("forget", help="Delete this machine's saved push login for an app")
    forget.add_argument("name")

    args = parser.parse_args(argv)
    try:
        result = {"doctor": cmd_doctor, "up": cmd_up, "login": cmd_login, "forget": cmd_forget}[args.command](args)
        print(json.dumps(result, indent=2))
        return 0 if result.get("ok") else 1
    except Fail as e:
        out = {"ok": False, "error": str(e)}
        if e.hint:
            out["hint"] = e.hint
        print(json.dumps(out, indent=2))
        return e.code
    except KeyboardInterrupt:
        print(json.dumps({"ok": False, "error": "cancelled; check `xo-launchpad app list` before retrying"}))
        return 130


if __name__ == "__main__":
    sys.exit(main())
