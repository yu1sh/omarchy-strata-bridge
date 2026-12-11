"""Engine integration tests for strata-bridge: they run the real omarchy-local-ai engine.

Everything runs against a temporary HOME. The real engine (omarchy-local-ai) is the one under test; the
things around it are stand-ins on PATH (tests/fakebin: systemctl, podman, tailscale), and the model
server is Strata's own `serve` with its `--engine mock` (no GPU, no model). Nothing touches the real
~/.local/state/omarchy, the real systemd, Tailscale or the GPU's models.

Each class is skipped, with the reason, when what it needs is missing (see support.py). The tests that
need only Python are in test_bridge_unit.py.

Run:  python3 -m unittest discover -s tests -v
"""

import contextlib
import json
import os
import shutil
import subprocess
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from support import (BIG, BRIDGE, RID, Sandbox, REAL_STRATA, InProcessBridge, digest, load_bridge, load_json, needs_engine,
                      needs_engine_and_strata, needs_strata, read_file, require_gpu)


def fetch(port, path="/v1/models", key=None, timeout=10):
  request = urllib.request.Request(f"http://127.0.0.1:{port}{path}")
  if key:
    request.add_header("Authorization", f"Bearer {key}")
  try:
    with urllib.request.urlopen(request, timeout=timeout) as response:
      return response.status, response.read()
  except urllib.error.HTTPError as error:
    error.close()
    return error.code, b""


@needs_engine_and_strata
class EndToEnd(unittest.TestCase):
  """One sandbox for the whole life of a model, in order: register, refuse, start, share, stop, remove."""

  sbx: Sandbox

  @classmethod
  def setUpClass(cls):
    require_gpu()
    cls.sbx = Sandbox()

  @classmethod
  def tearDownClass(cls):
    cls.sbx.close()

  def test_01_add_writes_what_the_engine_reads(self):
    s = self.sbx
    result = s.bridge("add", s.source, "--peak-gpu-gib", "0.5", "--peak-ram-gib", "1")
    self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
    manifest = load_json(os.path.join(s.state, "models", f"{RID}.json"))
    self.assertEqual(manifest["recipe_id"], RID)
    self.assertEqual(manifest["image"], "")
    self.assertEqual(manifest["files"], [])
    self.assertEqual(manifest["variant"]["ctx"], 65536)
    self.assertTrue(manifest["unchecked"], "the engine's first start should check authentication")
    self.assertEqual(load_json(os.path.join(s.state, "ports.json"))[RID], s.ports[RID])
    unit = read_file(s.path(".config", "systemd", "user", f"omarchy-agent-local-model-{RID}.service"))
    self.assertIn("Type=exec", unit)
    self.assertIn("wait-ready", unit)
    self.assertNotIn("LEAKED", unit)
    row = s.status()["models"][RID]
    self.assertEqual((row["recipe"], row["kind"], row["unit"], row["port"], row["ctx"]), (RID, "text", "inactive", s.ports[RID], 65536))
    self.assertEqual(row["endpoint"], f"http://127.0.0.1:{s.ports[RID]}/v1")

  def test_02_sync_is_idempotent(self):
    s = self.sbx
    before = read_file(os.path.join(s.state, "models", f"{RID}.json"))
    result = s.bridge("sync", "--json")
    self.assertEqual(result.returncode, 0, result.stderr)
    report = json.loads(result.stdout)
    self.assertEqual(report["changed"], [])
    self.assertEqual(read_file(os.path.join(s.state, "models", f"{RID}.json")), before)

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
    manifest = load_json(os.path.join(s.state, "models", f"{RID}.json"))
    self.assertNotIn("unchecked", manifest, "the engine's own post-start authentication check passed and cleared the flag")
    self.assertIn("observed", manifest)
    port, key = s.ports[RID], s.key()
    self.assertEqual(fetch(port)[0], 401)
    self.assertEqual(fetch(port, key="not-the-key-not-the-key")[0], 401)
    code, body = fetch(port, key=key)
    self.assertEqual(code, 200)
    self.assertEqual([m["id"] for m in json.loads(body)["data"]], ["qwen4-test-model", RID])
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
    config = load_json(path)
    self.assertEqual((config["model_name"], config["aliases"], config["host"], config["port"]),
                     ("qwen4-test-model", [RID], "127.0.0.1", s.ports[RID]))
    self.assertNotIn("api_key", config)
    self.assertNotIn("api_keys", config)
    self.assertEqual(load_json(s.source)["host"], "0.0.0.0", "the source run config is never edited")

  def test_06_overlay_and_pi_use_the_model_without_the_key_in_files(self):
    s = self.sbx
    result = s.engine("overlay", "pi", RID)
    self.assertEqual(result.returncode, 0, result.stderr)
    lines = result.stdout.split("\n")[:3]
    self.assertEqual(lines[1:], ["omarchy-local", RID])
    self.assertNotIn(s.key(), read_file(lines[0]))

  def test_07_share_publishes_one_route_and_pair_gets_the_key_by_export_only(self):
    s = self.sbx
    result = s.engine("share", RID)
    self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
    serve = load_json(os.path.join(s.sd, "serve.json"))
    handlers = serve["Web"]["testhost.tail1234.ts.net:443"]["Handlers"]
    self.assertEqual(handlers[f"/local-ai/{RID}"], {"Proxy": f"http://127.0.0.1:11430/{RID}"})
    listing = json.loads(handlers["/local-ai/models.json"]["Text"])
    self.assertEqual([m["recipe"] for m in listing["models"]], [RID])
    self.assertEqual(listing["models"][0]["unit"], "active")
    self.assertNotIn(s.key(), json.dumps(serve), "the key is never published")
    self.assertEqual(load_json(s.path(".config", "omarchy", "agent-local", "shares.json"))["recipes"], [RID])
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
    with urllib.request.urlopen(req, timeout=10) as response:
      return response.status
  except urllib.error.HTTPError as e:
    e.close()
    return e.code
