"""Sandbox tests for strata-bridge.

Everything runs against a temporary HOME. The real engine (omarchy-local-ai) is the one under test; the
things around it are stand-ins on PATH (tests/fakebin: systemctl, podman, tailscale), and the model
server is Strata's own `serve` with its `--engine mock` (no GPU, no model). Nothing touches the real
~/.local/state/omarchy, the real systemd, Tailscale or the GPU's models.

Run:  python3 -m unittest discover -s ~/.config/omarchy/plugins/<id>/tests -v
"""

import contextlib
import hashlib
import http.server
import importlib.machinery
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import warnings

warnings.simplefilter("ignore", ResourceWarning)

HERE = os.path.dirname(os.path.abspath(__file__))
BRIDGE = os.path.join(os.path.dirname(HERE), "bin", "strata-bridge")
FAKEBIN = os.path.join(HERE, "fakebin")
REAL_PATH = os.environ.get("PATH", "")
REAL_STRATA = shutil.which("strata", path=os.path.join(os.path.expanduser("~"), ".local", "bin") + os.pathsep + REAL_PATH)
ENGINE = shutil.which("omarchy-local-ai")
RID = "strata-qwen4-test-model"
BIG = "strata-too-big"


def free_port():
  with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    return s.getsockname()[1]


def digest(text):
  return hashlib.sha256(text.encode()).hexdigest()


def load_bridge():
  loader = importlib.machinery.SourceFileLoader("strata_bridge_module", BRIDGE)
  spec = importlib.util.spec_from_loader("strata_bridge_module", loader)
  module = importlib.util.module_from_spec(spec)
  loader.exec_module(module)
  return module


class Sandbox:
  def __init__(self):
    self.home = tempfile.mkdtemp(prefix="strata-bridge-sbx-")
    self.sd = os.path.join(self.home, ".fake-sd")
    self.env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "OMARCHY_LOCAL", "STRATA_"))}
    self.env.update(HOME=self.home, PATH=FAKEBIN + os.pathsep + REAL_PATH, FAKE_SD=self.sd,
                    STRATA_BRIDGE_STRATA=REAL_STRATA or "", STRATA_BRIDGE_SERVE_EXTRA="--engine mock")
    os.makedirs(os.path.join(self.home, "src"))
    self.source = os.path.join(self.home, "src", "model-a.json")
    with open(self.source, "w") as f:
      json.dump({"exe": "/nonexistent/strata", "args": ["--max-context", "65536"], "model_name": "qwen4-test-model",
                 "host": "0.0.0.0", "port": 8080, "api_key": "LEAKED-SOURCE-KEY-0123456789", "api_keys": {"OTHER-KEY-0123456789abcdef": {"max_concurrent": 1}},
                 "tokenizer": "/nonexistent"}, f)
    self.big_source = os.path.join(self.home, "src", "too-big.json")
    with open(self.big_source, "w") as f:
      json.dump({"exe": "/nonexistent/strata", "args": ["--max-context", "8192"], "model_name": "too-big"}, f)
    self.ports = {RID: free_port(), BIG: free_port()}
    state = os.path.join(self.home, ".local", "state", "omarchy", "agent-local")
    os.makedirs(state)
    with open(os.path.join(state, "ports.json"), "w") as f:  # the real 11435 is the llama.cpp server's
      json.dump(self.ports, f)
    self.state = state

  def run(self, argv, **kwargs):
    kwargs.setdefault("timeout", 240)
    return subprocess.run(argv, env=self.env, capture_output=True, text=True, **kwargs)

  def bridge(self, *args, **kwargs):
    return self.run([BRIDGE, *args], **kwargs)

  def engine(self, *args, **kwargs):
    return self.run([ENGINE, *args], **kwargs)

  def status(self):
    result = self.engine("status", "--json")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)

  def key(self):
    with open(os.path.join(self.home, ".config", "omarchy", "agent-local", "key")) as f:
      return f.read().strip()

  def path(self, *parts):
    return os.path.join(self.home, *parts)

  def close(self):
    for rid in (RID, BIG):
      with contextlib.suppress(Exception):
        self.run(["systemctl", "--user", "stop", f"omarchy-agent-local-model-{rid}.service"], timeout=60)
    shutil.rmtree(self.home, ignore_errors=True)


