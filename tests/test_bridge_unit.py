"""Unit tests for strata-bridge that need only Python: no engine, no Strata, no GPU, no systemd.

They run anywhere, so CI runs them. The tests that need the real omarchy-local-ai engine are in
test_bridge_engine.py and are skipped (with the reason) where it is not installed.
Whole-command scenarios against a stand-in engine are in test_bridge_scenarios.py.

Run:  python3 -m unittest discover -s tests -v
"""

import http.server
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import support
from support import BIG, BRIDGE, RID, InProcessBridge, digest, free_port, load_bridge

# What `omarchy models profile` prints for one NVIDIA card, kept here so a manifest can be built without a GPU.
PROFILE = {
  "platform": "x86", "ram_gib": 32.0, "ram_class": 32,
  "gpus": [{"vendor": "nvidia", "family": "nvidia-rtx4050-laptop", "render_node": "", "vram_gib": 6.0, "gtt_gib": 0,
            "unified": False, "memory_gib": 6.0, "max_memory_gib": 6.0, "vram_class": 8, "compute_cap": "8.9",
            "nvidia_index": "0", "nvidia_uuid": "GPU-00000000-0000-0000-0000-000000000000", "sysfs": ""}],
}


class RequireGPU(unittest.TestCase):
  def setUp(self):
    self.argv = ["omarchy-local-ai", "profile"]
    state = mock.patch.multiple(support, ENGINE=self.argv[0], _gpu=[])
    runner = mock.patch.object(support.subprocess, "run")
    state.start()
    self.addCleanup(state.stop)
    self.run_profile = runner.start()
    self.addCleanup(runner.stop)

  def test_missing_engine_skips_without_probing(self):
    with mock.patch.object(support, "ENGINE", None), self.assertRaises(unittest.SkipTest):
      support.require_gpu()
    self.run_profile.assert_not_called()

  def test_failed_probe_is_visible_and_retried(self):
    self.run_profile.return_value = subprocess.CompletedProcess(self.argv, 1, '{"gpus":[]}', "probe failed")
    with self.assertRaisesRegex(RuntimeError, "status 1: probe failed"):
      support.require_gpu()
    self.run_profile.side_effect = subprocess.TimeoutExpired(self.argv, 60)
    with self.assertRaises(subprocess.TimeoutExpired):
      support.require_gpu()
    self.run_profile.side_effect = None
    self.run_profile.return_value = subprocess.CompletedProcess(self.argv, 0, "not JSON")
    with self.assertRaises(json.JSONDecodeError):
      support.require_gpu()
    for stdout in ("[]", "{}", '{"gpus":{}}', '{"gpus":[null]}', '{"gpus":[{}]}', '{"gpus":[{"family":true}]}'):
      self.run_profile.return_value = subprocess.CompletedProcess(self.argv, 0, stdout)
      with self.subTest(stdout=stdout), self.assertRaisesRegex(ValueError, "omarchy-local-ai profile"):
        support.require_gpu()
    self.run_profile.reset_mock()
    self.run_profile.return_value = subprocess.CompletedProcess(self.argv, 0, json.dumps(PROFILE))
    support.require_gpu()
    support.require_gpu()
    self.run_profile.assert_called_once()

  def test_successful_probe_without_gpu_skips_and_is_cached(self):
    self.run_profile.return_value = subprocess.CompletedProcess(self.argv, 0, '{"gpus":[]}')
    for _ in range(2):
      with self.assertRaisesRegex(unittest.SkipTest, "no supported GPU"):
        support.require_gpu()
    self.run_profile.assert_called_once()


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

  def test_invalid_ports_block_engine_status_without_changing_the_table(self):
    bridge = self.bridge
    manifest = Path(bridge.manifest_path(RID))
    ports = Path(bridge.ports_path())
    for original in (b'{"other-model": 19000, "broken-model": "invalid"}\n',
                     b'{"other-model": 19000, "broken-model": "\xff"}\n'):
      with self.subTest(original=original):
        ports.write_bytes(original)
        with mock.patch.object(bridge, "run_engine") as engine:
          with self.assertRaisesRegex(bridge.BridgeError, "ports.json"):
            bridge.install_manifest(RID, self.manifest())
          engine.assert_not_called()
        self.assertFalse(manifest.exists())
        self.assertEqual(ports.read_bytes(), original)