print(json.dumps([get({}), get({"Authorization": "Bearer wrong-wrong-wrong-wrong"}), get({"Authorization": "Bearer " + key})]))
"""
    result = s.run(["python3", "-I", "-c", script, RID, str(s.ports[RID])])
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(json.loads(result.stdout.strip().splitlines()[-1]), [401, 401, 200])

  def test_09_share_off_withdraws_the_route(self):
    s = self.sbx
    self.assertEqual(s.engine("share", RID, "--off").returncode, 0)
    serve = load_json(os.path.join(s.sd, "serve.json"))
    handlers = serve["Web"]["testhost.tail1234.ts.net:443"]["Handlers"]
    self.assertNotIn(f"/local-ai/{RID}", handlers)
    self.assertNotIn("/local-ai/models.json", handlers)
    self.assertEqual(load_json(s.path(".config", "omarchy", "agent-local", "shares.json"))["recipes"], [])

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
          self.assertNotIn(key, read_file(path, "rb"), path)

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
    # `omarchy update` goes on even when the plugin has been removed since the hook was written.
    helper = s.path("plugin", "bin", "strata-bridge")
    os.makedirs(os.path.dirname(helper))
    shutil.copy(BRIDGE, helper)
    self.assertEqual(s.run([helper, "install-hook"]).returncode, 0)
    self.assertEqual(s.run(["bash", hook]).returncode, 0)
    os.unlink(helper)
    self.assertEqual(s.run(["bash", hook]).returncode, 0)
    self.assertEqual(s.bridge("remove-hook").returncode, 0)

  def test_14_forget_and_uninstall_leave_nothing_behind(self):
    s = self.sbx
    self.assertEqual(s.bridge("install-hook").returncode, 0)
    self.assertEqual(s.bridge("forget", BIG).returncode, 0)
    self.assertNotIn(BIG, s.status()["models"])
    self.assertNotIn(BIG, load_json(os.path.join(s.state, "ports.json")))
    self.assertEqual(s.bridge("uninstall").returncode, 0)  # without --yes it only says what it would do
    self.assertTrue(os.path.exists(os.path.join(s.state, "models", f"{RID}.json")))
    self.assertEqual(s.bridge("uninstall", "--yes").returncode, 0)
    self.assertEqual(os.listdir(os.path.join(s.state, "models")), [])
    self.assertEqual(load_json(os.path.join(s.state, "ports.json")), {})
    self.assertEqual([n for n in os.listdir(s.path(".config", "systemd", "user")) if n.startswith("omarchy-agent-local-model-")], [])
    self.assertFalse(os.path.exists(s.path(".config", "omarchy", "hooks", "post-update.d", "50-strata-bridge")))
    self.assertFalse(os.path.exists(s.path(".local", "state", "omarchy", "strata-bridge", "registry.json")))
    self.assertEqual(s.status()["models"], {})
    self.assertTrue(os.path.exists(s.source), "Strata's run configs are not touched")


@needs_engine
class WriterSafety(InProcessBridge):
  """In-process: the checks that stop one broken manifest from breaking `omarchy models` for every model."""

  def setUp(self):
    require_gpu()
    super().setUp()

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
    before = read_file(os.path.join(self.sbx.state, "models", f"{RID}.json"))
    self.bridge.validate_manifest = lambda manifest: None
    broken = dict(good)
    del broken["variant"]
    with self.assertRaises(self.bridge.BridgeError):
      self.bridge.install_manifest(RID, broken)
    self.assertEqual(read_file(os.path.join(self.sbx.state, "models", f"{RID}.json")), before)
    self.assertIn(RID, self.sbx.status()["models"])

  def test_add_makes_the_key_before_any_unit_can_start(self):
    self.assertFalse(os.path.exists(self.bridge.key_path()))
    result = self.sbx.bridge("add", self.sbx.source, "--peak-gpu-gib", "0.5", "--peak-ram-gib", "1")
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertTrue(os.path.isfile(self.bridge.key_path()))


@needs_strata
class StrataPlan(unittest.TestCase):
  def test_serve_accepts_the_derived_config_without_starting_anything(self):
    assert REAL_STRATA is not None
    sbx = Sandbox()
    self.addCleanup(sbx.close)
    env = mock.patch.dict(os.environ, sbx.env)
    env.start()
    self.addCleanup(env.stop)
    bridge = load_bridge()
    path = bridge.derive_config(RID, {"source": sbx.source}, 18555)
    result = subprocess.run([REAL_STRATA, "serve", "--plan", "--json", "--profile", path, "--host", "127.0.0.1", "--port", "18555", "--engine", "mock"],
                            capture_output=True, text=True, env=sbx.env, timeout=60)
    self.assertEqual(result.returncode, 0, result.stderr)
    plan = json.loads(result.stdout)["plan"]
    self.assertEqual(plan["model_name"], "qwen4-test-model")
    self.assertEqual(plan["effective"]["host"], "127.0.0.1")
    self.assertNotIn("LEAKED", result.stdout)


if __name__ == "__main__":
  unittest.main()