def fetch(port, path="/v1/models", key=None, timeout=10):
  import urllib.error
  import urllib.request
  request = urllib.request.Request(f"http://127.0.0.1:{port}{path}")
  if key:
    request.add_header("Authorization", f"Bearer {key}")
  try:
    with urllib.request.urlopen(request, timeout=timeout) as response:
      return response.status, response.read()
  except urllib.error.HTTPError as error:
    return error.code, b""


@unittest.skipUnless(ENGINE and REAL_STRATA, "needs omarchy-local-ai and Strata installed")
class EndToEnd(unittest.TestCase):
  """One sandbox for the whole life of a model, in order: register, refuse, start, share, stop, remove."""

  @classmethod
  def setUpClass(cls):
    cls.sbx = Sandbox()

  @classmethod
  def tearDownClass(cls):
    cls.sbx.close()

  def test_01_add_writes_what_the_engine_reads(self):
    s = self.sbx
    result = s.bridge("add", s.source, "--peak-gpu-gib", "0.5", "--peak-ram-gib", "1")
    self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
    manifest = json.load(open(os.path.join(s.state, "models", f"{RID}.json")))
    self.assertEqual(manifest["recipe_id"], RID)
    self.assertEqual(manifest["image"], "")
    self.assertEqual(manifest["files"], [])
    self.assertEqual(manifest["variant"]["ctx"], 65536)
    self.assertTrue(manifest["unchecked"], "the engine's first start should check authentication")
    self.assertEqual(json.load(open(os.path.join(s.state, "ports.json")))[RID], s.ports[RID])
    unit = open(s.path(".config", "systemd", "user", f"omarchy-agent-local-model-{RID}.service")).read()
    self.assertIn("Type=exec", unit)
    self.assertIn("wait-ready", unit)
    self.assertNotIn("LEAKED", unit)
    row = s.status()["models"][RID]
    self.assertEqual((row["recipe"], row["kind"], row["unit"], row["port"], row["ctx"]), (RID, "text", "inactive", s.ports[RID], 65536))
    self.assertEqual(row["endpoint"], f"http://127.0.0.1:{s.ports[RID]}/v1")

  def test_02_sync_is_idempotent(self):
    s = self.sbx
    before = open(os.path.join(s.state, "models", f"{RID}.json")).read()
    result = s.bridge("sync", "--json")
    self.assertEqual(result.returncode, 0, result.stderr)
    report = json.loads(result.stdout)
    self.assertEqual(report["changed"], [])
    self.assertEqual(open(os.path.join(s.state, "models", f"{RID}.json")).read(), before)

  def test_03_a_model_that_cannot_fit_is_refused_with_a_reason(self):
    s = self.sbx
    self.assertEqual(s.bridge("add", s.big_source, "--id", BIG, "--peak-gpu-gib", "999").returncode, 0)
    result = s.engine("start", BIG)
    self.assertNotEqual(result.returncode, 0)
    self.assertRegex(result.stderr + result.stdout, r"(?i)GPU|memory")
    self.assertEqual(s.status()["models"][BIG]["unit"], "inactive")

  def test_04_start_through_the_engine_and_the_key_is_required(self):
    s = self.sbx
    result = s.engine("start", RID, timeout=300)
    self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
    row = s.status()["models"][RID]
    self.assertEqual((row["unit"], row["sub_state"]), ("active", "running"))
    manifest = json.load(open(os.path.join(s.state, "models", f"{RID}.json")))
    self.assertNotIn("unchecked", manifest, "the engine's own post-start authentication check passed and cleared the flag")
    self.assertIn("observed", manifest)
    port, key = s.ports[RID], s.key()
    self.assertEqual(fetch(port)[0], 401)
    self.assertEqual(fetch(port, key="not-the-key-not-the-key")[0], 401)
    code, body = fetch(port, key=key)
    self.assertEqual(code, 200)
    self.assertEqual([m["id"] for m in json.loads(body)["data"]], [RID])
    self.assertEqual(fetch(port, "/status")[0], 401)
    # The model listens on loopback only.
    listening = subprocess.run(["ss", "-ltn", f"sport = :{port}"], capture_output=True, text=True).stdout
    self.assertIn(f"127.0.0.1:{port}", listening)
    self.assertNotIn(f"0.0.0.0:{port}", listening)
    self.assertNotIn(f"*:{port}", listening)

  def test_05_the_unit_serves_a_copy_without_any_key(self):
    s = self.sbx
    path = s.path(".local", "state", "omarchy", "strata-bridge", "configs", f"{RID}.json")
    self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")
    config = json.load(open(path))
    self.assertEqual((config["model_name"], config["host"], config["port"]), (RID, "127.0.0.1", s.ports[RID]))
    self.assertNotIn("api_key", config)
    self.assertNotIn("api_keys", config)
    self.assertEqual(json.load(open(s.source))["host"], "0.0.0.0", "the source run config is never edited")

  def test_06_overlay_and_pi_use_the_model_without_the_key_in_files(self):
    s = self.sbx
    result = s.engine("overlay", "pi", RID)
    self.assertEqual(result.returncode, 0, result.stderr)
    lines = result.stdout.split("\n")[:3]
    self.assertEqual(lines[1:], ["omarchy-local", RID])
    self.assertNotIn(s.key(), open(lines[0]).read())

  def test_07_share_publishes_one_route_and_pair_gets_the_key_by_export_only(self):
    s = self.sbx
    result = s.engine("share", RID)
    self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
    serve = json.load(open(os.path.join(s.sd, "serve.json")))
    handlers = serve["Web"]["testhost.tail1234.ts.net:443"]["Handlers"]
    self.assertEqual(handlers[f"/local-ai/{RID}"], {"Proxy": f"http://127.0.0.1:11430/{RID}"})
    listing = json.loads(handlers["/local-ai/models.json"]["Text"])
    self.assertEqual([m["recipe"] for m in listing["models"]], [RID])
    self.assertEqual(listing["models"][0]["unit"], "active")
    self.assertNotIn(s.key(), json.dumps(serve), "the key is never published")
    self.assertEqual(json.load(open(s.path(".config", "omarchy", "agent-local", "shares.json")))["recipes"], [RID])
    export = json.loads(s.engine("share", "--export").stdout)
    self.assertEqual(digest(export["key"]), digest(s.key()))
    self.assertEqual(export["shared"], [RID])

  def test_08_the_engines_share_proxy_passes_the_key_check_through(self):
    s = self.sbx
    script = """
import json, sys, threading, http.server, urllib.request, urllib.error
sys.path.insert(0, "/usr/share/omarchy-local-ai")
import agent_local
rid, port, key = sys.argv[1], int(sys.argv[2]), open(agent_local.key_path()).read().strip()
tracker = agent_local.ClientTracker(agent_local.clients_path())
handler = agent_local.make_share_proxy(tracker, ports=lambda: {rid: port}, shares=lambda: [rid], key=lambda: key)
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
def get(headers):
  req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/{rid}/v1/models", headers=headers)
  try:
    return urllib.request.urlopen(req, timeout=10).status
  except urllib.error.HTTPError as e:
    return e.code
print(json.dumps([get({}), get({"Authorization": "Bearer wrong-wrong-wrong-wrong"}), get({"Authorization": "Bearer " + key})]))
"""
    result = s.run(["python3", "-I", "-c", script, RID, str(s.ports[RID])])
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(json.loads(result.stdout.strip().splitlines()[-1]), [401, 401, 200])

  def test_09_share_off_withdraws_the_route(self):
    s = self.sbx
    self.assertEqual(s.engine("share", RID, "--off").returncode, 0)
    serve = json.load(open(os.path.join(s.sd, "serve.json")))
    handlers = serve["Web"]["testhost.tail1234.ts.net:443"]["Handlers"]
    self.assertNotIn(f"/local-ai/{RID}", handlers)
    self.assertNotIn("/local-ai/models.json", handlers)
    self.assertEqual(json.load(open(s.path(".config", "omarchy", "agent-local", "shares.json")))["recipes"], [])

  def test_10_stop_through_the_engine(self):
    s = self.sbx
    result = s.engine("stop", RID, timeout=120)
    self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
    self.assertEqual(s.status()["models"][RID]["unit"], "inactive")
    time.sleep(0.5)
    with self.assertRaises(Exception):
      fetch(s.ports[RID], timeout=2)
    with open(os.path.join(s.sd, f"omarchy-agent-local-model-{RID}.service.log"), "rb") as f:
      log = f.read().decode(errors="replace")
    self.assertNotIn(s.key(), log, "the key is in no log")

  def test_11_the_key_is_in_no_file_of_the_sandbox_but_the_engines_key_file(self):
    s = self.sbx
    key = s.key().encode()
    keyfile = s.path(".config", "omarchy", "agent-local", "key")
    for directory, _, names in os.walk(s.home):
      for name in names:
        path = os.path.join(directory, name)
        if path == keyfile or os.path.islink(path):
          continue
        with contextlib.suppress(OSError):
          self.assertNotIn(key, open(path, "rb").read(), path)

  def test_12_remove_through_the_engine_is_respected_and_strata_files_stay(self):
    s = self.sbx
    decoy = s.path(".local", "share", "omarchy", "agent-local", "models", "qwen4-35b-a3b")
    os.makedirs(decoy)
    with open(os.path.join(decoy, "keep.gguf"), "w") as f:
      f.write("strata's own file")
    self.assertEqual(s.engine("remove", RID).returncode, 0)
    self.assertNotIn(RID, s.status()["models"])
    self.assertTrue(os.path.exists(os.path.join(decoy, "keep.gguf")))
    report = json.loads(s.bridge("sync", "--json").stdout)
    self.assertTrue(any("removed with omarchy models" in n for n in report["notes"]), report)
    self.assertFalse(os.path.exists(os.path.join(s.state, "models", f"{RID}.json")), "not added again behind the user's back")
    self.assertFalse(os.path.exists(s.path(".config", "systemd", "user", f"omarchy-agent-local-model-{RID}.service")))
    self.assertEqual(s.bridge("add", s.source, "--peak-gpu-gib", "0.5", "--peak-ram-gib", "1").returncode, 0)
    self.assertIn(RID, s.status()["models"])

  def test_13_hook_install_refuses_foreign_files_and_removes_cleanly(self):
    s = self.sbx
    hook = s.path(".config", "omarchy", "hooks", "post-update.d", "50-strata-bridge")
    os.makedirs(os.path.dirname(hook))
    with open(hook, "w") as f:
      f.write("#!/bin/bash\necho someone else's\n")
    self.assertNotEqual(s.bridge("install-hook").returncode, 0)
    os.unlink(hook)
    self.assertEqual(s.bridge("install-hook").returncode, 0)
    self.assertTrue(os.access(hook, os.X_OK))
    self.assertEqual(s.run(["bash", hook]).returncode, 0)
    self.assertEqual(s.bridge("remove-hook").returncode, 0)
    self.assertFalse(os.path.exists(hook))

  def test_14_forget_and_uninstall_leave_nothing_behind(self):
    s = self.sbx
    self.assertEqual(s.bridge("install-hook").returncode, 0)
    self.assertEqual(s.bridge("forget", BIG).returncode, 0)
    self.assertNotIn(BIG, s.status()["models"])
    self.assertNotIn(BIG, json.load(open(os.path.join(s.state, "ports.json"))))
    self.assertEqual(s.bridge("uninstall").returncode, 0)  # without --yes it only says what it would do
    self.assertTrue(os.path.exists(os.path.join(s.state, "models", f"{RID}.json")))
    self.assertEqual(s.bridge("uninstall", "--yes").returncode, 0)
    self.assertEqual(os.listdir(os.path.join(s.state, "models")), [])
    self.assertEqual(json.load(open(os.path.join(s.state, "ports.json"))), {})
    self.assertEqual([n for n in os.listdir(s.path(".config", "systemd", "user")) if n.startswith("omarchy-agent-local-model-")], [])
    self.assertFalse(os.path.exists(s.path(".config", "omarchy", "hooks", "post-update.d", "50-strata-bridge")))
    self.assertFalse(os.path.exists(s.path(".local", "state", "omarchy", "strata-bridge")))
    self.assertEqual(s.status()["models"], {})
    self.assertTrue(os.path.exists(s.source), "Strata's run configs are not touched")


