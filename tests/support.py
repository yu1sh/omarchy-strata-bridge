"""Shared pieces of the bridge tests: what is installed here, the sandbox HOME, and why a test is skipped.

Three kinds of tests use this:
  * test_bridge_unit.py       needs only Python: it runs anywhere (CI included).
  * test_bridge_scenarios.py  needs only Python too: add and sync run end to end against a stand-in
                              engine and machine profile (tests/fakebin/fake-strata stands in for presets).
  * test_bridge_engine.py     runs the real omarchy-local-ai engine and Strata's mock engine (the Sandbox
                              hands the bridge a wrapper that adds `--engine mock` to `strata serve`);
                              whole classes are skipped, with the reason printed, when those are not installed.

To see how the suite behaves without them on a machine that has them, set
STRATA_BRIDGE_TEST_NO_ENGINE=1 and/or STRATA_BRIDGE_TEST_NO_STRATA=1 (nothing else changes).
"""

import contextlib
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import shlex
import shutil
import socket
import subprocess
import tempfile
import unittest
from typing import List


def switched_on(name):
  return os.environ.get(name, "") not in ("", "0")


HERE = os.path.dirname(os.path.abspath(__file__))
BRIDGE = os.path.join(os.path.dirname(HERE), "bin", "strata-bridge")
FAKEBIN = os.path.join(HERE, "fakebin")
REAL_PATH = os.environ.get("PATH", "")
REAL_STRATA = None if switched_on("STRATA_BRIDGE_TEST_NO_STRATA") else shutil.which("strata", path=os.path.join(os.path.expanduser("~"), ".local", "bin") + os.pathsep + REAL_PATH)
ENGINE = None if switched_on("STRATA_BRIDGE_TEST_NO_ENGINE") else shutil.which("omarchy-local-ai")
RID = "strata-qwen4-test-model"
BIG = "strata-too-big"


def free_port():
  with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    return s.getsockname()[1]


def read_file(path, mode="r"):
  with open(path, mode) as handle:
    return handle.read()


def load_json(path):
  with open(path) as handle:
    return json.load(handle)


def digest(text):
  return hashlib.sha256(text.encode()).hexdigest()


def load_bridge(path=BRIDGE):
  loader = importlib.machinery.SourceFileLoader("strata_bridge_module", path)
  spec = importlib.util.spec_from_loader("strata_bridge_module", loader)  # type: ignore[arg-type]
  assert spec is not None
  module = importlib.util.module_from_spec(spec)
  loader.exec_module(module)
  return module


class Sandbox:
  def __init__(self, home_prefix="strata-bridge-sbx-"):
    self.home = tempfile.mkdtemp(prefix=home_prefix)
    self.sd = os.path.join(self.home, ".fake-sd")
    self.env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "OMARCHY_LOCAL", "STRATA_"))}
    self.env.update(HOME=self.home, PATH=FAKEBIN + os.pathsep + REAL_PATH, FAKE_SD=self.sd,
                    STRATA_BRIDGE_STRATA=self.mock_engine_strata() if REAL_STRATA else "")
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
    with open(os.path.join(state, "ports.json"), "w") as f:
      json.dump(self.ports, f)
    self.state = state

  def mock_engine_strata(self):
    """The real Strata, except that `serve` gets `--engine mock`: no GPU, no model. The bridge itself takes
    no extra serve arguments from the environment, so the tests put them in the executable it launches."""
    path = os.path.join(self.home, ".fake-strata")
    with open(path, "w") as f:
      f.write(f'#!/bin/sh\n[ "$1" = serve ] && set -- "$@" --engine mock\nexec {shlex.quote(REAL_STRATA or "")} "$@"\n')
    os.chmod(path, 0o755)
    return path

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


def _needs(engine=False, strata=False):
  missing = []
  if engine and not ENGINE:
    missing.append("omarchy-local-ai (not on PATH, or STRATA_BRIDGE_TEST_NO_ENGINE is set)")
  if strata and not REAL_STRATA:
    missing.append("Strata (`strata` not in ~/.local/bin or on PATH, or STRATA_BRIDGE_TEST_NO_STRATA is set)")
  return unittest.skipIf(bool(missing), "skipped: needs " + " and ".join(missing))


needs_engine = _needs(engine=True)
needs_strata = _needs(strata=True)
needs_engine_and_strata = _needs(engine=True, strata=True)

_gpu: List[bool] = []


def require_gpu():
  """Skip (with the reason) when the engine sees no supported GPU: it builds manifests for a real card,
  and that is the machine's, not the tests', to provide (a container, a CI runner, a sandbox have none)."""
  if ENGINE is None:
    raise unittest.SkipTest("omarchy-local-ai not found")
  if not _gpu:
    result = subprocess.run([ENGINE, "profile"], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
      raise RuntimeError(f"`omarchy-local-ai profile` exited with status {result.returncode}: {result.stderr.strip()}")
    profile = json.loads(result.stdout)
    if not isinstance(profile, dict) or not isinstance(profile.get("gpus"), list):
      raise ValueError("`omarchy-local-ai profile` must return an object with a gpus list")
    if any(not isinstance(gpu, dict) or not isinstance(gpu.get("family"), str) for gpu in profile["gpus"]):
      raise ValueError("`omarchy-local-ai profile` must return GPU objects with string family fields")
    _gpu.append(any(gpu["family"] for gpu in profile["gpus"]))
  if not _gpu[0]:
    raise unittest.SkipTest("`omarchy models profile` finds no supported GPU here: tests that build a manifest are skipped")


class InProcessBridge(unittest.TestCase):
  """The bridge module loaded in this process, with HOME and PATH pointing into a fresh sandbox."""

  home_prefix = "strata-bridge-sbx-"

  def setUp(self):
    self.sbx = Sandbox(self.home_prefix)
    self.saved = dict(os.environ)
    os.environ.update(self.sbx.env)
    self.bridge = load_bridge()

  def tearDown(self):
    os.environ.clear()
    os.environ.update(self.saved)
    self.sbx.close()
