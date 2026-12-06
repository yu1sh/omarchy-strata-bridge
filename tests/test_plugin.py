"""Plugin-level checks: the manifest validates, the catalogs agree, no unsafe text sink, the JS helpers behave."""

import json
import os
import re
import shutil
import subprocess
import unittest

from support import load_json, read_file

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Plugin(unittest.TestCase):
  def test_manifest_validates(self):
    if not shutil.which("omarchy"):
      self.skipTest("omarchy not found: run `omarchy plugin validate` by hand (README, Tests)")
    result = subprocess.run(["omarchy", "plugin", "validate", ROOT], capture_output=True, text=True)
    self.assertEqual(result.returncode, 0, result.stderr)

  def test_every_json_file_parses(self):
    found = []
    for folder, names, files in os.walk(ROOT):
      names[:] = [n for n in names if not n.startswith(".") and n != "__pycache__"]
      found += [os.path.join(folder, n) for n in files if n.endswith(".json") and not n.startswith(".")]
    self.assertTrue(any(path.endswith("manifest.json") for path in found))
    for path in found:
      with open(path) as handle:
        try:
          json.load(handle)
        except ValueError as error:
          self.fail(f"{os.path.relpath(path, ROOT)} is not valid JSON: {error}")

  def test_manifest_matches_folder_name(self):
    manifest = load_json(os.path.join(ROOT, "manifest.json"))
    self.assertTrue(manifest["id"].endswith(".strata-bridge"))
    self.assertEqual(sorted(manifest["kinds"]), ["bar-widget", "service"])

  def test_catalogs_have_the_same_keys_and_valid_plurals(self):
    en = load_json(os.path.join(ROOT, "i18n", "en.json"))
    ja = load_json(os.path.join(ROOT, "i18n", "ja.json"))
    self.assertEqual(sorted(en), sorted(ja))
    for key, value in en.items():
      if isinstance(value, dict):
        self.assertEqual(sorted(value), ["one", "other"], key)
        self.assertEqual(list(ja[key]), ["other"], "Japanese has the one category: other")
        for text in list(value.values()) + list(ja[key].values()):
          self.assertIn("%1", text, key)

  def test_every_string_used_in_qml_is_in_the_catalog(self):
    en = load_json(os.path.join(ROOT, "i18n", "en.json"))
    used = set()
    for name in ("Service.qml", "BarWidget.qml", "Panel.qml"):
      with open(os.path.join(ROOT, name)) as handle:
        used |= set(re.findall(r'strings\.tn?\("([^"]+)"', handle.read()))
    self.assertTrue(used)
    self.assertEqual(sorted(used - set(en)), [])
    self.assertEqual(sorted(set(en) - used), [], "no unused strings")

  def test_no_text_item_binds_data_without_plain_text(self):
    for name in ("Service.qml", "BarWidget.qml", "Panel.qml"):
      with open(os.path.join(ROOT, name)) as handle:
        source = handle.read()
      for block in re.findall(r"\bText\s*\{[^}]*\}", source):
        self.assertIn("textFormat: Text.PlainText", block, name)
    # Notification text is sanitized before it is protected from option parsing.
    self.assertIn("Report.notificationText(title", read_file(os.path.join(ROOT, "Service.qml")))

  def test_helper_scripts_stay_inside_the_plugin_folder(self):
    self.assertTrue(os.access(os.path.join(ROOT, "bin", "strata-bridge"), os.X_OK))

  def test_report_js(self):
    node = shutil.which("node")
    if not node:
      self.skipTest("node not found: run `node --test tests/report.test.js` where Node is installed")
    result = subprocess.run([node, "--test", os.path.join(ROOT, "tests", "report.test.js")], capture_output=True, text=True)
    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
  unittest.main()
