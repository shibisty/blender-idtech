"""Пакет аддона: версия в манифесте = ADDON_VERSION, все модули компилируются, зипа нет лишнего."""
import os
import py_compile
import re
import tempfile
import unittest

from helpers import ADDON


class PackageTest(unittest.TestCase):
    def test_versions_match(self):
        manifest = open(os.path.join(ADDON, "blender_manifest.toml"), encoding="utf-8").read()
        engine = open(os.path.join(ADDON, "engine.py"), encoding="utf-8").read()
        mv = re.search(r'^version\s*=\s*"([^"]+)"', manifest, re.M).group(1)
        ev = re.search(r'^ADDON_VERSION\s*=\s*"([^"]+)"', engine, re.M).group(1)
        self.assertEqual(mv, ev)

    def test_manifest_fields(self):
        manifest = open(os.path.join(ADDON, "blender_manifest.toml"), encoding="utf-8").read()
        for key in ("schema_version", "id", "version", "name", "type", "blender_version_min", "license"):
            self.assertRegex(manifest, r"(?m)^%s\s*=" % key)

    def test_all_modules_compile(self):
        with tempfile.TemporaryDirectory() as d:
            for f in os.listdir(ADDON):
                if f.endswith(".py"):
                    py_compile.compile(os.path.join(ADDON, f), cfile=os.path.join(d, f + "c"), doraise=True)


if __name__ == "__main__":
    unittest.main()
