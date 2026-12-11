"""Scenario tests for strata-bridge that need only Python: add and sync run end to end against a stand-in
engine and profile, so they run anywhere (no engine, no Strata, no GPU, no systemd).

Run:  python3 -m unittest discover -s tests -v
"""

import io
import json
import os
import shlex
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from support import BIG, BRIDGE, FAKEBIN, RID, InProcessBridge, free_port, load_bridge
from test_bridge_unit import PROFILE


def gpu(vendor, family, memory, unified):
  return {"vendor": vendor, "family": family, "render_node": "", "vram_gib": 0 if unified else memory, "gtt_gib": 0,
          "unified": unified, "memory_gib": memory, "max_memory_gib": memory, "sysfs": ""}


# The shapes `omarchy models profile` prints for other machines than the NVIDIA laptop of test_bridge_unit.PROFILE.
AMD_APU = dict(PROFILE, ram_gib=128.0, ram_class=128, gpus=[gpu("amd", "amd-strix-halo", 96.0, True)])
AMD_CARD = dict(PROFILE, gpus=[dict(gpu("amd", "amd-gfx1100", 24.0, False), gfx="gfx1100")])
INTEL_IGPU = dict(PROFILE, ram_gib=32.0, gpus=[gpu("intel", "intel-arc-140v", 24.0, True)])
INTEL_ARC = dict(PROFILE, gpus=[gpu("intel", "intel-arc-b580", 12.0, False)])
CPU_DEVICE = dict(PROFILE, ram_gib=16.0, ram_class=16, gpus=[gpu("cpu", "cpu", 16.0, True)])
NO_GPU = {"platform": "x86", "ram_gib": 30.79, "ram_class": 32, "gpus": []}  # what the engine prints on a machine without a supported GPU


class MockedEngine(InProcessBridge):
  """`add` and `sync` run to the end: the machine profile and the engine's `status` are stand-ins, the files are real."""

  profile = PROFILE

  def setUp(self):
    super().setUp()
    self.stub(self.bridge)

  def stub(self, module):
    for target, kwargs in (("machine_profile", {"side_effect": lambda: self.profile}), ("run_engine", {"side_effect": self.engine})):
      patch = mock.patch.object(module, target, **kwargs)
      patch.start()
      self.addCleanup(patch.stop)

  def engine(self, *args, timeout):
    ports = json.loads(Path(self.bridge.ports_path()).read_text())
    rows = {rid: {"recipe": rid, "kind": "text"} for rid in ports}
    return subprocess.CompletedProcess([], 0, json.dumps({"models": rows}), "")

  def give_ports(self, *rids):
    path = Path(self.bridge.ports_path())
    table = json.loads(path.read_text())
    table.update({rid: free_port() for rid in rids})
    path.write_text(json.dumps(table))

  def cli(self, module, *args):
    with mock.patch("sys.stdout", new_callable=io.StringIO) as out, mock.patch("sys.stderr", new_callable=io.StringIO) as err:
      code = module.main(list(args))
    return code, out.getvalue(), err.getvalue()

  def manifest(self, rid=RID):
    return json.loads(Path(self.bridge.manifest_path(rid)).read_text())

  def write_manifest(self, manifest, rid=RID):
    Path(self.bridge.manifest_path(rid)).write_text(json.dumps(manifest, indent=2))


