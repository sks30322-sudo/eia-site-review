"""임상도(1:5,000 gdb) 수종·영급·경급 비율 (기존 fr.py 일반화)."""
from __future__ import annotations

import collections
import hashlib
import pickle

import pyogrio
from shapely import wkb

from .. import config, gisio

FIELDS = ["FRTP_NM", "KOFTR_NM", "AGCLS_NM", "DMCLS_NM", "DNST_NM"]
NONFOREST = "무립목지/비산림"


def _gdb():
    return str(config.gis_path(config.layer("forest_gdb")))


def load(p5186, margin=3000):
    """대상지+margin 범위 임상도 피처 [(geom5186, attrs)] — 캐시 사용."""
    key = hashlib.md5((p5186.wkb_hex + str(margin)).encode()).hexdigest()[:16]
    cache = config.cache_dir("forest") / f"{key}.pkl"
    if cache.exists():
        return pickle.loads(cache.read_bytes())
    gdb = _gdb()
    info = pyogrio.read_info(gdb)
    crs = info.get("crs") or "EPSG:5179"
    bb = gisio.bbox_in_layer(p5186, margin, crs)
    meta, _fids, geoms, data = pyogrio.raw.read(gdb, bbox=bb)
    fields = list(meta["fields"])
    rows = []
    for i in range(len(geoms)):
        if geoms[i] is None:
            continue
        g = gisio.reproject(wkb.loads(geoms[i]), crs, gisio.WORK_CRS)
        if not g.is_valid:
            g = g.buffer(0)
        rows.append((g, {f: data[k][i] for k, f in enumerate(fields) if f in FIELDS}))
    cache.write_bytes(pickle.dumps(rows))
    return rows


def analyze(p5186, p4326=None) -> dict:
    rows = load(p5186)
    tot = p5186.area
    stats = {k: collections.Counter() for k in FIELDS}
    covered = 0.0
    for g, a in rows:
        x = g.intersection(p5186).area
        if x <= 0:
            continue
        covered += x
        for k in FIELDS:
            v = a.get(k)
            stats[k][v if v not in (None, "") else NONFOREST] += x
    pct = {k: {str(n): round(v / tot * 100, 1) for n, v in c.most_common()} for k, c in stats.items()}
    return {
        "type": pct["FRTP_NM"],          # 임상(침엽/활엽/혼효)
        "species": pct["KOFTR_NM"],      # 수종
        "age": pct["AGCLS_NM"],          # 영급
        "diameter": pct["DMCLS_NM"],     # 경급
        "density": pct["DNST_NM"],
        "uncovered_pct": round(max(tot - covered, 0) / tot * 100, 1),
    }
