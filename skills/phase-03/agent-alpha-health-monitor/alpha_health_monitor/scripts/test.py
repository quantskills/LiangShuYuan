"""Explicit unittest entrypoint; this file is not a pytest discovery wrapper."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


SCRIPT_ROOT = Path(__file__).resolve().parent
PACKAGE_ROOT = SCRIPT_ROOT.parent
WORKSPACE_ROOT = PACKAGE_ROOT.parent
for path in (WORKSPACE_ROOT, SCRIPT_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))


def main() -> int:
    source = SCRIPT_ROOT / "test_alpha_health_monitor.py"
    spec = importlib.util.spec_from_file_location("alpha_health_monitor_explicit_tests", source)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load tests: {source}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