class EngineCompatibility(InProcessBridge):
  def setUp(self):
    super().setUp()
    bridge = self.bridge
    entry = {"source": self.sbx.source, "installed": True}
    bridge.save_registry({"models": {RID: entry}})
    self.manifest = Path(bridge.manifest_path(RID))
    self.manifest.parent.mkdir()
    config = bridge.load_run_config(entry["source"])
    self.manifest.write_text(json.dumps(bridge.build_manifest(RID, entry, config, PROFILE)))
    bridge.write_unit(RID)
    self.unit = Path(bridge.unit_path(RID))

  def cli(self, exit_code, *args):
    with mock.patch("sys.stdout", new_callable=io.StringIO) as output:
      self.assertEqual(self.bridge.main(args), exit_code)
    return json.loads(output.getvalue())

  def test_unchanged_sync_checks_engine_and_status_reports_failure_until_success(self):
    bridge = self.bridge
    before = self.manifest.read_bytes(), self.unit.read_bytes()
    failures = [
      (subprocess.CompletedProcess([], 1, "", "status rejected"), "status rejected"),
      (subprocess.CompletedProcess([], 0, "invalid json", ""), "isn't a status"),
      (subprocess.CompletedProcess([], 0, '{"models":[]}', ""), "isn't a status"),
      (subprocess.CompletedProcess([], 0, '{"models":{}}', ""), "as a text model"),
      (subprocess.CompletedProcess([], 0, json.dumps({"models": {RID: {"recipe": RID, "kind": "image"}}}), ""), "as a text model"),
      (bridge.BridgeError("omarchy-local-ai status didn't answer in 15s"), "didn't answer"),
      (FileNotFoundError("missing engine"), "missing engine"),
    ]
    for result, detail in failures:
      with self.subTest(detail=detail):
        with mock.patch.object(bridge, "machine_profile", return_value=PROFILE), mock.patch.object(bridge, "run_engine", side_effect=[result]) as engine:
          report = self.cli(1, "sync", "--json")
          engine.assert_called_once_with("status", "--json", timeout=15)
        self.assertFalse(report["ok"])
        self.assertEqual(report["models"], [RID])
        self.assertEqual(report["changed"], [])
        problem, = report["errors"]
        self.assertIn("Cannot confirm compatibility", problem)
        self.assertIn(detail, problem)
        status = self.cli(0, "status", "--json")
        self.assertTrue(status["engine_check_failed"])
        self.assertIn(problem, status["problems"])
        self.assertEqual((self.manifest.read_bytes(), self.unit.read_bytes()), before)

    good = subprocess.CompletedProcess([], 0, json.dumps({"models": {RID: {"recipe": RID, "kind": "text"}}}), "")
    with mock.patch.object(bridge, "machine_profile", return_value=PROFILE):
      with mock.patch.object(bridge, "run_engine", return_value=good) as engine:
        report = self.cli(0, "sync", "--json")
        engine.assert_called_once_with("status", "--json", timeout=15)
    self.assertEqual(report["changed"], [])
    self.assertFalse(self.cli(0, "status", "--json")["engine_check_failed"])
    self.assertEqual((self.manifest.read_bytes(), self.unit.read_bytes()), before)

  def register_second_model(self):
    bridge = self.bridge
    registry = bridge.load_registry()
    entry = {"source": self.sbx.big_source, "installed": True}
    registry["models"][BIG] = entry
    config = bridge.load_run_config(entry["source"])
    Path(bridge.manifest_path(BIG)).write_text(json.dumps(bridge.build_manifest(BIG, entry, config, PROFILE)))
    bridge.write_unit(BIG)
    bridge.save_registry(registry)

  def test_a_missing_or_invalid_port_skips_extra_status_for_all_registered_models(self):
    bridge = self.bridge
    self.register_second_model()
    ports = Path(bridge.ports_path())
    Path(self.sbx.sd, bridge.unit_name(RID) + ".json").write_text('{"active":"active","sub":"running","pid":null}')
    for table in ({BIG: self.sbx.ports[BIG]}, {BIG: self.sbx.ports[BIG], RID: 65536}):
      with self.subTest(ports=table):
        before = json.dumps(table).encode()
        ports.write_bytes(before)
        with mock.patch.object(bridge, "machine_profile", return_value=PROFILE), mock.patch.object(bridge, "run_engine") as engine:
          report = self.cli(1, "sync", "--json")
          engine.assert_not_called()
        self.assertEqual(report["errors"], [f"{RID}: the engine hasn't given it a port"])
        self.assertEqual(ports.read_bytes(), before)
        status = self.cli(0, "status", "--json")
        self.assertFalse(status["engine_check_failed"])
        self.assertEqual(status["models"][0]["unit"], "active")

  def test_manifest_readback_failure_allows_later_repair_before_extra_status(self):
    bridge = self.bridge
    self.register_second_model()
    registry = bridge.load_registry()
    registry["models"][RID]["name"] = "Updated name"
    bridge.save_registry(registry)
    later_unit = Path(bridge.unit_path(BIG))
    bridge.remove_unit(BIG)
    error = bridge.EngineCompatibilityError("readback failed")

    def engine(*args, timeout):
      self.assertTrue(later_unit.is_file())
      rows = {rid: {"recipe": rid, "kind": "text"} for rid in (RID, BIG)}
      return subprocess.CompletedProcess([], 0, json.dumps({"models": rows}), "")

    with mock.patch.object(bridge, "machine_profile", return_value=PROFILE), \
         mock.patch.object(bridge, "install_manifest", side_effect=error) as install, \
         mock.patch.object(bridge, "run_engine", side_effect=engine) as run_engine:
      report = self.cli(1, "sync", "--json")
    self.assertEqual(install.call_args.args[0], RID)
    self.assertEqual([call.args for call in run_engine.call_args_list], [("status", "--json"), ("status", "--write")])
    self.assertEqual(report["errors"], [f"{RID}: {error}"])
    self.assertEqual(report["changed"], [f"{BIG}: unit synchronized"])
    self.assertTrue(self.cli(0, "status", "--json")["engine_check_failed"])

  def test_missing_port_skips_final_status_write_after_another_unit_is_repaired(self):
    bridge = self.bridge
    self.register_second_model()
    bridge.remove_unit(BIG)
    ports = Path(bridge.ports_path())
    before = json.dumps({BIG: self.sbx.ports[BIG]}).encode()
    ports.write_bytes(before)
    with mock.patch.object(bridge, "machine_profile", return_value=PROFILE), mock.patch.object(bridge, "run_engine") as engine:
      report = self.cli(1, "sync", "--json")
    engine.assert_not_called()
    self.assertEqual(report["changed"], [f"{BIG}: unit synchronized"])
    self.assertEqual(report["errors"], [f"{RID}: the engine hasn't given it a port"])
    self.assertTrue(Path(bridge.unit_path(BIG)).is_file())
    self.assertEqual(ports.read_bytes(), before)

  def test_failed_engine_lock_skips_final_status_write(self):
    bridge = self.bridge
    self.register_second_model()
    bridge.remove_unit(BIG)
    ports = Path(bridge.ports_path())
    before = json.dumps({BIG: self.sbx.ports[BIG]}).encode()
    ports.write_bytes(before)
    with mock.patch.object(bridge, "machine_profile", return_value=PROFILE), \
         mock.patch.object(bridge, "engine_lock", side_effect=bridge.BridgeError("engine lock is busy")), \
         mock.patch.object(bridge, "run_engine") as engine:
      report = self.cli(1, "sync", "--json")
    engine.assert_not_called()
    self.assertEqual(report["changed"], [f"{BIG}: unit synchronized"])
    self.assertIn("engine lock is busy", report["errors"])
    self.assertEqual(ports.read_bytes(), before)

  def test_forget_clears_saved_warning_while_another_model_remains(self):
    bridge = self.bridge
    self.register_second_model()
    registry = bridge.load_registry()
    registry["engine_compatibility_problem"] = {"message": f"the engine doesn't list {RID} as a text model", "rid": RID}
    bridge.save_registry(registry)
    self.assertTrue(self.cli(0, "status", "--json")["engine_check_failed"])
    with mock.patch.object(bridge, "run_engine"):
      self.assertEqual(bridge.main(["forget", RID]), 0)
    status = self.cli(0, "status", "--json")
    self.assertEqual([row["id"] for row in status["models"]], [BIG])
    self.assertFalse(status["engine_check_failed"])
    self.assertEqual(status["problems"], [])

  def test_forget_keeps_another_models_warning(self):
    bridge = self.bridge
    self.register_second_model()
    rows = {BIG: {"recipe": BIG, "kind": "text"}}
    result = subprocess.CompletedProcess([], 0, json.dumps({"models": rows}), "")
    with mock.patch.object(bridge, "machine_profile", return_value=PROFILE), mock.patch.object(bridge, "run_engine", return_value=result):
      report = self.cli(1, "sync", "--json")
      self.assertEqual(bridge.main(["forget", BIG]), 0)
    status = self.cli(0, "status", "--json")
    self.assertEqual([row["id"] for row in status["models"]], [RID])
    self.assertTrue(status["engine_check_failed"])
    self.assertEqual(status["problems"], report["errors"])

  def run_with_final_status_write(self, args, outcome):
    """`args` with an engine whose last call, `status --write`, ends as `outcome` says: (exit code, stdout, stderr, timeouts it was given)."""
    bridge = self.bridge
    writes = []

    def engine(*call, timeout):
      if call == ("status", "--write"):
        writes.append(timeout)
        if isinstance(outcome, Exception):
          raise outcome
        return outcome
      return subprocess.CompletedProcess([], 0, json.dumps({"models": {RID: {"recipe": RID, "kind": "text"}}}), "")

    with mock.patch.object(bridge, "machine_profile", return_value=PROFILE), mock.patch.object(bridge, "run_engine", side_effect=engine):
      with mock.patch("sys.stdout", new_callable=io.StringIO) as out, mock.patch("sys.stderr", new_callable=io.StringIO) as err:
        code = bridge.main(args)
    return code, out.getvalue(), err.getvalue(), writes

  # Recorded as they are, not as they should be: a failed write is ignored, and one that times out ends the
  # command with an error although everything it was asked to do is done and saved (see the pull request).
  WRITE_FAILS = subprocess.CompletedProcess([], 1, "", "write failed")

  def timed_out(self):
    return self.bridge.BridgeError("omarchy-local-ai status didn't answer in 120s")

  def test_sync_ignores_a_failing_final_status_write(self):
    self.bridge.remove_unit(RID)
    code, out, err, writes = self.run_with_final_status_write(["sync", "--json"], self.WRITE_FAILS)
    self.assertEqual((code, err, writes), (0, "", [120]))
    self.assertEqual(json.loads(out)["changed"], [f"{RID}: unit synchronized"])

  def test_sync_that_cannot_wait_for_the_final_status_write_prints_no_report(self):
    self.bridge.remove_unit(RID)
    code, out, err, writes = self.run_with_final_status_write(["sync", "--json"], self.timed_out())
    self.assertEqual((code, out, writes), (1, "", [120]))
    self.assertEqual(err, "Error: omarchy-local-ai status didn't answer in 120s\n")
    self.assertTrue(self.unit.is_file(), "the unit was written before the engine was asked")

  def test_forget_ignores_a_failing_final_status_write(self):
    code, out, err, writes = self.run_with_final_status_write(["forget", RID], self.WRITE_FAILS)
    self.assertEqual((code, err, writes), (0, "", [120]))
    self.assertFalse(self.unit.exists() or self.manifest.exists())
    self.assertEqual(self.bridge.load_registry()["models"], {})

  def test_forget_that_cannot_wait_for_the_final_status_write_has_removed_the_model_all_the_same(self):
    code, out, err, writes = self.run_with_final_status_write(["forget", RID], self.timed_out())
    self.assertEqual((code, writes), (1, [120]))
    self.assertIn("didn't answer in 120s", err)
    self.assertFalse(self.unit.exists() or self.manifest.exists())
    self.assertEqual(self.bridge.load_registry()["models"], {})

  def test_uninstall_ignores_a_failing_final_status_write(self):
    code, out, err, writes = self.run_with_final_status_write(["uninstall", "--yes"], self.WRITE_FAILS)
    self.assertEqual((code, err, writes), (0, "", [120]))
    self.assertIn("Uninstalled.", out)
    self.assertFalse(self.unit.exists() or self.manifest.exists() or Path(self.bridge.registry_path()).exists())

  def test_uninstall_that_cannot_wait_for_the_final_status_write_has_removed_everything_without_saying_so(self):
    code, out, err, writes = self.run_with_final_status_write(["uninstall", "--yes"], self.timed_out())
    self.assertEqual((code, writes), (1, [120]))
    self.assertIn("didn't answer in 120s", err)
    self.assertNotIn("Uninstalled.", out)
    self.assertFalse(self.unit.exists() or self.manifest.exists() or Path(self.bridge.registry_path()).exists())

  def test_dry_run_does_not_call_engine_status(self):
    bridge = self.bridge
    with mock.patch.object(bridge, "machine_profile", return_value=PROFILE), mock.patch.object(bridge, "run_engine") as engine:
      self.assertEqual(self.cli(0, "sync", "--json", "--dry-run")["changed"], [])
      engine.assert_not_called()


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

  def test_deletion_reload_failure_reloads_the_restored_unit(self):
    bridge = self.bridge
    bridge.write_unit(RID)
    path = Path(bridge.unit_path(RID))
    reload_saw_file = []

    def reload():
      reload_saw_file.append(path.exists())
      if not reload_saw_file[-1]:
        raise bridge.BridgeError("lost reply after reload")

    with mock.patch.object(bridge, "reload_units", side_effect=reload):
      with self.assertRaisesRegex(bridge.BridgeError, "lost reply"):
        bridge.remove_unit(RID)
    self.assertEqual(reload_saw_file, [False, True])
    self.assertEqual(path.read_text(), bridge.render_unit(RID))

  def test_matching_file_reloads_a_stale_or_missing_definition(self):
    bridge = self.bridge
    bridge.write_unit(RID)
    for load_state, need_reload, expected in (
        ("loaded", "no", False), ("loaded", "yes", True), ("not-found", "no", True)):
      with self.subTest(load_state=load_state, need_reload=need_reload):
        def systemctl(command, *args):
          if command == "show":
            self.assertIn("--property=LoadState", args)
            self.assertIn("--property=NeedDaemonReload", args)
            return subprocess.CompletedProcess([], 0, f"LoadState={load_state}\nNeedDaemonReload={need_reload}\n")
          return subprocess.CompletedProcess([], 0)

        with mock.patch.object(bridge, "systemctl", side_effect=systemctl) as ctl:
          self.assertEqual(bridge.write_unit(RID), expected)
          self.assertEqual([call.args[0] for call in ctl.call_args_list],
                           ["show", "daemon-reload"] if expected else ["show"])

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


