"""분석 → 지도 → 문구 → hwpx 일괄 실행 (UI와 CLI 공용)."""
from __future__ import annotations

from . import analysis, config, maps
from .hwpx import build
from .maps.layers import Ctx
from .parcel import area_m2
from .project import Project
from .rules import make_content


def run_analysis(pj: Project, steps=None, progress=None):
    pj.analysis = analysis.run(pj.geom, steps, progress, prev=pj.analysis, opts=pj.manual)
    if not pj.area_m2:
        pj.area_m2 = round(area_m2(pj.geom))
    return pj.analysis


def run_maps(pj: Project, keys=None, progress=None):
    ctx = Ctx(pj.geom, pj.analysis, pj.map_dir, pj.manual)
    r = maps.render_all(ctx, pj.map_settings, keys or maps.maps_for(pj.project_type), progress)
    pj.maps.update(r["paths"])
    return r


def default_map_settings(pj: Project) -> dict:
    return maps.default_settings(Ctx(pj.geom, pj.analysis, pj.map_dir))


def make(pj: Project):
    pj.content = make_content(pj.info(), pj.analysis, pj.manual)
    return pj.content


def build_hwpx(pj: Project, out=None):
    if pj.content is None:
        make(pj)
    needed = {k: pj.maps.get(k) for k in maps.maps_for(pj.project_type)}       # 유형에 필요한 지도만
    return build(config.template_path(pj.project_type), pj.content, needed, out or pj.hwpx_path, pj.project_type)


def missing_maps(pj: Project) -> list[str]:
    import os
    return [k for k in maps.maps_for(pj.project_type) if not pj.maps.get(k) or not os.path.exists(pj.maps[k])]
