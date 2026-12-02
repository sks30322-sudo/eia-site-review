"""수치지형도 등고선이 있으면 10m×10m DEM 으로 경사를 분석하고, 없으면 SRTM 으로 돌아간다."""
import numpy as np
import pytest
import shapefile
from shapely.geometry import box

from eia import config
from eia.analysis import slope


def _contours(path, slope_deg=20.0, x0=200000.0, y0=400000.0, size=600.0, step_m=5.0):
    """동서로 일정한 비탈면(경사 slope_deg)의 등고선 (표고 5m 간격)."""
    run = step_m / np.tan(np.radians(slope_deg))             # 등고선 사이 수평거리
    with shapefile.Writer(path, shapeType=shapefile.POLYLINE) as w:
        w.field("CONT", "N", decimal=1)
        n = int(size / run) + 2
        for i in range(-2, n):
            x = x0 + i * run
            w.line([[(x, y0 - 100), (x, y0 + size + 100)]])
            w.record(100 + i * step_m)


@pytest.fixture
def site():
    return box(200200, 400200, 200400, 400400)


def test_contour_dem_gives_slope(tmp_path, site):
    shp = str(tmp_path / "cont")
    _contours(shp, 20.0)
    opts = {"contour_shp": shp + ".shp"}
    res = slope.analyze(site, opts=opts)
    assert res["reference_only"] is False and "10m" in res["dem"] and "등고선" in res["dem"]
    assert 17 < res["mean"] < 23                              # 20° 비탈


def test_nas_contours_are_found_automatically(tmp_path, monkeypatch, site):
    shp = str(tmp_path / "N3L_F0010000")
    _contours(shp, 30.0)
    monkeypatch.setattr(config, "contour_files", lambda: [shp + ".shp"])
    assert slope.precise_source({})[0] == "contour"
    res = slope.analyze(site, opts={})
    assert res["reference_only"] is False and res["ge25"] > 80


def test_falls_back_to_srtm_without_or_outside_contours(tmp_path, monkeypatch, site):
    monkeypatch.setattr(config, "contour_files", lambda: [])
    assert slope.precise_source({}) is None
    shp = str(tmp_path / "far")
    _contours(shp, 20.0, x0=900000.0)                         # 대상지와 멀리 떨어진 등고선
    monkeypatch.setattr(slope, "slope_grid", lambda b: (np.array([0.0, 1.0]), np.array([0.0, 1.0]), np.array([[12.0]])))
    monkeypatch.setattr(slope.shapely, "contains_xy", slope.shapely.contains_xy)
    res = slope.analyze(site, p4326=box(0.1, 0.1, 0.9, 0.9), opts={"contour_shp": shp + ".shp"})
    assert res["reference_only"] is True and "SRTM" in res["dem_note"]
