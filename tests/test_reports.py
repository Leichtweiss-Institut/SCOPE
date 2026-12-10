"""
Tests for the run-log reports: adjacent cell ratio, extrapolated nodes and
their distance.
"""
import numpy as np
import pytest

from scope.processing.grid.gridmath import uniform_axes
from scope.processing.grid.stream import FillReport, GridInterpolator, NodeGrid, max_adjacent_ratio


def test_max_adjacent_ratio():
    assert max_adjacent_ratio(np.arange(0, 50, 5.0)) == pytest.approx(1.0)
    assert max_adjacent_ratio([0, 10, 15, 17]) == pytest.approx(2.5)   # 5 -> 2
    assert max_adjacent_ratio([0, 2, 6, 7]) == pytest.approx(4.0)      # 2 -> 4 -> 1
    assert max_adjacent_ratio([0, 1]) == 1.0


def test_fill_report_counts_boundaries_over_blocks():
    filled = np.zeros((6, 5), dtype=bool)
    filled[:, 0] = True        # whole offshore column
    filled[0, 2] = True        # first row
    filled[5, 3] = True        # last row
    filled[3, 4] = True        # landward column
    whole = FillReport(filled.shape)
    whole.add(0, filled)
    parts = FillReport(filled.shape)
    for start in range(0, 6, 4):
        parts.add(start, filled[start:start + 4])
    for r in (whole, parts):
        assert (r.total, r.offshore, r.landward) == (9, 6, 1)
        # Row 0 holds (0,0) and (0,2), row 5 holds (5,0) and (5,3).
        assert r.lateral == 4


def test_interpolator_records_filled_nodes_and_distance():
    pytest.importorskip("scipy")
    # Samples cover x in [0, 10]; nodes at x = 12 and 15 lie outside.
    xs, ys = np.meshgrid(np.arange(0, 11.0), np.arange(0, 11.0))
    interp = GridInterpolator(np.column_stack([xs.ravel(), ys.ravel()]), xs.ravel())
    XG = np.array([[5.0, 12.0, 15.0]])
    YG = np.array([[5.0, 5.0, 5.0]])
    values, n = interp(XG, YG)
    assert n == 2
    np.testing.assert_array_equal(interp.last_filled, [[False, True, True]])
    np.testing.assert_allclose(values, [[5.0, 10.0, 10.0]])
    assert interp.max_fill_distance == pytest.approx(5.0)


def test_offshore_column_is_x_zero():
    # Column 0 of a block is the node row at local x = 0, the offshore boundary.
    x, y = uniform_axes(100, 40, 10, 10)
    grid = NodeGrid(x, y, 0.0, 0.0, 0.0, 0.0, 0.0)
    _, XG, _, _, _ = next(grid.blocks())
    assert np.all(XG[:, 0] == 0.0)
