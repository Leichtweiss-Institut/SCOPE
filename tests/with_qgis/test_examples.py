"""
Regression test for the two example configurations in examples/.

Both runs are compared with stored reference grids, so that any change to grid
generation, bed level interpolation or parameter grid assignment shows up.
The references reproduce the example in Section 3 of the SCOPE paper.

After an intended change of the output, rewrite the references with

    SCOPE_UPDATE_REFERENCE=1 python3 -m pytest tests/with_qgis/test_examples.py
"""
import importlib.util
import os
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "tests" / "data" / "examples"
UPDATE = os.environ.get("SCOPE_UPDATE_REFERENCE") == "1"

# Expected key numbers of the paper example (Section 3).
EXPECTED = {
    "uniform": {"shape": (81, 201), "vegetated": 3357},
    "adaptive": {"shape": (81, 205), "vegetated": 8533},
}


def load_runner():
    spec = importlib.util.spec_from_file_location("run_example", ROOT / "examples" / "run_example.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def runner():
    return load_runner()


@pytest.mark.parametrize("name", ["uniform", "adaptive"])
def test_example_matches_reference(runner, name, tmp_path):
    runner.run(ROOT / "examples" / f"{name}.json", tmp_path, log=lambda msg: None)
    grids = {key: np.loadtxt(tmp_path / f"{key}.grd") for key in ("x", "y", "z", "veg")}

    assert grids["z"].shape == EXPECTED[name]["shape"]
    assert int((grids["veg"] > 0).sum()) == EXPECTED[name]["vegetated"]

    ref_file = REFERENCE / f"{name}.npz"
    if UPDATE:
        REFERENCE.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(ref_file, **grids)
        pytest.skip(f"Reference rewritten: {ref_file}")

    ref = np.load(ref_file)
    for key in ("x", "y"):
        np.testing.assert_allclose(grids[key], ref[key], rtol=0, atol=1e-5, err_msg=f"{name}: {key}.grd")
    # z.grd is written with three decimals; allow one unit in the last digit.
    np.testing.assert_allclose(grids["z"], ref["z"], rtol=0, atol=1.5e-3, err_msg=f"{name}: z.grd")
    np.testing.assert_array_equal(grids["veg"], ref["veg"], err_msg=f"{name}: veg.grd")