class RelocatedHelper(MockedEngine):
  """The checkout moves (`omarchy plugin` places it by manifest id; a manual clone can go anywhere):
  what the unit and the hook say about where the helper is must follow."""

  def checkout(self, name):
    helper = Path(self.sbx.home, name, "bin", "strata-bridge")
    helper.parent.mkdir(parents=True)
    shutil.copy(BRIDGE, helper)
    return helper

  def test_relocated_helper_gets_a_unit_that_points_at_the_new_path(self):
    old = load_bridge(str(self.checkout("old checkout")))
    self.stub(old)
    self.give_ports(RID)
    self.assertEqual(self.cli(old, "add", self.sbx.source)[0], 0)
    self.assertEqual(self.cli(old, "install-hook")[0], 0)
    unit, hook = Path(old.unit_path(RID)), Path(old.hook_path())
    old_path = old.self_path()
    self.assertIn(old.systemd_quote(old_path), unit.read_text())
    self.assertIn(shlex.quote(old_path), hook.read_text())

    shutil.move(os.path.dirname(os.path.dirname(old_path)), os.path.join(self.sbx.home, "new checkout"))
    new = load_bridge(os.path.join(self.sbx.home, "new checkout", "bin", "strata-bridge"))
    self.stub(new)
    self.assertNotEqual(new.self_path(), old_path)
    report = new.sync()
    self.assertEqual(report["changed"], [f"{RID}: unit synchronized"])
    self.assertEqual(unit.read_text(), new.render_unit(RID))
    self.assertIn(new.systemd_quote(new.self_path()), unit.read_text())
    self.assertNotIn(old_path, unit.read_text())
    self.assertEqual(new.sync()["changed"], [], "and a second sync has nothing left to do")

  def test_relocated_helper_gets_a_hook_that_points_at_the_new_path_after_sync(self):
    old = load_bridge(str(self.checkout("old")))
    self.assertEqual(self.cli(old, "install-hook")[0], 0)
    hook, old_path = Path(old.hook_path()), old.self_path()
    shutil.move(os.path.dirname(os.path.dirname(old_path)), os.path.join(self.sbx.home, "new"))
    new = load_bridge(os.path.join(self.sbx.home, "new", "bin", "strata-bridge"))
    self.stub(new)
    self.assertEqual(self.sbx.run(["bash", str(hook)]).returncode, 0, "meanwhile the stale hook does nothing, and says nothing")
    report = new.sync()
    self.assertEqual((report["errors"], report["notes"]), ([], ["hook: brought up to date"]))
    self.assertEqual(hook.read_text(), new.hook_text())
    self.assertNotIn(old_path, hook.read_text())
    self.assertIn(shlex.quote(new.self_path()), hook.read_text())


class UnitRestartPolicy(InProcessBridge):
  """What systemd does when the model server dies: the numbers the threat model quotes."""

  def sections(self):
    found, section = {}, None
    for line in self.bridge.render_unit(RID).splitlines():
      if line.startswith("[") and line.endswith("]"):
        section = line[1:-1]
      elif "=" in line and not line.startswith("#"):
        found.setdefault(section, {}).setdefault(line.split("=", 1)[0], []).append(line.split("=", 1)[1])
    return found

  def test_restart_policy_is_pinned(self):
    unit = self.sections()
    self.assertEqual(unit["Service"]["Restart"], ["on-failure"])
    self.assertEqual(unit["Service"]["RestartSec"], ["10s"])
    self.assertEqual(unit["Service"]["TimeoutStopSec"], ["60"])
    self.assertEqual(unit["Unit"]["StartLimitIntervalSec"], ["10m"])
    self.assertEqual(unit["Unit"]["StartLimitBurst"], ["3"])

  def test_restart_limit_sits_in_the_section_systemd_reads_it_from(self):
    unit = self.sections()
    for key in ("StartLimitIntervalSec", "StartLimitBurst"):
      self.assertNotIn(key, unit["Service"])
    for key in ("Restart", "RestartSec", "TimeoutStopSec", "TimeoutStartSec"):
      self.assertNotIn(key, unit["Unit"])

  def test_restart_is_not_triggered_by_a_stop(self):
    # The unit ends 143/130 (SIGTERM, SIGINT) when it is stopped: success, so `on-failure` does not bring it back.
    self.assertEqual(self.sections()["Service"]["SuccessExitStatus"], ["143 130"])


