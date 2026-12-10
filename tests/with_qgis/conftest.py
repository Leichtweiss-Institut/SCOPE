"""
Tests that need QGIS. They are skipped where qgis.core cannot be imported,
for example in CI, and run locally with the Python interpreter of QGIS.
"""
import os

import pytest

pytest.importorskip("qgis.core")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="session", autouse=True)
def qgis_app():
    from qgis.core import QgsApplication
    app = QgsApplication([], False)
    app.initQgis()
    yield app
