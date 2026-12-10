# Bed level interpolation

How SCOPE turns a raster into the bed level `z.grd` at the grid nodes. The
implementation is in [`processing/raster.py`](../processing/raster.py),
[`processing/grid/pipeline.py`](../processing/grid/pipeline.py) and
[`processing/grid/stream.py`](../processing/grid/stream.py).

## 1. Source samples

The raster is clipped to the model area plus a 50 m buffer, reprojected to
the working CRS and written as an XYZ point cloud with one point per raster
cell. NoData cells are removed. What remains is the set of samples

$$\{(x_k, y_k, z_k)\}_{k=1}^{N_p},$$

where $N_p$ is the number of samples and $z_k$ the elevation of sample $k$.

## 2. Node coordinates

A uniform grid has

$$n_x = \lceil W/\Delta x \rceil + 1, \qquad n_y = \lceil H/\Delta y \rceil + 1$$

nodes, with $W$, $H$ the domain width and height and $\Delta x$, $\Delta y$ the
spacings. Adaptive grids replace $j\,\Delta x$ below by the node positions of
the adaptive cross-shore axis. With the unrotated lower-left corner
$(x_{ll}, y_{ll})$, the rotation angle $\theta$ (degrees, counter-clockwise
positive) and the rotation centre $(c_x, c_y)$, node $(i, j)$ lies at

$$
\begin{pmatrix} X_{i,j} \\ Y_{i,j} \end{pmatrix}
=
\begin{pmatrix} c_x \\ c_y \end{pmatrix}
+
\begin{pmatrix} \cos\theta & -\sin\theta \\ \sin\theta & \cos\theta \end{pmatrix}
\begin{pmatrix} x_{ll} + j\,\Delta x - c_x \\ y_{ll} + i\,\Delta y - c_y \end{pmatrix}
$$

for $i = 0,\ldots,n_y-1$ and $j = 0,\ldots,n_x-1$.

## 3. Linear interpolation (default)

A Delaunay triangulation (Qhull, through `scipy.interpolate.LinearNDInterpolator`)
is built over the samples. For a node $(X_{i,j}, Y_{i,j})$ inside the convex
hull of the samples, let $(x_1, y_1, z_1)$, $(x_2, y_2, z_2)$ and
$(x_3, y_3, z_3)$ be the vertices of the triangle that contains it. With $D$,
twice the signed area of that triangle,

$$D = (y_2 - y_3)(x_1 - x_3) + (x_3 - x_2)(y_1 - y_3),$$

the barycentric coordinates of the node are

$$\lambda_1 = \frac{(y_2 - y_3)(X_{i,j} - x_3) + (x_3 - x_2)(Y_{i,j} - y_3)}{D},$$

$$\lambda_2 = \frac{(y_3 - y_1)(X_{i,j} - x_3) + (x_1 - x_3)(Y_{i,j} - y_3)}{D},$$

$$\lambda_3 = 1 - \lambda_1 - \lambda_2,$$

and the bed level is their convex combination

$$Z_{i,j} = \lambda_1 z_1 + \lambda_2 z_2 + \lambda_3 z_3, \qquad \lambda_1, \lambda_2, \lambda_3 \ge 0.$$

## 4. Nearest-neighbour fill outside the samples

Nodes outside the convex hull have no enclosing triangle. They take the
elevation of the nearest sample,

$$Z_{i,j} = z_{k^\ast}, \qquad k^\ast = \arg\min_k \sqrt{(X_{i,j} - x_k)^2 + (Y_{i,j} - y_k)^2}.$$

The run log reports how many nodes were filled this way. Without SciPy, SCOPE
falls back to nearest-neighbour assignment for all nodes.

## 5. Block averaging (optional)

Linear interpolation reads the raster only near each node. Where cells are
much coarser than the raster, narrow features can be missed or exaggerated
(aliasing). With block averaging switched on, each node takes the mean of all
samples inside its control cell instead.

The control cell of a node reaches halfway to its neighbours. Along an axis
with node positions $a_0, \ldots, a_{n-1}$ the cell edges are

$$e_0 = a_0 - \tfrac{1}{2}(a_1 - a_0), \qquad e_m = \tfrac{1}{2}(a_{m-1} + a_m) \ (m = 1, \ldots, n-1), \qquad e_n = a_{n-1} + \tfrac{1}{2}(a_{n-1} - a_{n-2}),$$

so that boundary cells extend half a spacing beyond the domain, into the
buffer of the clipped raster. Samples are rotated into the unrotated model
frame and assigned to the cell $(i, j)$ whose edges enclose them. With $S_{i,j}$
the set of samples in cell $(i, j)$,

$$Z_{i,j} = \frac{1}{|S_{i,j}|} \sum_{k \in S_{i,j}} z_k \qquad \text{if } |S_{i,j}| \ge 4.$$

Cells with fewer than four samples are not clearly coarser than the raster and
keep the linearly interpolated value. When the largest cell is at least twice
the raster sample spacing and block averaging is off, SCOPE logs a warning.
