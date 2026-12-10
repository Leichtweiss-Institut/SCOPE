"""
Custom grid files: one value per polygon layer, assigned to every grid node
inside that layer's polygons, over a default background value. Used for
vegetation maps, XBeach hard layers (ne_layer.grd), bed friction and similar.

Values are evaluated at the nodes, so each grid has the shape of x.grd, y.grd
and z.grd, as XBeach (nx+1, ny+1) and AeoLiS both require.
The AeoLiS threshold mask is written the same way, with complex values.

Containment is tested with a QGIS R-tree index, a bounding-box pre-filter and
an exact point-in-polygon test, so run time scales roughly with node count.
Nodes are processed and written a block of rows at a time, so memory use does
not grow with the grid size.
"""
import os
import time
import traceback
import numpy as np
from qgis.core import (
    QgsProject,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsPointXY,
    QgsSpatialIndex,
    QgsFeature,
    QgsApplication,
    QgsRectangle,
)

from ..utils.constants import get_working_crs
from .grid.stream import PreviewSampler
from .progress import NullProgress

try:
    from qgis.PyQt import sip
except ImportError:  # pragma: no cover - very old QGIS builds
    sip = None


class CustomGridDefinition:
    """One user-defined custom grid file built from polygon layers.

    Attributes:
        filename: Output file name, e.g. "veg.grd".
        layer_values: {QgsVectorLayer: float} value assigned per layer.
        default_value: Background value for nodes covered by no layer.
        decimals: Output decimal places; 0 writes integers.
        enabled: Whether this grid is generated during processing.
        show_preview: Whether a preview pane is opened for this grid.
    """

    def __init__(self, filename="", layer_values=None, default_value=0.0,
                 decimals=3, enabled=True, show_preview=True):
        self.filename = filename
        self.layer_values = layer_values or {}
        self.default_value = default_value
        self.decimals = decimals
        self.enabled = enabled
        self.show_preview = show_preview

    def sanitized_filename(self):
        """Return the trimmed filename, appending '.grd' when no extension is given."""
        name = self.filename.strip()
        if name and "." not in name:
            name += ".grd"
        return name

    def valid_layer_values(self):
        """Return layer_values restricted to layers still alive in the project."""
        live_ids = set(QgsProject.instance().mapLayers().keys())
        valid = {}
        for layer, value in self.layer_values.items():
            if sip is not None and sip.isdeleted(layer):
                continue
            if layer.id() in live_ids:
                valid[layer] = value
        return valid

    def copy(self):
        """Return an independent copy (shares layer references, not the dict)."""
        return CustomGridDefinition(
            filename=self.filename,
            layer_values=dict(self.layer_values),
            default_value=self.default_value,
            decimals=self.decimals,
            enabled=self.enabled,
            show_preview=self.show_preview,
        )


def create_custom_grids(grid, bounds, origin_x, origin_y, out_dir, log_func, definitions,
                        coord_system="local", output_prefix=None, preview_func=None,
                        progress=None):
    """
    Create all enabled custom grid files using QGIS spatial indexing.

    Node values are evaluated at the grid nodes using point-in-polygon
    containment against each definition's polygon layers. Layers are processed
    in order; later layers override earlier ones where they overlap.

    Args:
        grid: NodeGrid that yields the node coordinates block by block.
        bounds: GridBounds of the output coordinates.
        origin_x, origin_y: Grid origin coordinates.
        out_dir: Output directory path.
        log_func: Function to log progress messages.
        definitions: List of CustomGridDefinition objects.
        coord_system: "local" or "world" coordinate system.
        output_prefix: Optional prefix for output file names (split areas).
        preview_func: Optional callable(out_name, values) called after each
            written grid whose definition has show_preview set; ``values``
            are sampled like PreviewSampler(grid.shape).
        progress: Progress reporter (see processing.progress), or None.

    Returns:
        bool: True if every enabled grid was written successfully.
    """
    definitions = [d for d in definitions if d.enabled]
    if not definitions:
        return True

    ny, nx = grid.shape
    total_nodes = ny * nx

    log_func("CUSTOM GRID CREATION STARTED")
    log_func(f"Grid size: {total_nodes:,} nodes ({nx}×{ny})")
    log_func(f"Custom grid files to create: {len(definitions)}")
    log_func("-" * 60)

    # Grid bounds are used to discard polygons that cannot contain any grid node.
    grid_bounds = QgsRectangle(bounds.x_min, bounds.y_min, bounds.x_max, bounds.y_max)
    log_func(f"Grid bounds: X({bounds.x_min:.2f}, {bounds.x_max:.2f}), "
             f"Y({bounds.y_min:.2f}, {bounds.y_max:.2f})")

    all_ok = True
    for defn in definitions:
        out_name = defn.sanitized_filename()
        if output_prefix:
            out_name = f"{output_prefix}_{out_name}"
        try:
            ok = _create_one_grid(
                grid, grid_bounds, origin_x, origin_y,
                out_dir, out_name, log_func, defn, coord_system,
                preview_func if defn.show_preview else None,
                progress or NullProgress(),
            )
        except Exception as e:
            log_func(f"Error creating custom grid '{out_name}': {str(e)}")
            log_func(f"Stack trace: {traceback.format_exc()}")
            ok = False
        all_ok = all_ok and ok

    return all_ok