class RunCommand(InProcessBridge):
  """`run` is what the unit executes: its Strata command line comes from the registry, never from the environment."""

  def fake_strata(self, name="strata"):
    path = Path(self.sbx.home, name)
    record = Path(self.sbx.home, f"{name}.argv")
    path.write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$@" > {shlex.quote(str(record))}\n')
    path.chmod(0o755)
    return path, record

  def test_the_serve_command_line_ignores_the_environment(self):
    bridge = self.bridge
    bridge.save_registry({"models": {RID: {"source": self.sbx.source}}})
    manifest = Path(bridge.manifest_path(RID))
    manifest.parent.mkdir()
    manifest.write_text("{}")
    strata, record = self.fake_strata()
    self.sbx.env.update(STRATA_BRIDGE_STRATA=str(strata), STRATA_BRIDGE_SERVE_EXTRA="--host 0.0.0.0 --api-key none")
    result = self.sbx.bridge("run", RID)
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(record.read_text().split(), ["serve", "--profile", bridge.derived_config_path(RID), "--host", "127.0.0.1",
                                                  "--port", str(self.sbx.ports[RID])])

  def test_the_test_sandbox_adds_the_mock_engine_to_serve_only(self):
    real, record = self.fake_strata("real-strata")
    with mock.patch.object(support, "REAL_STRATA", str(real)):
      wrapper = self.sbx.mock_engine_strata()
    for args in (["serve", "--port", "1"], ["launch", "--list-presets"]):
      subprocess.run([wrapper, *args], check=True)
      self.assertEqual(record.read_text().split(), args + (["--engine", "mock"] if args[0] == "serve" else []))


