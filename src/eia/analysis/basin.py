"""수질오염총량 단위유역 / 팔당·대청호 특별대책지역(특대유역 근사)."""
from __future__ import annotations

from .. import config, gisio


def _containing(cfgs, p5186, radius=0.0):
    hits = []
    for cfg in cfgs:
        path = str(config.gis_path(cfg["path"]))
        if not gisio.layer_intersects(path, p5186.buffer(max(radius, 1)), cfg.get("crs")):
            continue
        for f in gisio.load_layer(cfg, p5186, radius):
            a = f.geom.intersection(p5186).area
            hits.append({"name": gisio.name_of(f, cfg.get("name")), "label": cfg["label"],
                         "share_pct": a / p5186.area * 100, "dist_m": f.geom.distance(p5186),
                         "_f": f, "_cfg": cfg})
    return hits


def load_basins(p5186, radius):
    return _containing(config.layer("basins"), p5186, radius)


def analyze(p5186, p4326=None) -> dict:
    hits = [h for h in _containing(config.layer("basins"), p5186) if h["share_pct"] > 0.01]
    hits.sort(key=lambda h: -h["share_pct"])
    units = [{"name": h["name"], "label": h["label"], "share_pct": round(h["share_pct"], 1)} for h in hits]
    sp = _containing(config.layer("special"), p5186, 20000)
    sp_in = [h for h in sp if h["share_pct"] > 0.01]
    sp_near = sorted(sp, key=lambda h: h["dist_m"])
    return {
        "units": units,
        "main": units[0] if units else None,
        "special_in": [{"name": h["name"], "label": h["label"]} for h in sp_in],
        "special_nearest": ({"label": sp_near[0]["label"], "dist_m": round(sp_near[0]["dist_m"])}
                            if sp_near else None),
    }
