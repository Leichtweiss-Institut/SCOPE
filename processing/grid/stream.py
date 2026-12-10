"""
Block-wise grid processing without QGIS.

Grid nodes are produced, interpolated and written a block of rows at a time,
so memory use depends on the block size instead of the full grid size. Every
step works node by node, so the files are identical to processing the whole
grid at once.
"""
import math

import numpy as np

from .gridmath import node_rows

# About 200 MB of working arrays per block.
NODES_PER_BLOCK = 2_000_000

# Previews keep at most this many nodes along each axis.
PREVIEW_MAX_NODES = 1000


def rows_per_block(nx, nodes_per_block=NODES_PER_BLOCK):
    """Number of grid rows that fit in one block, at least one."""
    return max(1, nodes_per_block // max(nx, 1))


class NodeGrid:
    """
    Node layout of a rotated grid, produced a block of rows at a time.

    Args:
        x_axis, y_axis: Local node positions along x and y
        ll_x, ll_y: Unrotated lower-left corner
        ang_deg: Rotation angle in degrees
        ox, oy: Rotation centre
        origin: (x, y) subtracted from the world coordinates for local
            output, or None to write world coordinates
    """

    def __init__(self, x_axis, y_axis, ll_x, ll_y, ang_deg, ox, oy, origin=None):
        self.x_axis = np.asarray(x_axis, dtype=float)
        self.y_axis = np.asarray(y_axis, dtype=float)
        self.ll_x, self.ll_y = ll_x, ll_y
        self.ang_deg = ang_deg
        self.ox, self.oy = ox, oy
        self.origin = origin

    @property
    def shape(self):
        return len(self.y_axis), len(self.x_axis)

    def blocks(self, nodes_per_block=NODES_PER_BLOCK):
        """
        Yield ``(row_start, XG, YG, XA, YA)`` for consecutive blocks of rows.

        XG, YG are world coordinates (used for interpolation); XA, YA are the
        output coordinates, shifted by ``origin`` in local mode.
        """
        ny, nx = self.shape
        step = rows_per_block(nx, nodes_per_block)
        for row_start in range(0, ny, step):
            XG, YG = node_rows(self.x_axis, self.y_axis[row_start:row_start + step],
                               self.ll_x, self.ll_y, self.ang_deg, self.ox, self.oy)
            if self.origin is None:
                XA, YA = XG, YG
            else:
                XA, YA = XG - self.origin[0], YG - self.origin[1]
            yield row_start, XG, YG, XA, YA

    def cell_areas(self, row_start, n_rows):
        """Control-cell areas of rows ``row_start`` to ``row_start + n_rows``, clipped to the domain."""
        wx = control_cell_widths(self.x_axis)
        wy = control_cell_widths(self.y_axis)[row_start:row_start + n_rows]
        return wy[:, None] * wx[None, :]

    def outline(self):
        """
        Output coordinates of the four corner nodes, counter-clockwise from
        the lower-left node, in the frame the grid files are written in.
        """
        xs = self.x_axis[[0, -1, -1, 0]]
        ys = self.y_axis[[0, 0, -1, -1]]
        X, Y = node_rows(xs, ys, self.ll_x, self.ll_y, self.ang_deg, self.ox, self.oy)
        # node_rows builds a 4×4 mesh; the corners lie on its diagonal.
        X, Y = np.diag(X), np.diag(Y)
        if self.origin is not None:
            X, Y = X - self.origin[0], Y - self.origin[1]
        return list(zip(X.tolist(), Y.tolist()))

    def spacing_summary(self):
        """
        Return (dx_min, dx_max, dy_min, dy_max) of the node spacing.

        Rotation preserves distances, so the spacing follows from the axes.
        """
        dx = np.diff(self.x_axis)
        dy = np.diff(self.y_axis)
        if dx.size == 0 or dy.size == 0:
            raise ValueError("grid needs at least two nodes along each axis")
        return float(dx.min()), float(dx.max()), float(dy.min()), float(dy.max())


class GridInterpolator:
    """
    Linear interpolation of XYZ samples, with nearest-neighbour fill outside
    their convex hull.

    Gives the same values as ``scipy.interpolate.griddata`` with
    ``method='linear'`` followed by a ``method='nearest'`` fill of the NaN
    nodes, but builds the triangulation once and can be called per block.
    Without scipy it falls back to a brute-force nearest-neighbour search.
    """

    def __init__(self, pts_xy, pts_z):
        self.pts_xy = pts_xy
        self.pts_z = pts_z
        self._nearest = None
        # Nodes filled by nearest neighbour in the last call, and the largest
        # distance from such a node to its sample over all calls.
        self.last_filled = None
        self.max_fill_distance = 0.0
        try:
            from scipy.interpolate import LinearNDInterpolator
        except ImportError:
            self.uses_scipy = False
            self._linear = None
        else:
            self.uses_scipy = True
            self._linear = LinearNDInterpolator(pts_xy, pts_z, fill_value=np.nan)

    def __call__(self, XG, YG):
        """
        Interpolate at the given node coordinates.

        Returns:
            tuple: (values with the shape of XG, number of nodes filled by
            nearest neighbour)
        """
        xi = np.column_stack([XG.ravel(), YG.ravel()])
        if not self.uses_scipy:
            self.last_filled = np.zeros(XG.shape, dtype=bool)
            return self._brute_force_nearest(xi).reshape(XG.shape), 0

        values = self._linear(xi)
        nan_mask = np.isnan(values)
        n_filled = int(np.count_nonzero(nan_mask))
        if n_filled:
            if self._nearest is None:
                from scipy.interpolate import NearestNDInterpolator
                self._nearest = NearestNDInterpolator(self.pts_xy, self.pts_z)
            # Same lookup as NearestNDInterpolator.__call__, keeping the distance.
            dist, idx = self._nearest.tree.query(xi[nan_mask])
            values[nan_mask] = self._nearest.values[idx]
            self.max_fill_distance = max(self.max_fill_distance, float(np.max(dist)))
        self.last_filled = nan_mask.reshape(XG.shape)
        return values.reshape(XG.shape), n_filled

    def _brute_force_nearest(self, xi):
        out = np.empty(len(xi))
        for k, (gx, gy) in enumerate(xi):
            dists = np.hypot(self.pts_xy[:, 0] - gx, self.pts_xy[:, 1] - gy)
            out[k] = self.pts_z[np.argmin(dists)]
        return out


class FillReport:
    """
    Where the nearest-neighbour fill happened, collected block by block.

    Column 0 is the offshore boundary (x = 0 in the model frame), the last
    column the landward boundary, and the first and last rows the lateral
    boundaries.
    """

    def __init__(self, shape):
        self.ny, self.nx = shape
        self.total = self.offshore = self.landward = self.lateral = 0

    def add(self, row_start, filled):
        """Count the filled nodes of a block whose first row is ``row_start``."""
        filled = np.asarray(filled, dtype=bool)
        self.total += int(filled.sum())
        self.offshore += int(filled[:, 0].sum())
        self.landward += int(filled[:, -1].sum())
        for local, row in ((0, 0), (len(filled) - 1, self.ny - 1)):
            if row_start + local == row:
                self.lateral += int(filled[local].sum())


def max_adjacent_ratio(axis):
    """
    Largest size ratio of two neighbouring cells along an axis, at least 1.
    Returns 1.0 when the axis has fewer than three nodes.
    """
    d = np.diff(np.asarray(axis, dtype=float))
    if d.size < 2:
        return 1.0
    r = d[1:] / d[:-1]
    return float(np.max(np.maximum(r, 1.0 / r)))


def control_cell_edges(axis):
    """
    Edges of the control cells around the nodes of one grid axis.

    Each node owns the interval halfway to its neighbours. The first and last
    nodes own half a cell on either side, so their cells extend half a
    spacing beyond the domain.
    """
    a = np.asarray(axis, dtype=float)
    if a.size < 2:
        raise ValueError("axis needs at least two nodes")
    mid = 0.5 * (a[1:] + a[:-1])
    return np.concatenate(([a[0] - 0.5 * (a[1] - a[0])], mid,
                           [a[-1] + 0.5 * (a[-1] - a[-2])]))


def control_cell_widths(axis):
    """
    Widths of the node control cells clipped to the domain [axis[0], axis[-1]].

    The widths add up to the domain length, so the cell areas of all nodes
    add up to the domain area.
    """
    edges = control_cell_edges(axis)
    edges[0], edges[-1] = axis[0], axis[-1]
    return np.diff(edges)


class BlockAverager:
    """
    Mean of the raster samples inside each node's control cell.

    Point interpolation reads the raster only next to each node, so a cell
    much coarser than the raster can miss or hit a narrow feature by chance
    (aliasing). Block averaging gives each node the mean of every sample in
    its control cell instead. Nodes with fewer than ``min_samples`` samples,
    i.e. cells not clearly coarser than the raster, return NaN so that the
    caller keeps the interpolated value.

    Args:
        x_axis, y_axis: Local node positions along x and y
        local_x, local_y: Sample positions in the same unrotated local frame
        z: Sample values
        min_samples: Fewest samples a cell needs to be averaged
    """

    def __init__(self, x_axis, y_axis, local_x, local_y, z, min_samples=4):
        self.nx, self.ny = len(x_axis), len(y_axis)
        self.min_samples = min_samples
        ix = np.searchsorted(control_cell_edges(x_axis), local_x, side="right") - 1
        iy = np.searchsorted(control_cell_edges(y_axis), local_y, side="right") - 1
        inside = (ix >= 0) & (ix < self.nx) & (iy >= 0) & (iy < self.ny)
        order = np.argsort(iy[inside], kind="stable")
        self._iy = iy[inside][order]
        self._ix = ix[inside][order]
        self._z = np.asarray(z, dtype=float)[inside][order]

    def __call__(self, row_start, n_rows):
        """
        Return the cell means of rows ``row_start`` to ``row_start + n_rows``.

        Returns:
            np.ndarray: (n_rows, nx) means, NaN where a cell has too few samples
        """
        lo, hi = np.searchsorted(self._iy, [row_start, row_start + n_rows])
        flat = (self._iy[lo:hi] - row_start) * self.nx + self._ix[lo:hi]
        size = n_rows * self.nx
        counts = np.bincount(flat, minlength=size)
        sums = np.bincount(flat, weights=self._z[lo:hi], minlength=size)
        means = np.full(size, np.nan)
        ok = counts >= self.min_samples
        means[ok] = sums[ok] / counts[ok]
        return means.reshape(n_rows, self.nx)


def sample_spacing(pts_xy):
    """
    Typical spacing of gridded samples, from the smallest step between
    distinct x positions. Returns None when it cannot be determined.
    """
    ux = np.unique(np.asarray(pts_xy)[:, 0])
    if ux.size < 2:
        return None
    steps = np.diff(ux)
    steps = steps[steps > 1e-9]
    return float(np.median(steps)) if steps.size else None


def valid_samples(xyz, nodata):
    """
    Drop XYZ rows whose elevation is the NoData value or not finite.

    Args:
        xyz: (N, 3) array of x, y, z
        nodata: NoData value written by GDAL

    Returns:
        tuple: (retained rows, number of rows dropped)
    """
    xyz = np.atleast_2d(np.asarray(xyz, dtype=float))
    keep = np.isfinite(xyz[:, 2]) & (xyz[:, 2] != nodata)
    return xyz[keep], int(np.count_nonzero(~keep))


def write_coordinate_rows(fh, block):
    """Append rows of x.grd or y.grd; same format as the full-grid np.savetxt."""
    np.savetxt(fh, block, fmt="%.6f", delimiter=" ")


def write_bed_rows(fh, block):
    """Append rows of z.grd: tab-separated, NaN written as 'nan'."""
    for row in block:
        fh.write("\t".join("nan" if np.isnan(v) else f"{v:.6f}" for v in row) + "\n")


class GridBounds:
    """Running min/max of the output coordinates over all blocks."""

    def __init__(self):
        self.x_min = self.y_min = math.inf
        self.x_max = self.y_max = -math.inf

    def update(self, XA, YA):
        self.x_min = min(self.x_min, float(XA.min()))
        self.x_max = max(self.x_max, float(XA.max()))
        self.y_min = min(self.y_min, float(YA.min()))
        self.y_max = max(self.y_max, float(YA.max()))


class PreviewSampler:
    """
    Keep every k-th row and column of one or more node arrays while blocks
    stream past. Grids up to ``max_nodes`` per axis are kept in full.
    """

    def __init__(self, shape, max_nodes=PREVIEW_MAX_NODES):
        ny, nx = shape
        self.row_step = max(1, math.ceil(ny / max_nodes))
        self.col_step = max(1, math.ceil(nx / max_nodes))
        self._parts = []

    @property
    def is_full(self):
        """True when nothing is dropped, so the samples equal the full grid."""
        return self.row_step == 1 and self.col_step == 1

    def add(self, row_start, *blocks):
        """Store the sampled rows and columns of each block, which share rows."""
        first = (-row_start) % self.row_step
        # Copies, so the samples do not keep the whole block alive.
        self._parts.append(tuple(b[first::self.row_step, ::self.col_step].copy() for b in blocks))

    def arrays(self):
        """Return the sampled arrays, one per block argument passed to ``add``."""
        if not self._parts:
            return ()
        return tuple(np.concatenate(cols, axis=0) for cols in zip(*self._parts))
