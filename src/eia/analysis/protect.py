"""각종 보호지역 최근접 이격거리 및 저촉 여부 (NAS shp 또는 V-World API)."""
from __future__ import annotations

from shapely.geometry import shape

from .. import config, gisio, vworld


def load_api(code: str, p5186, radius: float) -> list[gisio.Feature]:
    b = gisio.reproject(p5186.buffer(radius).envelope, gisio.WORK_CRS, "EPSG:4326").bounds
    out = []
    for f in vworld.get_features(code, f"BOX({b[0]},{b[1]},{b[2]},{b[3]})"):
        g = gisio.reproject(shape(f["geometry"]), "EPSG:4326", gisio.WORK_CRS)
        out.append(gisio.Feature(g, f["properties"]))
    return out


def analyze(p5186, p4326=None) -> dict:
    out = {}
    for key, cfg in config.layer("protect").items():
        R = float(cfg.get("radius") or config.radius("protect"))
        e = {"title": cfg["title"], "inside": False, "dist_m": None, "name": None, "radius_m": R,
             "source": "V-World API" if cfg.get("api") else "NAS"}
        try:
            feats = load_api(cfg["api"], p5186, R) if cfg.get("api") else gisio.load_layer(cfg, p5186, R)
        except Exception as ex:
            e["error"] = f"자료 조회 실패: {config.mask(str(ex))[:120]}"
            out[key] = e
            continue
        near = [x for x in gisio.nearest(feats, p5186) if x[0] <= R]
        if near:
            d, f = near[0]
            e["dist_m"] = round(d)
            e["inside"] = d == 0
            e["name"] = gisio.name_of(f, cfg.get("name"))
            if e["inside"]:
                e["overlap_pct"] = round(f.geom.intersection(p5186).area / p5186.area * 100, 1)
        out[key] = e
    return out
