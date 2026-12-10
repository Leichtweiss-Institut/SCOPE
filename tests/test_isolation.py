"""
The computational modules must stay importable without QGIS.

Checked in a fresh interpreter, because other tests may load QGIS into the
test process.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CHECK = f"""
import importlib.util, sys
spec = importlib.util.spec_from_file_location(
    "scope", {str(ROOT / "__init__.py")!r}, submodule_search_locations=[{str(ROOT)!r}])
module = importlib.util.module_from_spec(spec)
sys.modules["scope"] = module
spec.loader.exec_module(module)
for name in ("scope.processing.grid.gridmath", "scope.processing.grid.threshold",
             "scope.processing.grid.stream", "scope.processing.grid.estimate",
             "scope.processing.progress"):
    importlib.import_module(name)
loaded = sorted(m for m in sys.modules if m == "qgis" or m.startswith("qgis."))
assert not loaded, loaded
"""


def test_core_modules_do_not_import_qgis():
    result = subprocess.run([sys.executable, "-c", CHECK], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
