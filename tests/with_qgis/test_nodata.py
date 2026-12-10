"""
End to end: real elevations of 0 m survive the raster step, NoData cells do not.

Up to version 1.0.0 the NoData value was 0, and GDAL shifted colliding real
values in integer rasters, so 0 m came out as -1 m.
"""
import numpy as np
from osgeo import gdal, osr
from qgis.core import (QgsCoordinateReferenceSystem, QgsGeometry, QgsPointXY,
                       QgsProject, QgsRasterLayer)

from scope.processing.raster import clip_translate_grid_gui

gdal.UseExceptions()
X0, Y0, PIX = 500000.0, 6000000.0, 10.0


def write_raster(path, data, nodata):
    ny, nx = data.shape
    ds = gdal.GetDriverByName("GTiff").Create(str(path), nx, ny, 1, gdal.GDT_Int16)
    ds.SetGeoTransform((X0, PIX, 0, Y0 + ny * PIX, 0, -PIX))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(25832)
    ds.SetProjection(srs.ExportToWkt())
    band = ds.GetRasterBand(1)
    band.SetNoDataValue(nodata)
    band.WriteArray(data)
    ds = None


def test_zero_elevations_kept_and_nodata_dropped(tmp_path):
    # Integer raster in metres: a 0 m band in the middle, NoData in the top rows.
    data = np.ones((40, 60), dtype=np.int16)
    data[:, 25:35] = 0
    data[:5, :] = -32768
    tif = tmp_path / "dem.tif"
    write_raster(tif, data, -32768)

    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:25832"))
    raster = QgsRasterLayer(str(tif), "dem")
    assert raster.isValid()

    w, h = 400.0, 200.0
    cx, cy = X0 + 300.0, Y0 + 150.0
    ll = QgsPointXY(cx - w / 2, cy - h / 2)
    rect = QgsGeometry.fromRect(raster.extent()).intersection(
        QgsGeometry.fromWkt(f"POLYGON(({ll.x()} {ll.y()}, {ll.x()+w} {ll.y()}, "
                            f"{ll.x()+w} {ll.y()+h}, {ll.x()} {ll.y()+h}, {ll.x()} {ll.y()}))"))
    messages = []
    clip_translate_grid_gui(raster, rect, ll, (cx, cy), w, h, 0.0, 10.0, 10.0, True,
                            messages.append, create_visualization=False,
                            xyz_path=tmp_path / "out" / "dem.xyz",
                            log_path=tmp_path / "out" / "processing.log")
    z = np.loadtxt(tmp_path / "out" / "z.grd")
    assert np.isfinite(z).all()
    assert (z == 0.0).sum() > 0, "0 m elevations were dropped as NoData"
    assert z.min() == 0.0 and z.max() == 1.0, "elevations outside the raster's range"
    assert any("NoData removed" in m for m in messages)
