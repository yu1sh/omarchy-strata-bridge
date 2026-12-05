"""Unit tests for strata-bridge that need only Python: no engine, no Strata, no GPU, no systemd.

They run anywhere, so CI runs them. The tests that need the real omarchy-local-ai engine are in
test_bridge_engine.py and are skipped (with the reason) where it is not installed.

Run:  python3 -m unittest discover -s tests -v
"""

import http.server
import io
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from support import BRIDGE, RID, InProcessBridge, digest, free_port, load_bridge

# What `omarchy models profile` prints for one NVIDIA card, kept here so a manifest can be built without a GPU.
PROFILE = {
  "platform": "x86", "ram_gib": 32.0, "ram_class": 32,
  "gpus": [{"vendor": "nvidia", "family": "nvidia-rtx4050-laptop", "render_node": "", "vram_gib": 6.0, "gtt_gib": 0,
            "unified": False, "memory_gib": 6.0, "max_memory_gib": 6.0, "vram_class": 8, "compute_cap": "8.9",
            "nvidia_index": "0", "nvidia_uuid": "GPU-00000000-0000-0000-0000-000000000000", "sysfs": ""}],
}


class ManifestGuard(InProcessBridge):
  """One broken manifest makes `omarchy models status` fail for every model; the bridge refuses it before
  writing anything. (With the real engine reading it back: WriterSafety in test_bridge_engine.py.)"""

  def manifest(self):
    config = self.bridge.load_run_config(self.sbx.source)
    return self.bridge.build_manifest(RID, {"source": self.sbx.source}, config, PROFILE)

  def test_a_manifest_the_bridge_builds_is_valid(self):
    self.bridge.validate_manifest(self.manifest())

  def test_a_broken_manifest_is_refused_and_nothing_is_written(self):
    path = os.path.join(self.sbx.state, "models", f"{RID}.json")
    for field in ("image", "files", "variant", "recipe", "gpu", "profile", "roles", "fileset", "runtime"):
      broken = self.manifest()
      del broken[field]
      with self.assertRaises(self.bridge.BridgeError, msg=field):
        self.bridge.install_manifest(RID, broken)
      self.assertFalse(os.path.exists(path), field)
    for broken in (dict(self.manifest(), variant={"ctx": "big", "peak_gpu_gib": 1, "peak_ram_gib": 1}),
                   dict(self.manifest(), recipe_id="not-ours"),
                   dict(self.manifest(), gpu="no-such-gpu"),
                   "not an object"):
      with self.assertRaises(self.bridge.BridgeError):
        self.bridge.install_manifest(RID, broken)
      self.assertFalse(os.path.exists(path))

  def test_failed_readback_restores_manifest_and_keeps_other_ports(self):
    bridge = self.bridge
    path = Path(bridge.manifest_path(RID))
    old_manifest = self.manifest()
    old_manifest["recipe"]["name"] = "Old label"
    path.parent.mkdir()
    before = json.dumps(old_manifest)
    path.write_text(before)
    ports = Path(bridge.ports_path())
    ports.write_text("{}")

    def readback():
      if path.read_text() == before:
        return {"models": {}}
      ports.write_text(json.dumps({RID: 19000, "other-model": 19001}))
      raise OSError("engine unavailable")

    with mock.patch.object(bridge, "engine_status", side_effect=readback):
      with self.assertRaises(OSError):
        bridge.install_manifest(RID, self.manifest())
    self.assertEqual(path.read_text(), before)
    self.assertEqual(json.loads(ports.read_text()), {"other-model": 19001})


class KeyAndUnit(InProcessBridge):
  def test_a_unit_that_is_not_ours_is_never_overwritten_or_removed(self):
    path = self.bridge.unit_path(RID)
    os.makedirs(os.path.dirname(path))
    with open(path, "w") as f:
      f.write("[Service]\nExecStart=/bin/true\n")
    with self.assertRaises(self.bridge.BridgeError):
      self.bridge.write_unit(RID)
    with self.assertRaises(self.bridge.BridgeError):
      self.bridge.remove_unit(RID)
    self.assertIn("/bin/true", Path(path).read_text())

  def test_failed_daemon_reload_restores_the_unit(self):
    bridge = self.bridge
    path = Path(bridge.unit_path(RID))
    with mock.patch.object(bridge, "reload_units", side_effect=bridge.BridgeError("reload failed")):
      with self.assertRaises(bridge.BridgeError):
        bridge.write_unit(RID)
      self.assertFalse(path.exists())
      path.write_text(bridge.render_unit(RID))
      with self.assertRaises(bridge.BridgeError):
        bridge.remove_unit(RID)
      self.assertEqual(path.read_text(), bridge.render_unit(RID))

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


  def test_first_calls_from_separate_processes_all_get_one_key(self):
    # The unit's `run` and its `wait-ready` start together on a first run, as two processes.
    code = ("import importlib.machinery, importlib.util, sys, time\n"
            "loader = importlib.machinery.SourceFileLoader('b', sys.argv[1])\n"
            "module = importlib.util.module_from_spec(importlib.util.spec_from_loader('b', loader))\n"
            "loader.exec_module(module)\n"
            "time.sleep(max(0, float(sys.argv[2]) - time.time()))\n"
            "import hashlib\n"
            "print(hashlib.sha256(module.ensure_key().encode()).hexdigest())\n")
    for _ in range(3):
      path = self.bridge.key_path()
      if os.path.exists(path):
        os.unlink(path)
      start = str(time.time() + 1.5)
      children = [subprocess.Popen([sys.executable, "-c", code, BRIDGE, start], env=self.sbx.env, stdout=subprocess.PIPE, text=True) for _ in range(8)]
      digests = {child.communicate(timeout=60)[0].strip() for child in children}
      self.assertEqual(len(digests), 1, "every process saw the same key")
      self.assertEqual(digest(self.bridge.ensure_key()), digests.pop())


