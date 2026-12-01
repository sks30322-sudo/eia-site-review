"""산줄기(신산경도): 대상지 통과 길이, 백두대간·정맥·기맥·지맥 최근접 이격거리."""
from __future__ import annotations

import re

from .. import config, gisio

CLASSES = ("백두대간", "정맥", "기맥", "지맥")
ALIASES = {"대간": "백두대간"}                  # 신산경도 '대분류' 값 → 프로그램 분류명
# 육상태양광 협의지침 '입지를 회피해야 할 지역': 능선 축에서 좌우 수평거리(m)
BUFFER_M = {"백두대간": 100, "정맥": 100, "기맥": 100, "지맥": 50}


def norm_cls(cls) -> str:
    c = str(cls or "").strip()
    return ALIASES.get(c, c)


def buffer_m(cls) -> int:
    return BUFFER_M.get(norm_cls(cls), BUFFER_M["지맥"])


def normalize(result: dict | None) -> dict:
    """분석 결과의 분류명을 통일하고 분류별 최근접을 다시 구한다 (이전 버전에서 저장한 사업 포함)."""
    r = dict(result or {})
    fix = lambda e: dict(e, cls=norm_cls(e.get("cls")))
    items = [fix(e) for e in r.get("items") or []]
    nearest = {norm_cls(k): fix(v) for k, v in (r.get("nearest") or {}).items() if v}
    for e in items:
        old = nearest.get(e["cls"])
        if old is None or e["dist_m"] < old["dist_m"]:
            nearest[e["cls"]] = e
    r.update(items=items, crossing=[fix(e) for e in r.get("crossing") or []],
             nearest={c: nearest.get(c) for c in CLASSES})
    return r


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
        cls = norm_cls(f.get(cfg["cls"]))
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