class Presets(MockedEngine):
  """Strata's saved launch presets: `list` offers them, `add --preset` registers one, `discover on` registers them all."""

  PRESETS = ["alpha", "Beta Two", "gamma", "!!!"]

  def setUp(self):
    super().setUp()
    launch = Path(self.bridge.launch_dir())
    launch.mkdir(parents=True)
    # gamma has no run config on disk (never launched) and "!!!" cannot be a model id: neither is offered.
    for name, model in (("alpha", "alpha-model"), ("beta-two", "beta-model")):
      (launch / f"{name}.json").write_text(json.dumps({"model_name": model, "args": ["--max-context", "4096"]}))
    os.environ.update(STRATA_BRIDGE_STRATA=os.path.join(FAKEBIN, "fake-strata"), FAKE_STRATA_PRESETS=json.dumps(self.PRESETS))
    self.give_ports("strata-alpha", "strata-beta-two", "strata-alpha-model")

  def list_json(self):
    code, out, err = self.cli(self.bridge, "list", "--json")
    self.assertEqual((code, err), (0, ""))
    return json.loads(out)

  def test_preset_list_offers_launched_presets_that_are_not_registered(self):
    listing = self.list_json()
    self.assertEqual(listing["models"], [])
    self.assertEqual([(row["id"], row["preset"], row["registered"]) for row in listing["candidates"]],
                     [("strata-alpha", "alpha", False), ("strata-beta-two", "Beta Two", False)])
    code, out, _ = self.cli(self.bridge, "list")
    self.assertEqual(code, 0)
    self.assertIn("strata-alpha: not registered · strata-bridge add --preset alpha\n", out)
    self.assertIn("off (strata-bridge discover on)", out)

  def test_preset_add_registers_the_run_config_of_the_preset(self):
    code, out, err = self.cli(self.bridge, "add", "--preset", "alpha")
    self.assertEqual((code, err), (0, ""))
    entry = self.bridge.load_registry()["models"]["strata-alpha-model"]
    self.assertEqual((entry["preset"], entry["source"]), ("alpha", os.path.realpath(self.bridge.preset_config("alpha"))))
    manifest = self.manifest("strata-alpha-model")
    self.assertEqual(manifest["strata_bridge"], {"version": 1, "source": entry["source"], "preset": "alpha"})
    self.assertEqual((manifest["recipe"]["name"], manifest["variant"]["ctx"]), ("Alpha Model (Strata)", 4096))
    self.assertTrue(Path(self.bridge.unit_path("strata-alpha-model")).is_file())
    self.assertIn("omarchy models start strata-alpha-model", out)

  def test_preset_add_names_the_model_after_the_run_config_while_list_names_it_after_the_preset(self):
    # Recorded as it is (see the pull request): `list` offers `strata-alpha`, `add --preset alpha` registers
    # `strata-alpha-model`, so after the add the preset is still offered as a candidate.
    self.assertEqual(self.cli(self.bridge, "add", "--preset", "alpha")[0], 0)
    listing = self.list_json()
    self.assertEqual([row["id"] for row in listing["models"]], ["strata-alpha-model"])
    self.assertIn("strata-alpha", [row["id"] for row in listing["candidates"]])

  def test_preset_add_without_a_launch_refuses_and_says_how_to_make_one(self):
    code, out, err = self.cli(self.bridge, "add", "--preset", "gamma")
    self.assertEqual((code, out), (1, ""))
    self.assertIn("No run config for preset gamma", err)
    self.assertIn("strata launch --preset gamma", err)
    self.assertEqual(self.bridge.load_registry()["models"], {})

  def test_preset_discover_on_registers_every_launched_preset_at_sync_and_off_stops(self):
    self.assertEqual(self.cli(self.bridge, "discover", "on")[0], 0)
    self.assertEqual(self.bridge.sync(dry_run=True)["notes"][:1], ["strata-alpha: found Strata preset alpha"], "a dry run reports, saves nothing")
    self.assertEqual(self.bridge.load_registry()["models"], {})
    code, out, err = self.cli(self.bridge, "sync", "--json")
    self.assertEqual((code, err), (0, ""))
    report = json.loads(out)
    self.assertEqual(report["models"], ["strata-alpha", "strata-beta-two"])
    self.assertEqual(report["notes"], ["strata-alpha: found Strata preset alpha", "strata-beta-two: found Strata preset Beta Two"])
    self.assertEqual(sorted(self.bridge.load_registry()["models"]), ["strata-alpha", "strata-beta-two"])
    for rid in report["models"]:
      self.assertEqual(self.manifest(rid)["strata_bridge"]["preset"], "alpha" if rid == "strata-alpha" else "Beta Two")
      self.assertTrue(Path(self.bridge.unit_path(rid)).is_file())
    listing = self.list_json()
    self.assertEqual((listing["discover"], listing["candidates"]), (True, []))
    self.assertEqual(json.loads(self.cli(self.bridge, "sync", "--json")[1])["notes"], [], "found once, not again")

    self.assertEqual(self.cli(self.bridge, "discover", "off")[0], 0)
    (Path(self.bridge.launch_dir()) / "delta.json").write_text(json.dumps({"model_name": "delta"}))
    os.environ["FAKE_STRATA_PRESETS"] = json.dumps(self.PRESETS + ["delta"])
    self.assertEqual(json.loads(self.cli(self.bridge, "sync", "--json")[1])["models"], ["strata-alpha", "strata-beta-two"])
    self.assertEqual([row["id"] for row in self.list_json()["candidates"]], ["strata-delta"])


