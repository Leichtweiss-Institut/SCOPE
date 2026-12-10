"""
Tests for the NoData filter applied to the XYZ samples.
"""
import numpy as np

from scope.processing.grid.stream import valid_samples

NODATA = -99999.0


def test_real_zero_elevations_are_kept():
    xyz = np.array([[0, 0, 0.0], [1, 0, -0.0], [2, 0, 1.5], [3, 0, NODATA]])
    kept, dropped = valid_samples(xyz, NODATA)
    np.testing.assert_array_equal(kept[:, 2], [0.0, 0.0, 1.5])
    assert dropped == 1


def test_non_finite_values_are_dropped():
    xyz = np.array([[0, 0, np.nan], [1, 0, np.inf], [2, 0, 2.0]])
    kept, dropped = valid_samples(xyz, NODATA)
    np.testing.assert_array_equal(kept, [[2, 0, 2.0]])
    assert dropped == 2


def test_single_row_input():
    kept, dropped = valid_samples(np.array([5.0, 6.0, 0.0]), NODATA)
    assert kept.shape == (1, 3) and dropped == 0
