"""
Tests for control cells, block averaging and the cell areas used in the area report.
"""
import numpy as np
import pytest

from scope.processing.grid.gridmath import node_coordinates, to_local_frame, uniform_axes
from scope.processing.grid.stream import (
    BlockAverager,
    NodeGrid,
    control_cell_edges,
    control_cell_widths,
    sample_spacing,
)


def raster_samples(width, height, step=1.0, z_func=None):
    """Pixel centres of a north-up raster covering [0, width] x [0, height]."""
    xs = np.arange(step / 2, width, step)
    ys = np.arange(step / 2, height, step)
    X, Y = np.meshgrid(xs, ys)
    Z = z_func(X, Y) if z_func is not None else np.zeros_like(X)
    return X.ravel(), Y.ravel(), Z.ravel()


def test_control_cell_edges_uniform_and_adaptive():
    np.testing.assert_allclose(control_cell_edges([0, 10, 20]), [-5, 5, 15, 25])
    np.testing.assert_allclose(control_cell_edges([0, 4, 6, 7]), [-2, 2, 5, 6.5, 7.5])


@pytest.mark.parametrize("axis", [np.arange(0, 101, 10.0), np.array([0, 8, 14, 18, 20, 21.5])])
def test_control_cell_widths_add_up_to_domain(axis):
    widths = control_cell_widths(axis)
    assert widths.size == axis.size
    assert widths.sum() == pytest.approx(axis[-1] - axis[0])
    assert widths[0] == pytest.approx((axis[1] - axis[0]) / 2)


def test_cell_mean_of_linear_field_equals_node_value():
    # z = x is symmetric about each interior node, so the cell mean is the node's x.
    x_axis, y_axis = uniform_axes(100, 40, 10, 10)
    lx, ly, _ = raster_samples(140, 80)
    lx, ly = lx - 20, ly - 20  # raster extends beyond the domain like the clip buffer
    z = lx
    means = BlockAverager(x_axis, y_axis, lx, ly, z)(0, len(y_axis))
    np.testing.assert_allclose(means, np.broadcast_to(x_axis, means.shape), atol=1e-12)


def test_narrow_ridge_is_kept_by_averaging_and_missed_by_point_sampling():
    # A 1 m wide, 10 m high ridge between two 10 m nodes.
    x_axis, y_axis = uniform_axes(100, 20, 10, 10)
    lx, ly, z = raster_samples(100, 20, z_func=lambda X, Y: np.where((X > 53) & (X < 54), 10.0, 0.0))
    means = BlockAverager(x_axis, y_axis, lx, ly, z, min_samples=1)(0, len(y_axis))
    # Node x=50 owns [45, 55): one 10 m pixel out of ten.
    assert means[1, 5] == pytest.approx(1.0)
    # Point values at the nodes see none of the ridge.
    assert np.all(np.interp(x_axis, lx[:100], z[:100]) == 0.0)
    # Volume in interior cells equals the ridge volume per metre of y.
    assert means[1, 1:-1].sum() * 10 == pytest.approx(10.0)


def test_cells_finer_than_raster_are_not_averaged():
    x_axis, y_axis = uniform_axes(20, 10, 0.5, 0.5)
    lx, ly, z = raster_samples(20, 10, z_func=lambda X, Y: X)
    means = BlockAverager(x_axis, y_axis, lx, ly, z)(0, len(y_axis))
    assert np.isnan(means).all()


def test_block_wise_means_match_whole_grid():
    x_axis = np.array([0, 20, 35, 45, 50, 53, 55, 57, 59])
    y_axis = np.arange(0, 41, 5.0)
    rng = np.random.default_rng(1)
    lx, ly, _ = raster_samples(60, 42, step=0.5)
    z = rng.normal(size=lx.size)
    avg = BlockAverager(x_axis, y_axis, lx, ly, z)
    whole = avg(0, len(y_axis))
    parts = np.vstack([avg(r, min(3, len(y_axis) - r)) for r in range(0, len(y_axis), 3)])
    np.testing.assert_array_equal(whole, parts)


def test_rotated_grid_round_trip():
    # Samples placed in the local frame, rotated to the world and mapped back.
    ang, ll, centre = 33.0, (500.0, 800.0), (550.0, 820.0)
    x_axis, y_axis = uniform_axes(100, 40, 10, 10)
    lx, ly, _ = raster_samples(100, 40, z_func=None)
    z = lx.copy()
    WX = np.empty_like(lx)
    WY = np.empty_like(ly)
    for k in range(lx.size):
        a, b = node_coordinates([lx[k]], [ly[k]], *ll, ang, *centre)
        WX[k], WY[k] = a[0, 0], b[0, 0]
    back_x, back_y = to_local_frame(WX, WY, ang, *centre, *ll)
    np.testing.assert_allclose(back_x, lx, atol=1e-9)
    means = BlockAverager(x_axis, y_axis, back_x, back_y, z)(0, len(y_axis))
    np.testing.assert_allclose(means[1:-1, 1:-1], np.broadcast_to(x_axis[1:-1], (3, 9)), atol=1e-9)


def test_sample_spacing():
    lx, ly, _ = raster_samples(50, 20, step=2.0)
    assert sample_spacing(np.column_stack([lx + 3.7, ly])) == pytest.approx(2.0)
    assert sample_spacing(np.array([[1.0, 2.0]])) is None


def test_cell_areas_add_up_to_domain_area():
    x_axis = np.array([0, 20, 35, 45, 50, 53, 55])
    y_axis = np.arange(0, 41, 5.0)
    grid = NodeGrid(x_axis, y_axis, 100.0, 200.0, 17.0, 120.0, 210.0)
    total = sum(grid.cell_areas(r, 4).sum() for r in range(0, len(y_axis), 4))
    assert total == pytest.approx(55 * 40)


@pytest.mark.parametrize("origin", [None, (90.0, 190.0)])
def test_outline_matches_corner_nodes(origin):
    x_axis, y_axis = uniform_axes(100, 40, 10, 10)
    grid = NodeGrid(x_axis, y_axis, 100.0, 200.0, 17.0, 120.0, 210.0, origin=origin)
    XG, YG = node_coordinates(x_axis, y_axis, 100.0, 200.0, 17.0, 120.0, 210.0)
    if origin is not None:
        XG, YG = XG - origin[0], YG - origin[1]
    expected = [(XG[0, 0], YG[0, 0]), (XG[0, -1], YG[0, -1]),
                (XG[-1, -1], YG[-1, -1]), (XG[-1, 0], YG[-1, 0])]
    np.testing.assert_allclose(grid.outline(), expected)