class ProfileFamilies(MockedEngine):
  """A manifest the engine can read for every kind of machine the engine knows, not only an NVIDIA card."""

  def test_profile_families_give_a_valid_manifest(self):
    config = self.bridge.load_run_config(self.sbx.source)
    for profile, family, peak_gpu in ((AMD_APU, "amd-strix-halo", 10.4), (AMD_CARD, "amd-gfx1100", 10.4),
                                      (INTEL_IGPU, "intel-arc-140v", 10.4), (INTEL_ARC, "intel-arc-b580", 10.2),
                                      (CPU_DEVICE, "cpu", 10.4)):
      with self.subTest(family=family):
        manifest = self.bridge.build_manifest(RID, {"source": self.sbx.source}, config, profile)
        self.bridge.validate_manifest(manifest)
        self.assertEqual((manifest["gpu"], manifest["variant"]["peak_gpu_gib"]), (family, peak_gpu))
        self.assertEqual(manifest["profile"], profile)

  def test_profile_families_are_installed_by_add(self):
    self.give_ports(RID)
    for profile in (AMD_APU, INTEL_ARC, CPU_DEVICE):
      with self.subTest(family=profile["gpus"][0]["family"]):
        self.profile = profile
        Path(self.bridge.manifest_path(RID)).unlink(missing_ok=True)
        code, _, err = self.cli(self.bridge, "add", self.sbx.source)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.manifest()["gpu"], profile["gpus"][0]["family"])

  def test_profile_families_without_any_gpu_are_refused_in_words(self):
    # The engine prints `"gpus": []` on a machine with no supported GPU, a CPU-only one included.
    self.profile = NO_GPU
    self.give_ports(RID)
    code, out, err = self.cli(self.bridge, "add", self.sbx.source)
    self.assertEqual((code, err), (1, ""))
    self.assertIn("error: No supported GPU found on this machine", out)
    self.assertFalse(Path(self.bridge.manifest_path(RID)).exists())


class HomeWithSpace(MockedEngine):
  """A HOME with a space in it: every path the bridge hands to systemd, bash or Strata must survive it."""

  home_prefix = "strata bridge sbx "

  def test_home_with_space_runs_from_add_to_uninstall(self):
    bridge, sbx = self.bridge, self.sbx
    self.assertIn(" ", sbx.home)
    helper = Path(sbx.home, "my plugin", "bin", "strata-bridge")
    helper.parent.mkdir(parents=True)
    shutil.copy(BRIDGE, helper)
    self.give_ports(RID)
    self.assertEqual(self.cli(bridge, "add", sbx.source)[0], 0)

    unit = Path(bridge.unit_path(RID)).read_text()
    lines = {line.split("=", 1)[0]: line.split("=", 1)[1] for line in unit.splitlines() if line.startswith("ExecStart=")}
    self.assertEqual(shlex.split(lines["ExecStart"]), [bridge.self_path(), "run", RID])
    self.assertTrue(all(os.path.isabs(part) or part in ("run", RID) for part in shlex.split(lines["ExecStart"])))

    # What the unit runs: Strata is handed a derived config under the spaced HOME, as one argument.
    argv = Path(sbx.home, "strata.argv")
    strata = Path(sbx.home, "fake strata")
    strata.write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$@" > {shlex.quote(str(argv))}\n')
    strata.chmod(0o755)
    sbx.env["STRATA_BRIDGE_STRATA"] = str(strata)
    self.write_manifest(self.manifest())  # `run` needs only that a manifest is there
    result = sbx.run([helper, "run", RID])
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(argv.read_text().splitlines()[:3], ["serve", "--profile", bridge.derived_config_path(RID)])
    derived = json.loads(Path(bridge.derived_config_path(RID)).read_text())
    self.assertEqual((derived["model_name"], derived["aliases"]), ("qwen4-test-model", [RID]))

    # The hook, from the checkout under the spaced HOME: it must run `sync --quiet` of that very helper.
    self.assertEqual(sbx.run([helper, "install-hook"]).returncode, 0)
    shutil.copy(helper, Path(sbx.home, "real helper"))
    calls = Path(sbx.home, "hook.calls")
    helper.write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$@" > {shlex.quote(str(calls))}\n')
    self.assertEqual(sbx.run(["bash", bridge.hook_path()]).returncode, 0)
    self.assertEqual(calls.read_text().split(), ["sync", "--quiet"])
    shutil.copy(Path(sbx.home, "real helper"), helper)
    status = json.loads(sbx.run([helper, "status", "--json"]).stdout)
    self.assertTrue(status["hook"])
    self.assertEqual([row["id"] for row in status["models"]], [RID])

    with mock.patch.object(bridge, "run_engine"):
      self.assertEqual(self.cli(bridge, "uninstall", "--yes")[0], 0)
    self.assertFalse(Path(bridge.unit_path(RID)).exists() or Path(bridge.hook_path()).exists() or Path(bridge.manifest_path(RID)).exists())


