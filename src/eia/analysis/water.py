"""하천(국가·지방: V-World 하천망 / 소하천: shp) 최근접 이격거리.

저수지·호소: 연속수치지형도 호수/저수지(N3A_E0052114)의 이름 있는 도형 경계까지의 거리. 없으면 '확인 필요'.
"""
from __future__ import annotations

import re

from shapely.geometry import shape

from .. import config, gisio, vworld
from . import reservoir_spec


RESERVOIR_STATUS = "자료 미확보"
RESERVOIR_TOPO = "수치지형도"                       # 이 상태일 때만 저수지 거리를 문구에 사용


def lake_features(p5186, radius):
    """수치지형도 호수/저수지 → (이름 있는 도형, 이름 없는 도형): [(거리 m, Feature)] 가까운 순, 전체 도형 수."""
    cfg = config.layer("lake")
    feats = [f for path in config.lake_files() for f in gisio.load_near(path, p5186, radius, cfg.get("enc"))]
    near = [(d, f) for d, f in gisio.nearest(feats, p5186) if d <= radius]
    named = [(d, f) for d, f in near if str(f.get(cfg.get("name", "NAME")) or "").strip()]
    unnamed = [(d, f) for d, f in near if not str(f.get(cfg.get("name", "NAME")) or "").strip()]
    return named, unnamed, len(near)


def lakes(p5186) -> tuple[dict | None, str]:
    """(최근접 저수지·호소, 상태). 저수지·호소 = 이름 있는 도형, 경계 = 수치지형도 경계."""
    if not config.lake_files():
        return None, RESERVOIR_STATUS
    cfg, R = config.layer("lake"), config.radius("lake")
    named, unnamed, total = lake_features(p5186, R)
    if not total:          # 자료가 이 지역을 포함하는지 알 수 없으므로 '없음'으로 판정하지 않는다
        return None, "반경 5km 내 도형 없음(자료 범위 확인 필요)"
    res = {"name": None, "dist_m": None, "area_m2": None, "count": len(named), "radius_m": R,
           "within300": sum(1 for d, _ in named if d <= 300), "unnamed_near": None,
           "eff_1000m3": None, "near": [], "spec_note": None}
    # 최근접과 300m 이내 저수지에 농어촌공사 시설제원(유효저수량) 연결
    targets = [(d, f) for i, (d, f) in enumerate(named) if i == 0 or d <= 300]
    for d, f in targets:
        name = str(f.get(cfg.get("name", "NAME"))).strip()
        eff = None
        try:
            hit = reservoir_spec.lookup(name, f.geom)
            eff = hit["eff_1000m3"] if hit else None
        except Exception as e:
            res["spec_note"] = "유효저수량 자료 조회 실패: " + config.mask(str(e))[:150]
        res["near"].append({"name": name, "dist_m": round(d), "eff_1000m3": eff})
    if named:
        d, f = named[0]
        res.update(name=res["near"][0]["name"], dist_m=round(d), area_m2=round(f.geom.area),
                   eff_1000m3=res["near"][0]["eff_1000m3"])
    big = [(d, f) for d, f in unnamed if d <= 300 and f.geom.area >= cfg.get("unnamed_min_m2", 3000)]
    if big:
        d, f = big[0]
        res["unnamed_near"] = {"dist_m": round(d), "area_m2": round(f.geom.area)}
    return res, RESERVOIR_TOPO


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
    res = {"rivers": [], "national": None, "local": None, "small": None, "reservoir": None,
           "reservoir_status": RESERVOIR_STATUS, "errors": []}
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
    try:
        res["reservoir"], res["reservoir_status"] = lakes(p5186)
    except Exception as e:
        res["errors"].append(f"저수지·호소: {e}")
    res["intake"] = None     # 취수장: 자료 미확보 → 수동 입력
    return res