class Cleanup(InProcessBridge):
  def register(self):
    self.bridge.save_registry({"models": {RID: {"source": self.sbx.source}}})

  def test_forget_refuses_unreadable_or_foreign_manifests_before_touching_unit(self):
    self.register()
    bridge = self.bridge
    self.assertTrue(bridge.write_unit(RID))
    path = Path(bridge.manifest_path(RID))
    path.parent.mkdir()
    for contents in ("{", "null", '{"runtime_id":"foreign"}'):
      with self.subTest(contents=contents):
        path.write_text(contents)
        with mock.patch.object(bridge, "run_engine") as engine:
          self.assertEqual(bridge.main(["forget", RID]), 1)
          engine.assert_not_called()
        self.assertEqual(path.read_text(), contents)
        self.assertTrue(Path(bridge.unit_path(RID)).exists())
        self.assertIn(RID, bridge.load_registry()["models"])

  def test_forget_preserves_a_share_on_engine_failure(self):
    self.register()
    bridge = self.bridge
    self.assertTrue(bridge.write_unit(RID))
    shares = Path(bridge.shares_path())
    shares.parent.mkdir(parents=True)
    before = json.dumps({"recipes": [RID, "other"]})
    shares.write_text(before)
    with mock.patch.object(bridge, "run_engine", return_value=subprocess.CompletedProcess([], 1)):
      self.assertEqual(bridge.main(["forget", RID]), 1)
    self.assertEqual(shares.read_text(), before)
    self.assertTrue(Path(bridge.unit_path(RID)).exists())

  def test_hook_mention_is_not_ownership(self):
    path = Path(self.bridge.hook_path())
    path.parent.mkdir(parents=True)
    before = "#!/bin/bash\necho strata-bridge\n"
    path.write_text(before)
    for command in ("install-hook", "remove-hook"):
      self.assertEqual(self.bridge.main([command]), 1)
      self.assertEqual(path.read_text(), before)

  def test_uninstall_keeps_the_lock_and_unrelated_files(self):
    bridge = self.bridge
    self.register()
    other = Path(bridge.bridge_state(), "notes")
    other.write_text("keep")
    with bridge.registry_lock():
      lock = other.with_name("registry.lock")
      inode = lock.stat().st_ino
    with mock.patch.object(bridge, "run_engine"):
      self.assertEqual(bridge.main(["uninstall", "--yes"]), 0)
    self.assertEqual(lock.stat().st_ino, inode)
    self.assertEqual(other.read_text(), "keep")
    self.assertFalse(Path(bridge.registry_path()).exists())

  def test_status_resolves_the_same_executables_as_runtime(self):
    with mock.patch.dict(os.environ, STRATA_BRIDGE_STRATA=sys.executable, STRATA_BRIDGE_ENGINE=sys.executable):
      with mock.patch("sys.stdout", new_callable=io.StringIO) as output:
        self.assertEqual(self.bridge.main(["status", "--json"]), 0)
    status = json.loads(output.getvalue())
    self.assertTrue(status["strata"])
    self.assertTrue(status["engine"])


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

  def test_loopback_readiness_ignores_proxy_environment(self):
    bridge = load_bridge()
    port, key = self.serve(True)
    with mock.patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:1", "no_proxy": ""}):
      self.assertEqual(bridge.check_server(RID, port, key), (None, ""))

  def test_open_server_is_refused(self):
    bridge = load_bridge()
    port, key = self.serve(False)
    state, why = bridge.check_server(RID, port, key)
    self.assertEqual(state, "fatal")
    self.assertIn("doesn't enforce its key", why)

  def test_nothing_listening_means_wait(self):
    bridge = load_bridge()
    self.assertEqual(bridge.check_server(RID, free_port(), "k" * 32)[0], "wait")


if __name__ == "__main__":
  unittest.main()
