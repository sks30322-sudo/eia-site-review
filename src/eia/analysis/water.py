"""하천(국가·지방: V-World 하천망 / 소하천: shp), 저수지·호소 최근접 이격거리."""
from __future__ import annotations

import re

from shapely.geometry import shape

from .. import config, gisio, vworld


def river_features(p5186, radius):
    """V-World LT_C_WKMSTRM(하천망) → [Feature(5186, {riv_nm, cat_nam})]."""
    b = gisio.reproject(p5186.buffer(radius).envelope, gisio.WORK_CRS, "EPSG:4326").bounds
    feats = vworld.get_features("LT_C_WKMSTRM", f"BOX({b[0]},{b[1]},{b[2]},{b[3]})")
    out = []
    for f in feats:
        g = gisio.reproject(shape(f["geometry"]), "EPSG:4326", gisio.WORK_CRS)
        out.append(gisio.Feature(g, f["properties"]))
    return out


def clean_small_name(s: str) -> str:
    """'28_신수천_소하천구역' → '신수천'."""
    s = re.sub(r"^\d+_", "", s or "")
    s = re.sub(r"_?소하천(구역)?$", "", s)
    return s.strip() or "(무명)"


def analyze(p5186, p4326=None) -> dict:
    R = config.radius("water")
    res = {"rivers": [], "national": None, "local": None, "small": None, "reservoir": None, "errors": []}
    # 국가·지방하천
    try:
        rv = river_features(p5186, R)
        by = {}
        for d, f in gisio.nearest(rv, p5186):
            nm = str(f.get("riv_nm", "")).strip() or "(무명)"
            cat = str(f.get("cat_nam", "")).strip()
            k = (nm, cat)
            if k not in by:
                by[k] = {"name": nm, "cat": cat, "dist_m": round(d)}
        res["rivers"] = sorted(by.values(), key=lambda x: x["dist_m"])[:10]
        for e in res["rivers"]:
            if "국가" in e["cat"] and res["national"] is None:
                res["national"] = e
            if "지방" in e["cat"] and res["local"] is None:
                res["local"] = e
    except Exception as e:
        res["errors"].append(f"하천망(V-World): {config.mask(str(e))}")
    # 소하천
    try:
        cfg = config.layer("small_river")
        near = gisio.nearest(gisio.load_layer(cfg, p5186, R), p5186)
        if near:
            d, f = near[0]
            res["small"] = {"name": clean_small_name(gisio.name_of(f, cfg["name"])), "dist_m": round(d)}
    except Exception as e:
        res["errors"].append(f"소하천: {e}")
    # 저수지·호소 (수치지도 N3A, 유효저수량 속성 없음)
    try:
        cfg = config.layer("reservoir")
        near = gisio.nearest(gisio.load_layer(cfg, p5186, config.radius("reservoir")), p5186)
        if near:
            d, f = near[0]
            res["reservoir"] = {"dist_m": round(d), "area_m2": round(f.geom.area),
                                "within300": sum(1 for x, _ in near if x <= 300)}
    except Exception as e:
        res["errors"].append(f"저수지: {e}")
    res["intake"] = None     # 취수장: 자료 미확보 → 수동 입력
    return res