@unittest.skipUnless(ENGINE, "needs omarchy-local-ai")
class WriterSafety(unittest.TestCase):
  """In-process: the checks that stop one broken manifest from breaking `omarchy models` for every model."""

  def setUp(self):
    self.sbx = Sandbox()
    self.saved = dict(os.environ)
    os.environ.update(self.sbx.env)
    self.bridge = load_bridge()

  def tearDown(self):
    os.environ.clear()
    os.environ.update(self.saved)
    self.sbx.close()

  def manifest(self):
    config = self.bridge.load_run_config(self.sbx.source)
    entry = {"source": self.sbx.source}
    return self.bridge.build_manifest(RID, entry, config, self.bridge.machine_profile())

  def test_a_valid_manifest_passes_and_a_broken_one_is_refused_before_it_is_written(self):
    self.bridge.validate_manifest(self.manifest())
    for field in ("image", "files", "variant", "recipe", "gpu", "profile", "roles", "fileset", "runtime"):
      broken = self.manifest()
      del broken[field]
      with self.assertRaises(self.bridge.BridgeError, msg=field):
        self.bridge.install_manifest(RID, broken)
      self.assertFalse(os.path.exists(os.path.join(self.sbx.state, "models", f"{RID}.json")), field)
    for broken in (dict(self.manifest(), variant={"ctx": "big", "peak_gpu_gib": 1, "peak_ram_gib": 1}),
                   dict(self.manifest(), recipe_id="not-ours"),
                   dict(self.manifest(), gpu="no-such-gpu")):
      with self.assertRaises(self.bridge.BridgeError):
        self.bridge.install_manifest(RID, broken)

  def test_what_the_checks_miss_the_engine_catches_and_the_manifest_is_rolled_back(self):
    self.bridge.validate_manifest = lambda manifest: None  # as if the shape check had a gap
    broken = self.manifest()
    del broken["image"]  # the engine reads manifest["image"] on every status write
    with self.assertRaises(self.bridge.BridgeError):
      self.bridge.install_manifest(RID, broken)
    self.assertFalse(os.path.exists(os.path.join(self.sbx.state, "models", f"{RID}.json")))
    self.assertEqual(self.sbx.status()["models"], {}, "the engine still works for everyone else")

  def test_an_update_that_the_engine_rejects_restores_the_previous_manifest(self):
    good = self.manifest()
    self.bridge.install_manifest(RID, good)
    before = open(os.path.join(self.sbx.state, "models", f"{RID}.json")).read()
    self.bridge.validate_manifest = lambda manifest: None
    broken = dict(good)
    del broken["variant"]
    with self.assertRaises(self.bridge.BridgeError):
      self.bridge.install_manifest(RID, broken)
    self.assertEqual(open(os.path.join(self.sbx.state, "models", f"{RID}.json")).read(), before)
    self.assertIn(RID, self.sbx.status()["models"])

  def test_a_unit_that_is_not_ours_is_never_overwritten_or_removed(self):
    path = self.bridge.unit_path(RID)
    os.makedirs(os.path.dirname(path))
    with open(path, "w") as f:
      f.write("[Service]\nExecStart=/bin/true\n")
    with self.assertRaises(self.bridge.BridgeError):
      self.bridge.write_unit(RID)
    with self.assertRaises(self.bridge.BridgeError):
      self.bridge.remove_unit(RID)
    self.assertIn("/bin/true", open(path).read())

  def test_the_key_is_made_once_and_never_replaced(self):
    path = self.bridge.key_path()
    self.assertFalse(os.path.exists(path))
    first = self.bridge.ensure_key()
    self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")
    self.assertEqual(self.bridge.ensure_key(), first)
    results = []
    os.unlink(path)
    threads = [threading.Thread(target=lambda: results.append(self.bridge.ensure_key())) for _ in range(12)]
    for t in threads:
      t.start()
    for t in threads:
      t.join()
    self.assertEqual(len(set(results)), 1, "concurrent first calls all see one key")
    self.assertEqual(self.bridge.ensure_key(), results[0])
    self.assertEqual([n for n in os.listdir(os.path.dirname(path)) if n.startswith(".tmp-")], [])

  def test_add_makes_the_key_before_any_unit_can_start(self):
    self.assertFalse(os.path.exists(self.bridge.key_path()))
    result = self.sbx.bridge("add", self.sbx.source, "--peak-gpu-gib", "0.5", "--peak-ram-gib", "1")
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertTrue(os.path.isfile(self.bridge.key_path()))

  def test_unit_quoting_and_no_key(self):
    text = self.bridge.render_unit(RID)
    self.assertNotIn("STRATA_API_KEY", text)
    self.assertNotIn("Environment=" + "STRATA", text)
    self.assertIn(f"run {RID}", text)
    self.assertEqual(self.bridge.systemd_quote('a"b%c$d'), '"a\\"b%%c$$d"')

  def test_the_engines_unit_name_and_hooks_are_matched(self):
    self.assertEqual(self.bridge.unit_name(RID), f"omarchy-agent-local-model-{RID}.service")
    text = self.bridge.render_unit(RID)
    self.assertIn(" hook started ", text)
    self.assertIn(" hook stopped ", text)


