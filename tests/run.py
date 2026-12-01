"""Тесты аддона idtech_bridge.

    python tests/run.py                       — модульные (без Blender; нужен numpy)
    blender -b --factory-startup --python-exit-code 1 --python tests/run.py   — модульные + в Blender

Код выхода 0 — всё прошло. test.bat делает оба запуска.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import helpers  # noqa: E402


def main():
    in_blender = helpers.have_bpy()          # до загрузки тестов: test_i18n без Blender ставит заглушку bpy
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    suite.addTests(loader.discover(os.path.join(HERE, "unit"), top_level_dir=HERE))
    if in_blender:
        suite.addTests(loader.discover(os.path.join(HERE, "blender"), top_level_dir=HERE))
    else:
        print("(bpy нет — тесты в Blender пропущены)")
    verbosity = 2 if "-v" in sys.argv else 1
    result = unittest.TextTestRunner(verbosity=verbosity).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