def create_threshold_mask_grid(grid, bounds, origin_x, origin_y, out_dir, log_func, threshold_layers,
                               coord_system="local", threshold_default_value=complex(1.0, 0.0),
                               out_name="threshold_mask.grd", progress=None):
    """
    Create threshold_mask.grd for AeoLiS from polygon layers with complex values.

    Uses the same node-based point-in-polygon routine as the custom grid files:
    each node takes the value of the last layer containing it, and all other
    nodes keep the default value.

    Args:
        grid: NodeGrid that yields the node coordinates block by block
        bounds: GridBounds of the output coordinates
        origin_x, origin_y: Origin subtracted from geometries in local mode
        out_dir: Output directory
        log_func: Logging function
        threshold_layers: Dictionary of {layer: complex_value}
        coord_system: "local" or "world"
        threshold_default_value: Value for nodes not covered by any layer
        out_name: Output filename
        progress: Progress reporter (see processing.progress), or None

    Returns:
        bool: True if the mask was written.
    """
    if not threshold_layers:
        log_func("No threshold layers provided. Skipping threshold_mask.grd creation.")
        return False

    definition = CustomGridDefinition(
        filename=out_name,
        layer_values={layer: complex(value) for layer, value in threshold_layers.items()},
        default_value=complex(threshold_default_value),
    )
    return create_custom_grids(grid, bounds, origin_x, origin_y, out_dir, log_func,
                               [definition], coord_system, progress=progress)


def _create_one_grid(grid, grid_bounds, origin_x, origin_y,
                     out_dir, out_name, log_func, defn, coord_system, preview_func=None,
                     progress=None):
    """Compute and write a single custom grid file from its definition, block by block."""
    start_time = time.time()

    ny, nx = grid.shape
    total_nodes = ny * nx

    log_func(f"\nCUSTOM GRID FILE: {out_name}")
    log_func(f"   Default value (uncovered nodes): {defn.default_value}")
    log_func("-" * 60)

    # Node-shaped (ny, nx), like x.grd, y.grd and z.grd. Complex values
    # (threshold masks for AeoLiS) use a complex array.
    values = [defn.default_value, *defn.layer_values.values()]
    dtype = np.complex128 if any(isinstance(v, complex) for v in values) else np.float64

    progress = progress or NullProgress()

    # Prepare layers (transform, localize, validate, bounds pre-filter).
    progress.start(f"Preparing layers for {out_name}")
    log_func("PROCESSING POLYGON LAYERS:")
    target_crs = get_working_crs()
    layer_values = defn.valid_layer_values()
    if len(layer_values) < len(defn.layer_values):
        log_func("   Warning: some selected layers no longer exist in the project and were skipped.")

    processed_layers = _process_layers(
        layer_values, target_crs, origin_x, origin_y, coord_system, grid_bounds, log_func
    )

    total_layers = len([l for l in processed_layers.values() if l[0]])
    if total_layers == 0:
        log_func(f"WARNING: No valid geometries found in any layer for {out_name}.")
        return False

    log_func(f"\nPROCESSING {total_layers} LAYER(S):")

    # Spatial indexes are built once and reused for every block.
    layers = []
    for layer_name, (geometries, value) in processed_layers.items():
        if not geometries:
            continue
        log_func(f"   [{len(layers) + 1:2d}/{total_layers}] Indexing '{layer_name}' "
                 f"(value={value})...")
        layers.append(_LayerIndex(layer_name, value, geometries, log_func))

    is_complex = dtype == np.complex128
    precision = "full precision, complex" if is_complex else f"{defn.decimals} decimal places"
    out_file = os.path.join(out_dir, out_name)
    log_func(f"\nChecking node containment and writing {out_name} "
             f"({total_nodes:,} values, {precision})...")

    node_progress = _Progress(total_nodes * len(layers), start_time, log_func, progress)
    progress.start(f"Writing {out_name}", node_progress.total)
    sampler = PreviewSampler(grid.shape) if preview_func is not None else None
    covered_area = 0.0
    with open(out_file, 'w') as f:
        for row_start, _, _, XA, YA in grid.blocks():
            block = np.full(XA.shape, defn.default_value, dtype=dtype)
            areas = grid.cell_areas(row_start, len(XA))
            covered = np.zeros(XA.shape, dtype=bool)
            # Later layers overwrite earlier ones, as when processing layer by layer.
            for layer in layers:
                layer.assign(XA, YA, block, node_progress, areas, covered)
            covered_area += float(areas[covered].sum())
            for row in block:
                f.write(_format_row(row, defn.decimals, is_complex) + "\n")
            if sampler is not None:
                sampler.add(row_start, block)

    for i, layer in enumerate(layers, 1):
        coverage_percent = (layer.nodes_updated / total_nodes) * 100
        log_func(f"   [{i:2d}/{len(layers)}] '{layer.name}': updated {layer.nodes_updated:,} nodes "
                 f"({coverage_percent:.2f}% coverage) in {layer.seconds:.2f}s")

    _log_area_comparison(grid, layers, covered_area, log_func)

    total_time = time.time() - start_time
    total_nodes_updated = sum(layer.nodes_updated for layer in layers)

    log_func("\nPROCESSING COMPLETE:")
    log_func(f"   Total nodes updated: {total_nodes_updated:,}/{total_nodes:,} "
             f"({(total_nodes_updated/total_nodes)*100:.2f}%)")
    log_func(f"   Processing time: {total_time:.2f}s")
    log_func(f"   Average speed: {total_nodes/total_time:,.0f} nodes/second")
    log_func(f"   File written: {os.path.getsize(out_file) / (1024 * 1024):.1f} MB")

    if sampler is not None:
        preview_func(out_name, sampler.arrays()[0])
    return True


