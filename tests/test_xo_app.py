"""Tests for xo_app.py against fake xo-launchpad and docker executables. Nothing here reaches XO or Docker."""
import base64
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "plugins/xo/skills/launchpad/scripts/xo_app.py"
CREATE_PASSWORD = "CREATE-PASS-0123456789"
ROTATED_PASSWORD = "ROTATED-PASS-9876543210"
DIGEST = "sha256:" + "a" * 64

FAKE_CLI = textwrap.dedent(f"""\
    #!{sys.executable}
    import json, os, sys
    state_path = os.environ["FAKE_STATE"]
    state = json.load(open(state_path))
    args = [a for a in sys.argv[1:] if a not in ("--json", "--yes")]
    state.setdefault("calls", []).append(args)
    def save():
        json.dump(state, open(state_path, "w"))
    def out(value):
        save(); print(json.dumps(value)); sys.exit(0)
    def fail(message):
        save(); print("Error: " + message, file=sys.stderr); sys.exit(1)
    def find(key):
        for a in state["apps"]:
            if key in (a["id"], a["name"], a["slug"]):
                return a
        fail("App not found")
    if args == ["--version"]:
        print("xo-launchpad 0.2.0"); sys.exit(0)
    if args[:2] == ["auth", "status"]:
        if not state.get("signed_in", True):
            fail("Not signed in. Run xo-launchpad auth login")
        out({{"authenticated": True, "url": "https://launchpad.test", "credential_source": "xo login"}})
    group, action = args[0], args[1]
    if action == "list":
        out({{"apps": state["apps"]}})
    if action == "create":
        name = args[2]
        app = {{"id": "11111111-2222-3333-4444-555555555555", "name": name, "slug": name + "-xo-abc",
               "template": "blank", "source": "user-image", "image": "registry.test/" + name + "-xo-abc/app",
               "port": int(args[args.index("--port") + 1]), "status": "pending", "auto_deploy": True,
               "replicas": 1, "public_url": "https://" + name + ".apps.test"}}
        state["apps"].append(app)
        out({{"app": app, "registry": {{"server": "registry.test", "username": "robot+push",
              "password": "{CREATE_PASSWORD}", "repository": app["image"]}}}})
    app = find(args[3] if action in ("credentials", "port") else args[2])
    if action == "get":
        out({{"app": app}})
    if action == "releases":
        out({{"releases": [r for r in state["releases"] if r["app"] == app["id"]]}})
    if action == "status":
        rel = next((r for r in state["releases"] if r["id"] == app.get("current_release_id")), None)
        out({{"app": app, "status": {{}}, "release": rel}})
    if action == "deploy":
        if state.get("rollout_fails"):
            fail("Release did not become ready: health check failed")
        digest = args[args.index("--digest") + 1] if "--digest" in args else None
        rel = {{"id": "rel-%d" % (len(state["releases"]) + 1), "number": len(state["releases"]) + 1, "app": app["id"],
               "digest": digest, "source": "manual", "rollout_status": "ready"}}
        state["releases"].append(rel)
        app.update(status="running", current_release_id=rel["id"])
        out({{"release": rel}})
    if action == "credentials":
        out({{"registry": {{"server": "registry.test", "username": "robot+push2",
              "password": "{ROTATED_PASSWORD}", "repository": app["image"]}}}})
    if action == "port":
        app["port"] = int(args[4])
        out({{"app": app}})
    fail("unexpected call " + " ".join(args))
    """)

