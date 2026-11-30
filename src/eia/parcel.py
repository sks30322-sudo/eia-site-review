"""대상지 폴리곤 확보: 주소(V-World 연속지적) / shp / GeoJSON."""
from __future__ import annotations

import json
from pathlib import Path

import shapely
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

from . import gisio, vworld


def from_address(address: str):
    """지번 주소 1건 → (폴리곤 4326, 속성). 실패 시 ValueError."""
    pt = vworld.geocode(address)
    if pt is None:
        raise ValueError(f"주소를 찾을 수 없습니다: {address}")
    feats = vworld.get_features("LP_PA_CBND_BUBUN", f"POINT({pt[0]} {pt[1]})", size=10)
    if not feats:
        raise ValueError(f"필지 경계를 찾을 수 없습니다: {address}")
    f = feats[0]
    return shape(f["geometry"]), f["properties"]


def from_addresses(addresses: list[str]):
    geoms, props = [], []
    for a in addresses:
        a = a.strip()
        if not a:
            continue
        g, p = from_address(a)
        geoms.append(g)
        props.append(p)
    if not geoms:
        raise ValueError("주소가 없습니다")
    return unary_union(geoms), props


def from_shp(path: str | Path):
    """shp의 모든 도형을 합쳐 4326으로 반환."""
    import shapefile
    path = str(path)
    if not path.lower().endswith(".shp"):
        path += ".shp"
    r = shapefile.Reader(path[:-4])
    crs = gisio.layer_crs(path)
    gs = [shapely.force_2d(shape(s.__geo_interface__)) for s in r.shapes()]
    g = unary_union([x if x.is_valid else shapely.make_valid(x) for x in gs])
    return gisio.reproject(g, crs, "EPSG:4326")


def from_geojson(path: str | Path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("type") == "FeatureCollection":
        return unary_union([shape(f["geometry"]) for f in d["features"]])
    if d.get("type") == "Feature":
        return shape(d["geometry"])
    return shape(d)


def to_work(g4326):
    return gisio.reproject(g4326, "EPSG:4326", gisio.WORK_CRS)


def area_m2(g4326) -> float:
    return to_work(g4326).area


def to_geojson(g4326) -> dict:
    return mapping(g4326)
