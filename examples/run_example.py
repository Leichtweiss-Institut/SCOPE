"""
Run SCOPE without the QGIS GUI, from a JSON configuration file.

The processing backend uses ``qgis.core`` (geometries, layers, spatial index)
but no part of the plugin GUI. Run this script with the Python interpreter
that ships with QGIS:

    Linux:    python3 examples/run_example.py examples/adaptive.json --out output/adaptive
    Windows:  run the same command in the OSGeo4W Shell, with python instead of python3

``uniform.json`` and ``adaptive.json`` reproduce the two grids of the example
in Section 3 of the SCOPE paper. Paths in a configuration file are relative to
that file. Copy one of them as a template for your own site.
"""
import argparse
import importlib.util
import json
import os
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GRID_FILES = ("x.grd", "y.grd", "z.grd")


def load_scope():
    """Make the plugin importable as the package ``scope``, whatever the clone folder is called."""
    if "scope" not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            "scope", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules["scope"] = module
        spec.loader.exec_module(module)


def domain_geometry(centre, width, height, rotation):
    """Lower-left corner and rotated rectangle of a domain anchored at its centre."""
    from qgis.core import QgsGeometry, QgsPointXY
    from scope.processing.grid.gridmath import rot_point

    cx, cy = centre
    ll = QgsPointXY(cx - width / 2.0, cy - height / 2.0)
    corners = [(ll.x(), ll.y()), (ll.x() + width, ll.y()),
               (ll.x() + width, ll.y() + height), (ll.x(), ll.y() + height)]
    ring = [QgsPointXY(*rot_point(x, y, rotation, cx, cy)) for x, y in corners]
    return ll, QgsGeometry.fromPolygonXY([ring])


def run(config_path, out_dir, log=print):
    """Run one configuration and return the paths of the written grid files."""
    from qgis.core import (QgsCoordinateReferenceSystem, QgsProject, QgsRasterLayer,
                           QgsVectorLayer)
    load_scope()
    from scope.processing.custom_grid import CustomGridDefinition
    from scope.processing.raster import clip_translate_grid_gui

    config_path = Path(config_path).resolve()
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    base = config_path.parent
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    project = QgsProject.instance()
    project.clear()
    project.setCrs(QgsCoordinateReferenceSystem(cfg["crs"]))

    raster_path = (base / cfg["raster"]).resolve()
    raster = QgsRasterLayer(str(raster_path), raster_path.stem)
    if not raster.isValid():
        raise RuntimeError(f"Cannot open raster {raster_path}")
    project.addMapLayer(raster)

    definitions = []
    for pg in cfg.get("parameter_grids", []):
        layer_values = {}
        for entry in pg["layers"]:
            path = (base / entry["path"]).resolve()
            layer = QgsVectorLayer(str(path), path.stem, "ogr")
            if not layer.isValid():
                raise RuntimeError(f"Cannot open polygon layer {path}")
            project.addMapLayer(layer)
            layer_values[layer] = float(entry["value"])
        definitions.append(CustomGridDefinition(
            pg["file"], layer_values, float(pg.get("default", 0.0)),
            int(pg.get("decimals", 3)), show_preview=False))

    d = cfg["domain"]
    centre = (float(d["centre"][0]), float(d["centre"][1]))
    width, height, rotation = float(d["width"]), float(d["height"]), float(d["rotation"])
    ll, rect = domain_geometry(centre, width, height, rotation)

    g = cfg["grid"]
    adaptive = g["type"] == "adaptive"
    if g["type"] not in ("uniform", "adaptive"):
        raise ValueError(f"grid.type must be 'uniform' or 'adaptive', not {g['type']!r}")
    dy = float(g["dy"])
    dx = float(g["dx"]) if not adaptive else dy

    clip_translate_grid_gui(
        raster, rect, ll, centre, width, height, rotation, dx, dy, True, log,
        coord_system=cfg.get("coordinates", "local"),
        use_adaptive_grid=adaptive,
        min_cell_size=float(g["min_cell"]) if adaptive else None,
        max_cell_size=float(g["max_cell"]) if adaptive else None,
        adaptive_z_threshold=float(g["z_threshold"]) if adaptive else None,
        custom_grid_definitions=definitions,
        create_visualization=False,
        xyz_path=out_dir / f"{raster_path.stem}_clipped.xyz",
        log_path=out_dir / "processing.log",
        block_average=bool(cfg.get("block_average", False)),
    )

    written = [out_dir / name for name in GRID_FILES + tuple(pg["file"] for pg in cfg.get("parameter_grids", []))]
    missing = [p.name for p in written if not p.is_file()]
    if missing:
        raise RuntimeError(f"Run finished without writing {', '.join(missing)}. See {out_dir / 'processing.log'}")
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run SCOPE without the QGIS GUI.")
    parser.add_argument("config", help="JSON configuration file, e.g. examples/adaptive.json")
    parser.add_argument("--out", required=True, help="Output folder for the grid files and the run log")
    parser.add_argument("--quiet", action="store_true", help="Only print warnings and the written files")
    args = parser.parse_args(argv)

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    # GDAL announces a change of its default error handling; SCOPE does not depend on it.
    warnings.filterwarnings("ignore", category=FutureWarning, module="osgeo")
    from qgis.core import QgsApplication
    app = QgsApplication([], False)
    app.initQgis()

    def log(msg):
        msg = str(msg)
        if not args.quiet or "WARNING" in msg:
            print(msg)

    try:
        for path in run(args.config, args.out, log):
            print(f"Written: {path}")
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        app.exitQgis()
    return 0


if __name__ == "__main__":
    sys.exit(main())
