"""각종 보호지역 최근접 이격거리 및 저촉 여부.

자료 출처(config.yaml protect):
  - V-World API (api, api_filter, api_name)
  - NAS shp (path / paths, name)
  - merge: true 이면 API와 shp를 합친다(API에 빠진 지역 보완). 아니면 API 실패 시에만 shp 사용.
"""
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


class _Blank(dict):
    """format_map용: 없는 속성은 빈 문자열."""
    def __missing__(self, k):
        return ""

    def __getitem__(self, k):
        v = dict.get(self, k)
        return "" if v is None else str(v).strip()


def _api_feats(cfg, p5186, R) -> list[gisio.Feature]:
    codes = cfg["api"] if isinstance(cfg["api"], list) else [cfg["api"]]
    flt = cfg.get("api_filter") or {}
    names = cfg.get("api_name") or []
    out = []
    for c in codes:
        for f in load_api(c, p5186, R):
            if any(str(f.attrs.get(k, "")).strip() not in vals for k, vals in flt.items()):
                continue
            if isinstance(names, str):          # "{sigg_name} {uname}" 형식
                ws = names.format_map(_Blank(f.attrs)).split()
                nm = " ".join(w for i, w in enumerate(ws) if i == 0 or w != ws[i - 1])   # '세종시 세종시' 중복 제거
            else:
                nm = next((str(f.attrs[k]).strip() for k in names if str(f.attrs.get(k) or "").strip()), "")
            f.attrs["_name"] = nm
            out.append(f)
    return out


def _shp_feats(cfg, p5186, R) -> list[gisio.Feature]:
    rels = cfg.get("paths") or [cfg["path"]]
    out = []
    for rel in rels:
        sub = dict(cfg, path=rel)
        for f in gisio.load_layer(sub, p5186, R):
            f.attrs["_name"] = gisio.name_of(f, cfg.get("name"))
            out.append(f)
    return out


def load(cfg, p5186, R) -> tuple[list[gisio.Feature], list[str], str | None]:
    """(피처, 사용한 출처 목록, 경고)."""
    feats, used, warn = [], [], None
    has_shp = bool(cfg.get("path") or cfg.get("paths"))
    api_ok = False
    if cfg.get("api"):
        try:
            feats += _api_feats(cfg, p5186, R)
            used.append("V-World API")
            api_ok = True
        except Exception as e:
            warn = f"API 실패: {config.mask(str(e))[:100]}"
            if not has_shp:
                raise
    if has_shp and (cfg.get("merge") or not api_ok):
        feats += _shp_feats(cfg, p5186, R)
        used.append("NAS shp")
    return feats, used, warn


def analyze(p5186, p4326=None) -> dict:
    out = {}
    for key, cfg in config.layer("protect").items():
        R = float(cfg.get("radius") or config.radius("protect"))
        e = {"title": cfg["title"], "inside": False, "dist_m": None, "name": None, "radius_m": R}
        try:
            feats, used, warn = load(cfg, p5186, R)
            e["source"] = " + ".join(used)
            if warn:
                e["warning"] = warn
        except Exception as ex:
            e["error"] = f"자료 조회 실패: {config.mask(str(ex))[:120]}"
            out[key] = e
            continue
        near = [x for x in gisio.nearest(feats, p5186) if x[0] <= R]
        if near:
            d, f = near[0]
            e["dist_m"] = round(d)
            e["inside"] = d == 0
            e["name"] = f.attrs.get("_name") or None
            if e["inside"]:
                e["overlap_pct"] = round(f.geom.intersection(p5186).area / p5186.area * 100, 1)
        out[key] = e
    return out
