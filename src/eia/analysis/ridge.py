"""산줄기(신산경도): 대상지 통과 길이, 백두대간·정맥·지맥 최근접 이격거리."""
from __future__ import annotations

import re

from .. import config, gisio

CLASSES = ("백두대간", "정맥", "지맥")


def clean(name: str) -> str:
    return re.sub(r"-\d+$", "", (name or "").strip())


def load(p5186, radius=None):
    cfg = config.layer("ridge")
    return gisio.load_layer(cfg, p5186, radius or config.radius("ridge")), cfg


def analyze(p5186, p4326=None) -> dict:
    feats, cfg = load(p5186)
    by_name: dict[str, dict] = {}
    for f in feats:
        name = clean(gisio.name_of(f, cfg["name"])) or "(무명)"
        cls = str(f.get(cfg["cls"], "")).strip()
        d = f.geom.distance(p5186)
        inter = f.geom.intersection(p5186).length if d == 0 else 0.0
        e = by_name.setdefault(name, {"name": name, "cls": cls, "dist_m": d, "cross_m": 0.0})
        e["dist_m"] = min(e["dist_m"], d)
        e["cross_m"] += inter
    items = sorted(by_name.values(), key=lambda x: x["dist_m"])
    for e in items:
        e["dist_m"] = round(e["dist_m"])
        e["cross_m"] = round(e["cross_m"])
    nearest = {}
    for c in CLASSES:
        cand = [e for e in items if e["cls"] == c]
        nearest[c] = cand[0] if cand else None
    crossing = [e for e in items if e["cross_m"] > 0]
    return {"crossing": crossing, "nearest": nearest, "items": items[:15],
            "radius_m": config.radius("ridge")}
