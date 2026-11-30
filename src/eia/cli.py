"""명령줄 실행.

예) python -m eia.cli --site "○○면 ○○리" --address "○○도 ○○시 ○○면 ○○리 산00-0"
    python -m eia.cli --site 신현리 --shp "1. 대상지 자료/신현리 자연장/대상지.shp" --address "경기도 광주시 신현동 ..."
    python -m eia.cli --site "○○면 ○○리" --only build      (저장된 project.json 재사용)
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from . import parcel, pipeline
from .project import Project


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    ap.add_argument("--address", action="append", default=[], help="지번 주소(여러 번 지정 가능)")
    ap.add_argument("--shp")
    ap.add_argument("--geojson")
    ap.add_argument("--zoning", default="")
    ap.add_argument("--date", default="")
    ap.add_argument("--only", choices=["analysis", "maps", "build"], help="해당 단계부터만 실행")
    ap.add_argument("--out")
    ap.add_argument("--refresh-text", action="store_true", help="저장된 편집 문구를 버리고 규칙으로 다시 생성")
    a = ap.parse_args(argv)
    t0 = time.time()
    log = lambda f, m: print(f"  [{f:4.0%}] {m}  ({time.time() - t0:.0f}s)", flush=True)  # noqa: E731

    try:
        pj = Project.load(a.site)
        print("project.json 불러옴")
    except FileNotFoundError:
        pj = Project(site=a.site)
    if a.address:
        pj.address = a.address[0]
        pj.addresses = a.address
    if a.zoning:
        pj.zoning = a.zoning
    if a.date:
        pj.date = a.date
    if a.shp:
        pj.set_geom(parcel.from_shp(a.shp))
    elif a.geojson:
        pj.set_geom(parcel.from_geojson(a.geojson))
    elif a.address and (pj.parcel is None or a.only is None):
        g, _ = parcel.from_addresses(pj.addresses)
        pj.set_geom(g)
    if pj.parcel is None:
        ap.error("대상지 폴리곤이 없습니다 (--address / --shp / --geojson)")

    stage = a.only or "analysis"
    if stage == "analysis":
        print("▶ 분석")
        pipeline.run_analysis(pj, progress=log)
        for k, v in pj.analysis.items():
            if isinstance(v, dict) and v.get("error"):
                print(f"  ! {k}: {v['error']}")
        pj.save()
    if stage in ("analysis", "maps"):
        print("▶ 지도")
        r = pipeline.run_maps(pj, progress=log)
        for k, e in r["errors"].items():
            print(f"  ! {k}: {e}")
        pj.save()
    print("▶ 문구·hwpx")
    if stage != "build" or pj.content is None or a.refresh_text:
        pipeline.make(pj)
    res = pipeline.build_hwpx(pj, a.out)
    pj.save()
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
