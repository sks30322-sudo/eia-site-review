"""용도지역: V-World 용도지역도(LT_C_UQ111 도시, UQ112 관리, UQ113 농림, UQ114 자연환경보전)와 대상지의 중첩."""
from __future__ import annotations

import shapely
from shapely.geometry import shape

from .. import gisio, vworld

LAYERS = ("LT_C_UQ111", "LT_C_UQ112", "LT_C_UQ113", "LT_C_UQ114")
MIN_SHARE = 0.03                         # 3% 미만 조각은 쓰지 않는다


def lookup(parcel4326) -> list[dict]:
    """[{name, area_m2, pct}] 면적 큰 순. 조회 오류는 예외, 자료가 없으면 빈 목록."""
    site = gisio.reproject(parcel4326, "EPSG:4326", gisio.WORK_CRS)
    wkt = shapely.to_wkt(parcel4326.simplify(0.00001), rounding_precision=6).replace(" ((", "((")
    area: dict[str, float] = {}
    for layer in LAYERS:
        for f in vworld.get_features(layer, wkt, size=100):
            g = gisio.reproject(shape(f["geometry"]), "EPSG:4326", gisio.WORK_CRS)
            if not g.is_valid:
                g = g.buffer(0)
            a = site.intersection(g).area
            name = (f.get("properties") or {}).get("uname")
            if name and a > 0:
                area[name] = area.get(name, 0.0) + a
    total = site.area or 1.0
    rows = [{"name": n, "area_m2": round(a), "pct": round(a / total * 100, 1)}
            for n, a in sorted(area.items(), key=lambda kv: -kv[1]) if a / total >= MIN_SHARE]
    return rows


def text(rows: list[dict]) -> str:
    """한 가지면 이름만, 여러 가지면 '계획관리지역(87.0%), 보전관리지역(13.0%)'."""
    if not rows:
        return ""
    if len(rows) == 1 or rows[0]["pct"] >= 99.5:
        return rows[0]["name"]
    return ", ".join(f"{r['name']}({r['pct']:.1f}%)" for r in rows)