class PostUpdateHook(InProcessBridge):
  """The hook runs inside `omarchy update`: whatever happens to the helper, it must return 0, and quickly."""

  def install_from_a_copy(self, root="plugin"):
    helper = Path(self.sbx.home, root, "bin", "strata-bridge")
    helper.parent.mkdir(parents=True)
    shutil.copy(BRIDGE, helper)
    result = self.sbx.run([helper, "install-hook"])
    self.assertEqual(result.returncode, 0, result.stderr)
    return helper, self.bridge.hook_path()

  def run_hook(self, hook, **kwargs):
    started = time.monotonic()
    result = self.sbx.run(["bash", hook], **kwargs)
    return result, time.monotonic() - started

  def test_hook_returns_zero_whatever_became_of_the_helper(self):
    helper, hook = self.install_from_a_copy()
    self.sbx.env.update(STRATA_BRIDGE_STRATA=str(Path(self.sbx.home, "no-strata")), STRATA_BRIDGE_ENGINE=str(Path(self.sbx.home, "no-engine")))
    Path(self.bridge.registry_path()).write_text("{")  # a sync that fails
    cases = {
      "sync fails": None,
      "helper exits 1": "#!/bin/sh\nexit 1\n",
      "helper is no program": "not a program\n",
      "helper is not executable": False,
      "helper is gone": True,
    }
    for name, change in cases.items():
      with self.subTest(name):
        if change is True:
          helper.unlink()
        elif change is False:
          helper.write_text("#!/bin/sh\nexit 0\n")
          helper.chmod(0o644)
        elif change:
          helper.write_text(change)
          helper.chmod(0o755)
        result, _ = self.run_hook(hook)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
    self.assertFalse(helper.exists())

  def test_hook_survives_a_path_with_neither_timeout_nor_python(self):
    _, hook = self.install_from_a_copy()
    self.sbx.env["PATH"] = str(Path(self.sbx.home, "empty"))
    Path(self.sbx.env["PATH"]).mkdir()
    self.assertEqual(self.sbx.run(["/bin/bash", hook]).returncode, 0)

  def test_hook_stops_waiting_for_a_helper_that_hangs_or_ignores_sigterm(self):
    helper, hook = self.install_from_a_copy()
    text = Path(hook).read_text()
    command = f"timeout --foreground -k 5 {self.bridge.HOOK_TIMEOUT} "
    self.assertIn(command, text)
    Path(hook).write_text(text.replace(command, "timeout --foreground -k 1 1 "))  # not a minute in a test
    started = Path(self.sbx.home, "started")
    for name, script in (("hangs", "exec sleep 300"), ("ignores SIGTERM", "trap '' TERM; exec sleep 300")):
      with self.subTest(name):
        started.unlink(missing_ok=True)
        helper.write_text(f"#!/bin/bash\n: > {shlex.quote(str(started))}\n{script}\n")
        result, seconds = self.run_hook(hook, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(started.exists(), "the helper was started, so the time it was given ran out")
        self.assertLess(seconds, 10)

  def test_hook_runs_a_quiet_sync_through_a_path_with_spaces(self):
    helper, hook = self.install_from_a_copy("a plugin dir")
    self.assertIn("a plugin dir", Path(hook).read_text())
    calls = Path(self.sbx.home, "calls")
    helper.write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$@" > {shlex.quote(str(calls))}\n')
    result, _ = self.run_hook(hook)
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(calls.read_text().split(), ["sync", "--quiet"])


class StaleHook(InProcessBridge):
  """`sync` replaces a hook of this bridge that is out of date, and only that."""

  OLD = ("#!/bin/bash\n" + "# strata-bridge: after an Omarchy update, check that the Strata models are still registered\n"
         "# the way the engine expects. Removed by `strata-bridge uninstall` or `strata-bridge remove-hook`.\n"
         "exec '{helper}' sync --quiet\n")

  def put(self, text):
    path = Path(self.bridge.hook_path())
    path.parent.mkdir(parents=True)
    path.write_text(text)
    path.chmod(0o755)
    return path

  def test_stale_hook_of_an_earlier_version_is_replaced_by_sync(self):
    path = self.put(self.OLD.format(helper=self.bridge.self_path()))
    report = self.bridge.sync()
    self.assertEqual(report["notes"], ["hook: brought up to date"])
    self.assertEqual(path.read_text(), self.bridge.hook_text())
    self.assertIn("timeout --foreground", path.read_text())
    self.assertTrue(os.access(path, os.X_OK))
    self.assertEqual(self.bridge.sync()["notes"], [], "and once is enough")

  def test_stale_hook_is_only_reported_by_a_dry_run(self):
    text = self.OLD.format(helper=self.bridge.self_path())
    path = self.put(text)
    self.assertEqual(self.bridge.sync(dry_run=True)["notes"], ["hook: brought up to date"])
    self.assertEqual(path.read_text(), text)

  def test_stale_hook_that_is_not_ours_is_left_alone(self):
    for text in ("#!/bin/bash\necho strata-bridge sync\n", "#!/bin/bash\n# someone else's\nexec strata-bridge sync\n"):
      with self.subTest(text=text):
        path = Path(self.bridge.hook_path())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.assertEqual(self.bridge.sync()["notes"], [])
        self.assertEqual(path.read_text(), text)

  def test_stale_hook_is_not_made_where_none_was_installed(self):
    self.assertEqual(self.bridge.sync()["notes"], [])
    self.assertFalse(Path(self.bridge.hook_path()).exists())
    self.assertEqual(self.bridge.main(["install-hook"]), 0)
    self.assertEqual(self.bridge.main(["remove-hook"]), 0)
    self.bridge.sync()
    self.assertFalse(Path(self.bridge.hook_path()).exists())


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

  def test_cleanup_retries_unshare_after_the_engine_has_removed_the_share_id(self):
    bridge = self.bridge
    shares = Path(bridge.shares_path())
    shares.parent.mkdir(parents=True)
    for command in (["forget", RID], ["uninstall", "--yes"]):
      with self.subTest(command=command):
        self.register()
        self.assertTrue(bridge.write_unit(RID))
        unit = Path(bridge.unit_path(RID))
        shares.write_text(json.dumps({"recipes": [RID, "other"]}))
        attempts = []

        def engine(*args, timeout):
          if args == ("share", RID, "--off"):
            self.assertTrue(bridge.load_registry()["models"][RID]["unshare_pending"])
            attempts.append(args)
            shares.write_text(json.dumps({"recipes": ["other"]}))
            if len(attempts) == 1:
              return subprocess.CompletedProcess([], 1)
            if len(attempts) == 2:
              raise subprocess.TimeoutExpired(["omarchy-local-ai", *args], timeout)
          return subprocess.CompletedProcess([], 0)

        with mock.patch.object(bridge, "run_engine", side_effect=engine):
          for _ in range(2):
            self.assertEqual(bridge.main(command), 1)
            self.assertTrue(unit.exists())
            self.assertNotIn(RID, bridge.shared_ids())
          self.assertEqual(bridge.main(command), 0)
        self.assertEqual(len(attempts), 3)
        self.assertFalse(unit.exists())
        self.assertNotIn(RID, bridge.load_registry()["models"])

  def test_cleanup_after_successful_unshare_can_retry_offline(self):
    bridge = self.bridge
    shares = Path(bridge.shares_path())
    shares.parent.mkdir(parents=True)
    for command in (["forget", RID], ["uninstall", "--yes"]):
      with self.subTest(command=command):
        self.register()
        bridge.write_unit(RID)
        unit = Path(bridge.unit_path(RID))
        shares.write_text(json.dumps({"recipes": [RID]}))
        offline = False

        def engine(*args, timeout):
          if args == ("share", RID, "--off"):
            if offline:
              return subprocess.CompletedProcess([], 1)
            shares.write_text('{"recipes": []}')
          return subprocess.CompletedProcess([], 0)

        with mock.patch.object(bridge, "run_engine", side_effect=engine) as run_engine:
          with mock.patch.object(bridge, "reload_units", side_effect=[bridge.BridgeError("reload failed"), None]):
            self.assertEqual(bridge.main(command), 1)
          self.assertTrue(unit.exists())
          self.assertNotIn("unshare_pending", bridge.load_registry()["models"][RID])
          offline = True
          self.assertEqual(bridge.main(command), 0)
          self.assertEqual([call.args for call in run_engine.call_args_list],
                           [("share", RID, "--off"), ("status", "--write")])
        self.assertFalse(unit.exists())
        self.assertNotIn(RID, bridge.load_registry()["models"])

  def test_legacy_newline_id_does_not_block_other_models_and_can_be_forgotten(self):
    bridge = self.bridge
    old = RID + "\n"
    entry = {"source": self.sbx.source}
    bridge.save_registry({"models": {RID: entry, old: entry}})
    bridge.write_unit(RID)
    manifest = Path(bridge.manifest_path(old))
    manifest.parent.mkdir()
    manifest.write_text('{"strata_bridge": {}}')
    with mock.patch("sys.stdout", new_callable=io.StringIO) as output:
      self.assertEqual(bridge.main(["status", "--json"]), 0)
    self.assertEqual({row["id"] for row in json.loads(output.getvalue())["models"]}, {RID, old})
    with mock.patch.object(bridge, "machine_profile", return_value=PROFILE), mock.patch.object(bridge, "sync_one") as sync_one:
      report = bridge.sync(dry_run=True)
    self.assertTrue(report["ok"])
    self.assertEqual([call.args[0] for call in sync_one.call_args_list], [RID])
    self.assertEqual(len(report["warnings"]), 1)
    self.assertEqual(bridge.main(["add", self.sbx.source, "--id", old]), 1)
    self.assertEqual(bridge.main(["run", old]), 2)
    with mock.patch.object(bridge, "run_engine") as engine:
      self.assertEqual(bridge.main(["forget", old]), 0)
      self.assertFalse(manifest.exists())
      self.assertTrue(Path(bridge.unit_path(RID)).exists())
      self.assertIn(RID, bridge.load_registry()["models"])
      self.assertEqual(bridge.main(["forget", RID]), 0)
      self.assertTrue(all(call.args == ("status", "--write") for call in engine.call_args_list))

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


class CleanInstallDiagnostics(unittest.TestCase):
  def setUp(self):
    clean_home = tempfile.TemporaryDirectory()
    self.addCleanup(clean_home.cleanup)
    self.strata = Path(clean_home.name, "strata")
    self.env = dict(os.environ, HOME=clean_home.name, STRATA_BRIDGE_STRATA=str(self.strata),
                    STRATA_BRIDGE_ENGINE=str(Path(clean_home.name, "missing-engine")))

  def cli(self, *args):
    result = subprocess.run([sys.executable, BRIDGE, *args], env=self.env, capture_output=True, text=True, timeout=10)
    self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
    self.assertEqual(result.stderr, "")
    return result.stdout

  def test_missing_strata_is_an_install_hint_even_with_discovery_enabled(self):
    for command in ("sync", "status"):
      with self.subTest(command=command):
        self.assertIn("Install it from Strata's site", self.cli(command))
        result = json.loads(self.cli(command, "--json"))
        self.assertIs(result["strata"], False)
        self.assertEqual(result["models"], [])
    self.cli("discover", "on")
    report = json.loads(self.cli("sync", "--json"))
    self.assertIs(report["ok"], True)
    for key in ("changed", "errors", "models"):
      self.assertEqual(report[key], [])
    self.assertEqual(report["warnings"], ["Strata executable not found. Install it from Strata's site."])
    warning = f"warning: {report['warnings'][0]}\n"
    self.assertEqual(self.cli("sync", "--quiet"), warning)
    self.assertEqual(self.cli("sync"), warning)

  def test_installed_strata_with_no_models_is_a_registration_hint(self):
    self.strata.write_text("#!/bin/sh\n"
                           "[ \"$*\" = 'launch --list-presets --output json' ] || exit 1\n"
                           "printf '%s\\n' '{\"presets\":[]}'\n")
    self.strata.chmod(0o700)
    self.cli("discover", "on")
    for command in ("sync", "status"):
      with self.subTest(command=command):
        self.assertIn("Run `strata-bridge add`", self.cli(command))
        result = json.loads(self.cli(command, "--json"))
        self.assertIs(result["strata"], True)
        self.assertEqual(result["models"], [])


def serve_models(test, ids, key, enforce=True, port=0):
  """A stand-in for `strata serve`: /v1/models lists `ids`, and with `enforce` only to the key."""

  class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
      pass

    def do_GET(self):
      if enforce and self.headers.get("Authorization") != f"Bearer {key}":
        self.send_response(401)
        self.send_header("Content-Length", "0")
        self.end_headers()
        return
      body = json.dumps({"data": [{"id": model} for model in ids]}).encode()
      self.send_response(200)
      self.send_header("Content-Length", str(len(body)))
      self.end_headers()
      self.wfile.write(body)

  server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
  threading.Thread(target=server.serve_forever, daemon=True).start()
  test.addCleanup(server.server_close)
  test.addCleanup(server.shutdown)
  return server.server_port


def strata_ids(config):
  """What Strata lists in /v1/models for a run config: its model_name, then each alias."""
  return [config["model_name"], *config.get("aliases", [])]


class DerivedConfig(InProcessBridge):
  """The config the unit serves keeps the source's model_name (Strata looks up per-model settings
  by it) and answers to the bridge's id as an alias."""

  def derive(self, source=None):
    path = self.bridge.derive_config(RID, {"source": source or self.sbx.source}, self.sbx.ports[RID])
    return json.loads(Path(path).read_text())

  def source_with(self, drop=(), **fields):
    config = json.loads(Path(self.sbx.source).read_text())
    config.update(fields)
    for field in drop:
      config.pop(field)
    path = Path(self.sbx.home, "src", "variant.json")
    path.write_text(json.dumps(config))
    return str(path)

  def test_keeps_model_name_adds_the_id_and_drops_the_keys(self):
    config = self.derive()
    self.assertEqual(config["model_name"], "qwen4-test-model")
    self.assertEqual(config["aliases"], [RID])
    self.assertEqual((config["host"], config["port"], config["open_browser"]), ("127.0.0.1", self.sbx.ports[RID], False))
    self.assertNotIn("api_key", config)
    self.assertNotIn("api_keys", config)
    self.assertNotIn("aliases", json.loads(Path(self.sbx.source).read_text()), "the source run config is never edited")

  def test_the_id_is_added_once_after_the_existing_aliases(self):
    for aliases, expected in ((["qwen4", "q4"], ["qwen4", "q4", RID]), (["qwen4", RID, "q4"], ["qwen4", RID, "q4"]), ([], [RID])):
      with self.subTest(aliases=aliases):
        self.assertEqual(self.derive(self.source_with(aliases=aliases))["aliases"], expected)

  def test_wait_ready_finds_the_id_among_the_served_models(self):
    config = self.derive()
    key = self.bridge.ensure_key()
    serve_models(self, strata_ids(config), key, port=self.sbx.ports[RID])
    result = self.sbx.bridge("wait-ready", RID, "--timeout", "10", "--interval", "0.1")
    self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
    self.assertIn(f"{RID} is ready", result.stdout)


  def test_an_engine_only_config_is_served_under_the_id(self):
    # `load_run_config` accepts an exe without a model_name; the id is then the model_name itself.
    config = self.derive(self.source_with(drop=["model_name"]))
    self.assertEqual(config["model_name"], RID)
    self.assertNotIn("aliases", config)
    key = self.bridge.ensure_key()
    serve_models(self, strata_ids(config), key, port=self.sbx.ports[RID])
    result = self.sbx.bridge("wait-ready", RID, "--timeout", "10", "--interval", "0.1")
    self.assertEqual(result.returncode, 0, result.stderr + result.stdout)


class ServerCheck(unittest.TestCase):
  """The check every start runs: a server that does not enforce the key is refused."""

  def serve(self, enforce):
    key = "k" * 32
    return serve_models(self, ["qwen4-test-model", RID], key, enforce), key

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
