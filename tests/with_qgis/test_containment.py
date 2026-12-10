"""
A node inside a polygon must get the layer value however many polygon
bounding boxes overlap at that node.
"""
import numpy as np
import pytest
from qgis.core import QgsGeometry

from scope.processing.custom_grid import _LayerIndex


class _NoProgress:
    batch_size = 50000

    def advance(self, n):
        pass


def strip(offset):
    """Thin diagonal strip whose bounding box contains (0, 0) but not the strip itself."""
    o, w = offset, 0.05
    return QgsGeometry.fromWkt(
        f"POLYGON((-10 {-10 + o + w}, 10 {10 + o + w}, 10 {10 + o}, -10 {-10 + o}, -10 {-10 + o + w}))")


SQUARE = "POLYGON((-0.5 -0.5, 0.5 -0.5, 0.5 0.5, -0.5 0.5, -0.5 -0.5))"


@pytest.mark.parametrize("n_strips", [0, 9, 10, 25, 100])
@pytest.mark.parametrize("square_first", [True, False])
def test_containing_polygon_found_among_many_overlaps(n_strips, square_first):
    geoms = [strip(1 + 0.1 * k) for k in range(n_strips)]
    square = QgsGeometry.fromWkt(SQUARE)
    geoms = [square] + geoms if square_first else geoms + [square]
    layer = _LayerIndex("test", 7.0, geoms, log_func=lambda *_: None)

    XA = np.array([[0.0, 3.0]])  # (0, 0) is in the square, (3, 0) in nothing
    YA = np.array([[0.0, 0.0]])
    block = np.zeros_like(XA)
    layer.assign(XA, YA, block, _NoProgress())
    np.testing.assert_array_equal(block, [[7.0, 0.0]])
    assert layer.nodes_updated == 1


def test_many_containing_polygons_count_once():
    geoms = [QgsGeometry.fromWkt(SQUARE) for _ in range(30)]
    layer = _LayerIndex("test", 2.0, geoms, log_func=lambda *_: None)
    block = np.zeros((1, 1))
    layer.assign(np.zeros((1, 1)), np.zeros((1, 1)), block, _NoProgress())
    assert block[0, 0] == 2.0 and layer.nodes_updated == 1
