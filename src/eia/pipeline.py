"""분석 → 지도 → 문구 → hwpx 일괄 실행 (UI와 CLI 공용)."""
from __future__ import annotations

import os

from . import analysis, config, maps
from .hwpx import build
from .maps.layers import Ctx
from .parcel import area_m2
from .project import Project
from .rules import make_content


def fill_zoning(pj: Project, force: bool = False) -> str:
    """V-World 용도지역도로 용도지역을 채운다. 직접 입력한 값은 force 가 아니면 덮어쓰지 않는다. 실패 시 메시지."""
    from .analysis import zoning
    if pj.zoning and not force and not pj.manual.get("zoning_auto"):
        return ""
    try:
        txt = zoning.text(zoning.lookup(pj.geom))
    except Exception as e:
        return "용도지역 조회 실패: " + config.mask(str(e))[:120]
    if not txt:
        return "V-World 용도지역도에서 대상지의 용도지역을 찾지 못했습니다"
    pj.zoning, pj.manual["zoning_auto"] = txt, True
    return ""


def run_analysis(pj: Project, steps=None, progress=None):
    flags = {k: v for k, v in ((pj.analysis or {}).get("water") or {}).items()
             if k in ("map_stale", "reservoir_corrected")}      # 수계 분석을 다시 해도 옛 수계도·안내 표시는 유지
    pj.analysis = analysis.run(pj.geom, steps, progress, prev=pj.analysis, opts=pj.manual)
    if flags and isinstance(pj.analysis.get("water"), dict):
        pj.analysis["water"].update(flags)
    if not pj.area_m2:
        pj.area_m2 = round(area_m2(pj.geom))
    fill_zoning(pj)
    if steps is None or "flow" in steps:
        draw_flow_check(pj)
    return pj.analysis


def draw_flow_check(pj: Project):
    """하류 유하경로 확인용 지도. 실패해도 분석 결과는 유지한다."""
    fl = (pj.analysis or {}).get("flow") or {}
    if not fl.get("path"):
        return
    try:
        from .maps.layers import draw_flow_check as draw
        pj.map_dir.mkdir(parents=True, exist_ok=True)
        fl["map"] = draw(pj.geom, fl, pj.map_dir / "유하경로_확인.jpg")
        fl.pop("map_error", None)
    except Exception as e:
        fl["map_error"] = config.mask(str(e))[:150]


def run_maps(pj: Project, keys=None, progress=None):
    ctx = Ctx(pj.geom, pj.analysis, pj.map_dir, pj.manual)
    r = maps.render_all(ctx, pj.map_settings, keys or maps.maps_for(pj.project_type), progress)
    pj.maps.update(r["paths"])
    pj.map_style.update({k: maps.MAP_STYLE for k in r["paths"]})
    r["notes"] = {}
    if "eco" in r["paths"]:
        from .analysis import eco
        if eco.last_map_source.startswith("NAS"):
            r["notes"]["eco"] = "생태자연도 API 서버가 응답하지 않아 NAS 자료로 그렸습니다. " + eco.last_map_source[7:][:120]
    if "water" in r["paths"] and isinstance((pj.analysis or {}).get("water"), dict):
        pj.analysis["water"].pop("map_stale", None)
    return r


def default_map_settings(pj: Project) -> dict:
    return maps.default_settings(Ctx(pj.geom, pj.analysis, pj.map_dir))


def make(pj: Project):
    pj.content = make_content(pj.info(), pj.analysis, pj.manual)
    return pj.content


def build_hwpx(pj: Project, out=None):
    if pj.content is None:
        make(pj)
    notes = []
    # '1. 용도지역 현황': 이전 버전 프로젝트에는 분석·문구·도면이 없으므로 hwpx 만들 때 채운다
    try:
        if "landuse" not in (pj.analysis or {}):
            run_analysis(pj, ["landuse"])
        if not (pj.content or {}).get("zoning") or pj.content["zoning"].get("national", [""])[0].startswith("○ 확인 필요"):
            from .rules.engine import zoning_content
            pj.content["zoning"] = zoning_content((pj.analysis or {}).get("landuse"))
        if "zoning" in maps.maps_for(pj.project_type) and not (pj.maps.get("zoning") and os.path.exists(pj.maps["zoning"])):
            err = run_maps(pj, keys=["zoning"])["errors"].get("zoning")
            if err:
                notes.append("용도지역도를 그리지 못했습니다: " + config.mask(err)[:150])
    except Exception as e:
        notes.append("용도지역 현황 준비 실패: " + config.mask(str(e))[:150])
    wat = (pj.analysis or {}).get("water") or {}
    if wat.get("map_stale") and "water" in maps.maps_for(pj.project_type) and pj.maps.get("water"):
        try:                                      # 옛 범례('저수지·호소')가 든 수계도를 다시 작성
            err = run_maps(pj, keys=["water"])["errors"].get("water")
        except Exception as e:
            err = str(e)
        if err:
            notes.append("수계도를 다시 그리지 못함 — 옛 범례의 '저수지·호소'는 하천 수면입니다. ③에서 다시 그려 주세요: "
                         + config.mask(err))
        else:
            wat.pop("map_stale", None)
    old = stale_maps(pj)
    if old:                                       # 이전 버전 방식으로 그린 도면은 다시 그린다
        try:
            errs = run_maps(pj, keys=old)["errors"]
        except Exception as e:
            errs = {k: str(e) for k in old}
        for k, e in errs.items():
            notes.append(f"{maps.MAP_TITLES.get(k, k)} 도면을 새 방식으로 다시 그리지 못해 이전 도면을 넣었습니다: "
                         + config.mask(str(e))[:120])
    needed = {k: pj.maps.get(k) for k in maps.maps_for(pj.project_type)}       # 유형에 필요한 지도만

    def redraw_zoning(aspect):
        return maps.render(Ctx(pj.geom, pj.analysis, pj.map_dir, pj.manual), "zoning", pj.map_settings, aspect)

    res = build(config.template_path(pj.project_type), pj.content, needed, out or pj.hwpx_path, pj.project_type,
                redraw_zoning)
    res["warnings"] = notes + res["warnings"]
    wat.pop("reservoir_corrected", None)          # 보정된 문구로 새 hwpx를 만들었으므로 안내 종료
    return res


def stale_maps(pj: Project) -> list[str]:
    """이전 버전 방식으로 그린(또는 그린 방식 기록이 없는) 도면."""
    import os
    return [k for k in maps.maps_for(pj.project_type)
            if pj.maps.get(k) and os.path.exists(pj.maps[k]) and (pj.map_style or {}).get(k, 0) < maps.MAP_STYLE]


def missing_maps(pj: Project) -> list[str]:
    import os
    return [k for k in maps.maps_for(pj.project_type) if not pj.maps.get(k) or not os.path.exists(pj.maps[k])]