def _process_layers(layer_values, target_crs, origin_x, origin_y,
                    coord_system, grid_bounds, log_func):
    """
    Transform, localize, validate and bounds-filter the polygon layers.

    Returns ``{layer_name: (geometries, value)}`` where geometries are already
    in the working CRS / local coordinates and only those whose bounding box
    intersects the grid are retained.
    """
    processed_layers = {}

    for i, (layer, value) in enumerate(layer_values.items(), 1):
        log_func(f"   [{i}/{len(layer_values)}] Processing '{layer.name()}' "
                 f"(value={value})...")

        layer_crs = layer.crs()
        total_features = layer.featureCount()
        log_func(f"       Layer CRS: {layer_crs.authid()} → Target: {target_crs.authid()}")
        log_func(f"       Features to process: {total_features:,}")

        if total_features == 0:
            log_func("       Layer is empty, skipping")
            processed_layers[layer.name()] = ([], value)
            continue

        # Reuse a single coordinate transform per layer.
        transform = None
        if layer_crs != target_crs:
            transform = QgsCoordinateTransform(layer_crs, target_crs, QgsProject.instance())

        geometries = []
        valid_geometries = 0
        invalid_geometries = 0
        filtered_out = 0

        for feat in layer.getFeatures():
            geom = QgsGeometry(feat.geometry())

            if transform is not None:
                try:
                    geom.transform(transform)
                except Exception:
                    invalid_geometries += 1
                    continue

            # Translate to local coordinates when requested.
            if coord_system == "local":
                geom.translate(-origin_x, -origin_y)

            if not geom.isGeosValid() or geom.isEmpty():
                invalid_geometries += 1
                continue

            # Drop polygons that cannot contain any grid node.
            if not grid_bounds.intersects(geom.boundingBox()):
                filtered_out += 1
                continue

            geometries.append(geom)
            valid_geometries += 1

        log_func(f"       Valid geometries: {valid_geometries:,}/{total_features:,}")
        if invalid_geometries > 0:
            log_func(f"       Invalid geometries: {invalid_geometries:,}")
        if filtered_out > 0:
            log_func(f"       Filtered out (outside grid): {filtered_out:,}")
        log_func(f"       Processing completed ({valid_geometries:,} geometries retained)")

        processed_layers[layer.name()] = (geometries, value)

    return processed_layers


class _Progress:
    """Logs and reports progress and keeps the UI responsive every ``batch_size`` nodes."""

    batch_size = 50000

    def __init__(self, total, start_time, log_func, reporter):
        self.total = total
        self.start_time = start_time
        self.log_func = log_func
        self.reporter = reporter
        self.done = 0
        self._next = self.batch_size

    def advance(self, n):
        self.done += n
        if self.done < self._next and self.done < self.total:
            return
        self._next = self.done + self.batch_size
        QgsApplication.processEvents()
        self.reporter.update(self.done)
        self.log_func(f"            Progress: {self.done / self.total * 100:.1f}% "
                      f"({self.done:,}/{self.total:,} node checks)")
        elapsed = time.time() - self.start_time
        if elapsed > 0 and self.done < self.total:
            remaining = (self.total - self.done) / (self.done / elapsed)
            self.log_func(f"            ETA: {remaining:.1f} seconds remaining")