FAKE_DOCKER = textwrap.dedent(f"""\
    #!{sys.executable}
    import base64, json, os, sys
    state_path = os.environ["FAKE_STATE"]
    state = json.load(open(state_path))
    args = sys.argv[1:]
    def save():
        json.dump(state, open(state_path, "w"))
    if args[:1] == ["version"]:
        if state.get("docker_down"):
            print("Cannot connect to the Docker daemon", file=sys.stderr); sys.exit(1)
        print("28.0.1"); sys.exit(0)
    if args[:2] == ["buildx", "version"]:
        print("github.com/docker/buildx v0.22.0"); sys.exit(0)
    cfg_dir = os.environ.get("DOCKER_CONFIG", "")
    cfg_path = os.path.join(cfg_dir, "config.json")
    if args[:1] == ["login"]:
        state["docker_login_called"] = True
        save(); print("docker login must not be used", file=sys.stderr); sys.exit(1)
    if args[:2] == ["buildx", "build"]:
        ref = args[args.index("-t") + 1]
        state.setdefault("builds", []).append({{"args": args, "env_keys": sorted(os.environ),
                                                 "docker_config": cfg_dir}})
        entry = json.load(open(cfg_path)).get("auths", {{}}).get(ref.split("/", 1)[0], {{}})
        state["builds"][-1]["auth"] = base64.b64decode(entry["auth"]).decode() if entry.get("auth") else None
        if not entry.get("auth") or state.get("push_unauthorized"):
            save(); print("ERROR: unauthorized: authentication required"); sys.exit(1)
        meta = args[args.index("--metadata-file") + 1]
        json.dump({{"containerimage.digest": "{DIGEST}"}}, open(meta, "w"))
        if state.get("webhook"):
            app = next(a for a in state["apps"] if ref.startswith(a["image"]))
            rel = {{"id": "rel-hook", "number": 1, "app": app["id"], "digest": "{DIGEST}", "source": "webhook",
                   "rollout_status": "ready"}}
            state["releases"].append(rel)
            app.update(status="running", current_release_id=rel["id"])
        save(); sys.exit(0)
    print("unexpected docker " + " ".join(args), file=sys.stderr); sys.exit(1)
    """)


class HelperTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        for name, body in (("xo-launchpad", FAKE_CLI), ("docker", FAKE_DOCKER)):
            path = bin_dir / name
            path.write_text(body)
            path.chmod(0o755)
        self.project = self.tmp / "project"
        self.project.mkdir()
        (self.project / "Dockerfile").write_text("FROM scratch\n")
        user_docker = self.tmp / "user-docker"
        (user_docker / "cli-plugins").mkdir(parents=True)
        (user_docker / "config.json").write_text(json.dumps({"credsStore": "desktop", "currentContext": "desktop-linux"}))
        self.state_path = self.tmp / "state.json"
        self.write_state({"apps": [], "releases": []})
        self.env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                    "FAKE_STATE": str(self.state_path), "XO_PLUGIN_HOME": str(self.tmp / "plugin-home"),
                    "DOCKER_CONFIG": str(user_docker), "XO_API_KEY": "ak_should_not_reach_docker"}

    def write_state(self, state):
        self.state_path.write_text(json.dumps(state))

    def state(self):
        return json.loads(self.state_path.read_text())

    def saved_auth(self, app_id="11111111-2222-3333-4444-555555555555"):
        cfg = json.loads((self.tmp / "plugin-home/docker" / app_id / "config.json").read_text())
        return base64.b64decode(cfg["auths"]["registry.test"]["auth"]).decode()

    def run_helper(self, *args):
        p = subprocess.run([sys.executable, str(HELPER), *args, "--webhook-wait", "1"] if args[0] == "up"
                           else [sys.executable, str(HELPER), *args],
                           capture_output=True, text=True, env=self.env, cwd=self.project, timeout=60)
        for secret in (CREATE_PASSWORD, ROTATED_PASSWORD):
            self.assertNotIn(secret, p.stdout + p.stderr, "a registry password was printed")
        return p.returncode, json.loads(p.stdout)

    def test_up_creates_logs_in_and_deploys(self):
        code, out = self.run_helper("up", "demo", "--port", "3000")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["created"])
        self.assertEqual(out["url"], "https://demo.apps.test")
        self.assertEqual(out["deployed_by"], "deploy")
        self.assertEqual(out["digest"], DIGEST)
        state = self.state()
        self.assertNotIn("docker_login_called", state, "docker login falls back to the keychain")
        self.assertEqual(self.saved_auth(), "robot+push:" + CREATE_PASSWORD)
        private = self.tmp / "plugin-home/docker/11111111-2222-3333-4444-555555555555"
        self.assertEqual(state["builds"][0]["docker_config"], str(private))
        self.assertEqual(state["builds"][0]["auth"], "robot+push:" + CREATE_PASSWORD)
        self.assertEqual(oct(private.stat().st_mode & 0o777), "0o700")
        self.assertEqual(oct((private / "config.json").stat().st_mode & 0o777), "0o600")
        cfg = json.loads((private / "config.json").read_text())
        self.assertNotIn("credsStore", cfg)
        self.assertEqual(cfg["currentContext"], "desktop-linux")
        self.assertTrue((private / "cli-plugins").is_symlink())
        build = state["builds"][0]
        self.assertIn("--platform", build["args"])
        self.assertEqual(build["args"][build["args"].index("--platform") + 1], "linux/amd64")
        self.assertNotIn("XO_API_KEY", build["env_keys"])
        deploy = [c for c in state["calls"] if c[1] == "deploy"][0]
        self.assertEqual(deploy[deploy.index("--digest") + 1], DIGEST)

    def test_webhook_release_is_used_instead_of_a_second_deploy(self):
        self.write_state({"apps": [], "releases": [], "webhook": True})
        code, out = self.run_helper("up", "demo", "--port", "3000")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["deployed_by"], "webhook")
        self.assertFalse([c for c in self.state()["calls"] if c[1] == "deploy"])

    def test_existing_app_reuses_saved_login(self):
        self.assertEqual(self.run_helper("up", "demo", "--port", "3000")[0], 0)
        code, out = self.run_helper("up", "demo")
        self.assertEqual(code, 0, out)
        self.assertFalse(out["created"])
        state = self.state()
        self.assertEqual(len(state["builds"]), 2)
        self.assertFalse([c for c in state["calls"] if c[1] in ("create", "credentials")][1:])

    def test_existing_app_without_login_needs_rotate(self):
        self.assertEqual(self.run_helper("up", "demo", "--port", "3000")[0], 0)
        self.assertEqual(self.run_helper("forget", "demo")[0], 0)
        code, out = self.run_helper("up", "demo")
        self.assertEqual(code, 3)
        self.assertIn("--rotate", out["hint"])
        self.assertFalse([c for c in self.state()["calls"] if c[1] == "credentials"])
        code, out = self.run_helper("up", "demo", "--rotate")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.saved_auth(), "robot+push2:" + ROTATED_PASSWORD)

    def test_port_change_on_existing_app(self):
        self.run_helper("up", "demo", "--port", "3000")
        code, out = self.run_helper("up", "demo", "--port", "8080")
        self.assertEqual(code, 0, out)
        self.assertIn(["app", "port", "set", "11111111-2222-3333-4444-555555555555", "8080"], self.state()["calls"])

    def test_create_needs_port_and_dockerfile(self):
        code, out = self.run_helper("up", "demo")
        self.assertEqual(code, 2)
        self.assertIn("--port", out["error"])
        self.assertFalse([c for c in self.state()["calls"] if c[1] == "create"])
        self.write_state({"apps": [], "releases": []})
        (self.project / "Dockerfile").unlink()
        code, out = self.run_helper("up", "demo", "--port", "3000")
        self.assertEqual(code, 2)
        self.assertIn("No Dockerfile", out["error"])
        self.assertFalse(self.state().get("calls"))

    def test_refused_push_suggests_rotate(self):
        self.run_helper("up", "demo", "--port", "3000")
        state = self.state()
        state["push_unauthorized"] = True
        self.write_state(state)
        code, out = self.run_helper("up", "demo")
        self.assertEqual(code, 1)
        self.assertIn("--rotate", out["hint"])

    def test_failed_rollout_points_to_logs(self):
        self.write_state({"apps": [], "releases": [], "rollout_fails": True})
        code, out = self.run_helper("up", "demo", "--port", "3000")
        self.assertEqual(code, 1)
        self.assertIn("health check failed", out["error"])
        self.assertIn("app logs demo --previous", out["hint"])

    def test_template_app_is_not_pushed(self):
        self.write_state({"apps": [{"id": "abc", "name": "hub", "slug": "hub-xo", "template": "agents-hub",
                                    "source": "image", "image": "registry.test/cache/hub"}], "releases": []})
        code, out = self.run_helper("up", "hub")
        self.assertEqual(code, 2)
        self.assertIn("agents-hub", out["error"])

    def test_doctor(self):
        code, out = self.run_helper("doctor")
        self.assertEqual(code, 0, out)
        self.assertEqual([c["check"] for c in out["checks"]], ["xo-launchpad", "sign-in", "docker", "buildx"])
        self.write_state({"apps": [], "releases": [], "signed_in": False, "docker_down": True})
        code, out = self.run_helper("doctor")
        self.assertEqual(code, 1)
        failed = {c["check"]: c for c in out["checks"] if not c["ok"]}
        self.assertEqual(set(failed), {"sign-in", "docker"})
        self.assertIn("auth login", failed["sign-in"]["fix"])

    def test_login_requires_rotate_flag(self):
        self.run_helper("up", "demo", "--port", "3000")
        code, out = self.run_helper("login", "demo")
        self.assertEqual(code, 2)
        code, out = self.run_helper("login", "demo", "--rotate")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["login_saved"])


if __name__ == "__main__":
    unittest.main()
