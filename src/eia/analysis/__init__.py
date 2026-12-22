"""분석 실행기. 각 항목 결과는 JSON 직렬화 가능한 dict."""
from __future__ import annotations

import traceback

from .. import config
from ..parcel import to_work

STEPS = [
    ("eco", "생태자연도"),
    ("landuse", "용도지역·지역지구"),
    ("ridge", "산줄기"),
    ("basin", "수질오염총량 단위유역"),
    ("protect", "보호지역 이격거리"),
    ("water", "하천·저수지"),
    ("flow", "하류 유하거리"),
    ("forest", "임상도"),
    ("slope", "경사도"),
    ("landslide", "산사태위험지도"),
]


def run(parcel4326, steps=None, progress=None, prev: dict | None = None, opts: dict | None = None) -> dict:
    """steps: 실행할 항목 키 목록(None이면 전체). prev의 다른 항목은 유지."""
    from . import basin, eco, flow, forest, landslide, landuse, protect, ridge, slope, water
    mods = dict(eco=eco, landuse=landuse, ridge=ridge, basin=basin, protect=protect, water=water, flow=flow, forest=forest,
                slope=slope, landslide=landslide)
    p = to_work(parcel4326)
    out = dict(prev or {})
    todo = [s for s in STEPS if steps is None or s[0] in steps]
    for n, (key, title) in enumerate(todo):
        if progress:
            note = " (이 PC에서 처음이면 몇 분 걸립니다)" if key == "flow" else ""
            progress(n / len(todo), f"{title} 분석 중…{note}")
        try:
            out[key] = (mods[key].analyze(p, parcel4326, opts=opts) if key in ("slope", "flow")
                        else mods[key].analyze(p, parcel4326))
        except Exception as e:
            out[key] = {"error": config.mask(f"{type(e).__name__}: {e}"),
                        "trace": config.mask(traceback.format_exc()[-1500:])}
    if progress:
        progress(1.0, "분석 완료")
    return out