class _LayerIndex:
    """Spatial index of one layer's geometries, with cached bounding boxes."""

    def __init__(self, name, value, geometries, log_func):
        self.name = name
        self.value = value
        self.nodes_updated = 0
        self.area_assigned = 0.0
        self.seconds = 0.0

        log_func(f"            Building spatial index for {len(geometries):,} features...")
        self.spatial_index = QgsSpatialIndex()
        self.geom_dict = {}
        self.geom_bounds = {}
        for i, geom in enumerate(geometries):
            feat = QgsFeature()
            feat.setGeometry(geom)
            feat.setId(i)
            self.spatial_index.addFeature(feat)
            self.geom_dict[i] = geom
            self.geom_bounds[i] = geom.boundingBox()  # Cache bounding boxes once.
        log_func("            Spatial index created with cached bounds")

    def assign(self, XA, YA, block, progress, areas=None, covered=None):
        """
        Set ``value`` on every node of the block that lies inside one of the geometries.

        When given, ``areas`` holds the node cell areas, which are summed into
        ``area_assigned``, and ``covered`` is set True at the assigned nodes.
        """
        start = time.time()
        rows, nx = block.shape
        batch_size = progress.batch_size

        for batch_start in range(0, rows * nx, batch_size):
            batch_end = min(batch_start + batch_size, rows * nx)

            for node_idx in range(batch_start, batch_end):
                i = node_idx // nx
                j = node_idx % nx

                x_node = float(XA[i, j])
                y_node = float(YA[i, j])
                node_point = QgsPointXY(x_node, y_node)

                # Bounding-box pre-filter on the nearest candidate features.
                candidate_ids = []
                for geom_id in self.spatial_index.nearestNeighbor(node_point, 10):
                    bounds = self.geom_bounds[geom_id]
                    if (bounds.xMinimum() <= x_node <= bounds.xMaximum() and
                            bounds.yMinimum() <= y_node <= bounds.yMaximum()):
                        candidate_ids.append(geom_id)

                # Exact point-in-polygon only for candidates that pass the bbox test.
                for geom_id in candidate_ids:
                    if self.geom_dict[geom_id].contains(node_point):
                        block[i, j] = self.value
                        self.nodes_updated += 1
                        if areas is not None:
                            self.area_assigned += float(areas[i, j])
                        if covered is not None:
                            covered[i, j] = True
                        break  # Found a containing polygon; move on.

            progress.advance(batch_end - batch_start)

        self.seconds += time.time() - start


def area_deviation(represented, true_area):
    """Relative deviation of the node-represented area from the polygon area, in percent."""
    if true_area <= 0:
        return None
    return (represented - true_area) / true_area * 100


def _log_area_comparison(grid, layers, covered_area, log_func, warn_percent=10.0):
    """
    Log the polygon area inside the domain next to the area the nodes represent.

    A node stands for its control cell, so the area assigned to a layer is the
    sum of the cell areas of its nodes. The difference to the true polygon
    area shows how much the node-based assignment depends on the resolution.
    """
    domain = QgsGeometry.fromPolygonXY([[QgsPointXY(x, y) for x, y in grid.outline()]])
    log_func("\nAREA REPRESENTATION (polygon area in domain vs. sum of node cell areas):")

    def report(label, true_area, represented):
        dev = area_deviation(represented, true_area)
        dev_text = "n/a" if dev is None else f"{dev:+.1f}%"
        log_func(f"   {label}: {true_area:,.1f} m² polygons, {represented:,.1f} m² nodes ({dev_text})")
        if dev is not None and abs(dev) > warn_percent:
            log_func(f"   WARNING: {label} differs by more than {warn_percent:.0f}% from the polygon "
                     f"area. Consider a finer grid where these polygons lie.")

    unions = []
    for layer in layers:
        union = QgsGeometry.unaryUnion(list(layer.geom_dict.values())).intersection(domain)
        unions.append(union)
        report(f"'{layer.name}'", union.area(), layer.area_assigned)
    if len(layers) > 1:
        report("All layers", QgsGeometry.unaryUnion(unions).area(), covered_area)


def _format_row(row, decimals, is_complex):
    """Format one grid row as space-separated text.

    Complex grids are written at full precision in the (real+imagj) form that
    AeoLiS reads; real grids use ``decimals`` places, and 0 writes integers.
    """
    if is_complex:
        row_values = [f"({v.real:.18e}{v.imag:+.18e}j)" for v in row]
    elif decimals == 0:
        row_values = [str(int(round(v))) for v in row]
    else:
        row_values = [f"{v:.{decimals}f}" for v in row]
    return " ".join(row_values)