class ObservedMeasurements(MockedEngine):
  """What the engine writes into a manifest after a start (`observed`) and what it clears after the first
  authentication check (`unchecked`) survives a sync, and the measurement sizes the next admission check."""

  def setUp(self):
    super().setUp()
    self.give_ports(RID)

  def add(self, *extra):
    self.assertEqual(self.cli(self.bridge, "add", self.sbx.source, *extra)[0], 0)

  def engine_started_once(self, used, checked=True):
    manifest = self.manifest()
    manifest["observed"] = {"gpu_used_gib": used, "ram_used_gib": 1.5}
    if checked:
      manifest.pop("unchecked")
    self.write_manifest(manifest)

  def test_observed_a_new_manifest_is_unchecked_and_has_no_measurement(self):
    self.add()
    manifest = self.manifest()
    self.assertIs(manifest["unchecked"], True)
    self.assertNotIn("observed", manifest)
    self.assertEqual(manifest["variant"]["peak_gpu_gib"], 5.1)  # 85% of the 6 GiB card
    self.assertEqual(self.bridge.sync()["changed"], [])
    self.assertIs(self.manifest()["unchecked"], True, "still waiting for the engine's first start")

  def test_observed_survives_sync_and_sets_the_peak_gpu(self):
    self.add()
    self.engine_started_once(3.2)
    report = self.bridge.sync()
    self.assertEqual(report["changed"], [f"{RID}: manifest updated"])
    manifest = self.manifest()
    self.assertEqual(manifest["observed"], {"gpu_used_gib": 3.2, "ram_used_gib": 1.5})
    self.assertEqual(manifest["variant"]["peak_gpu_gib"], 3.5)  # what a start took, plus 0.3
    self.assertNotIn("unchecked", manifest, "the engine cleared it; the bridge doesn't bring it back")
    self.assertEqual(self.bridge.sync()["changed"], [], "and the next sync has nothing to change")
    self.assertEqual(self.manifest(), manifest)

  def test_observed_keeps_unchecked_while_the_first_check_has_not_run(self):
    self.add()
    self.engine_started_once(3.2, checked=False)
    self.assertEqual(self.bridge.sync()["changed"], [f"{RID}: manifest updated"])
    manifest = self.manifest()
    self.assertIs(manifest["unchecked"], True)
    self.assertEqual(manifest["observed"]["gpu_used_gib"], 3.2)

  def test_observed_is_not_used_when_the_user_gave_a_peak(self):
    self.add("--peak-gpu-gib", "2")
    self.engine_started_once(3.2)
    self.assertEqual(self.bridge.sync()["changed"], [])
    manifest = self.manifest()
    self.assertEqual(manifest["variant"]["peak_gpu_gib"], 2.0)
    self.assertEqual(manifest["observed"]["gpu_used_gib"], 3.2, "still kept for the engine")

  def test_observed_follows_later_measurements_and_never_exceeds_the_card(self):
    self.add()
    for used, expected in ((3.2, 3.5), (0.5, 5.1), (0.4, 5.1), (5.9, 6.0), (20.0, 6.0), (4.0, 4.3)):
      with self.subTest(used=used):
        self.engine_started_once(used, checked=False)
        self.bridge.sync()
        self.assertEqual(self.manifest()["variant"]["peak_gpu_gib"], expected)

  def test_observed_that_is_not_a_number_is_ignored(self):
    self.add()
    for used in (None, "3.2", -1):
      with self.subTest(used=used):
        self.engine_started_once(used, checked=False)
        self.bridge.sync()
        self.assertEqual(self.manifest()["variant"]["peak_gpu_gib"], 5.1)

  def test_observed_of_one_model_leaves_the_other_alone(self):
    self.give_ports(BIG)
    self.add()
    self.assertEqual(self.cli(self.bridge, "add", self.sbx.big_source)[0], 0)
    self.engine_started_once(3.2)
    self.bridge.sync()
    self.assertNotIn("observed", self.manifest(BIG))
    self.assertIs(self.manifest(BIG)["unchecked"], True)


if __name__ == "__main__":
  unittest.main()