class ServerCheck(unittest.TestCase):
  """The check every start runs: a server that does not enforce the key is refused."""

  def serve(self, enforce):
    key = "k" * 32

    class Handler(http.server.BaseHTTPRequestHandler):
      def log_message(self, *args):
        pass

      def do_GET(self):
        if enforce and self.headers.get("Authorization") != f"Bearer {key}":
          self.send_response(401)
          self.send_header("Content-Length", "0")
          self.end_headers()
          return
        body = json.dumps({"data": [{"id": RID}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    self.addCleanup(server.shutdown)
    return server.server_port, key

  def test_enforcing_server_is_ready(self):
    bridge = load_bridge()
    port, key = self.serve(True)
    self.assertEqual(bridge.check_server(RID, port, key), (None, ""))
    self.assertEqual(bridge.check_server("strata-other", port, key)[0], "fatal")

  def test_open_server_is_refused(self):
    bridge = load_bridge()
    port, key = self.serve(False)
    state, why = bridge.check_server(RID, port, key)
    self.assertEqual(state, "fatal")
    self.assertIn("doesn't enforce its key", why)

  def test_nothing_listening_means_wait(self):
    bridge = load_bridge()
    self.assertEqual(bridge.check_server(RID, free_port(), "k" * 32)[0], "wait")


@unittest.skipUnless(REAL_STRATA, "needs Strata installed")
class StrataPlan(unittest.TestCase):
  def test_serve_accepts_the_derived_config_without_starting_anything(self):
    sbx = Sandbox()
    self.addCleanup(sbx.close)
    saved = dict(os.environ)
    os.environ.update(sbx.env)
    self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
    bridge = load_bridge()
    path = bridge.derive_config(RID, {"source": sbx.source}, 18555)
    result = subprocess.run([REAL_STRATA, "serve", "--plan", "--json", "--profile", path, "--host", "127.0.0.1", "--port", "18555", "--engine", "mock"],
                            capture_output=True, text=True, env=sbx.env, timeout=60)
    self.assertEqual(result.returncode, 0, result.stderr)
    plan = json.loads(result.stdout)["plan"]
    self.assertEqual(plan["model_name"], RID)
    self.assertEqual(plan["effective"]["host"], "127.0.0.1")
    self.assertNotIn("LEAKED", result.stdout)


if __name__ == "__main__":
  unittest.main()
