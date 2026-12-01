"""하류 유하거리 판정 (상수원보호구역·취수장).

기준: 일반상수원 10km / 광역상수원 20km / 취수장 상류 15km·하류 1km (유하거리).
자동 산정 경로는 틀릴 수 있으므로 '해당없음'은 확실할 때만 쓴다.
  - 직선거리가 기준거리를 넘으면 해당없음 (유하거리는 직선거리보다 짧을 수 없다)
  - 경로가 기준거리까지 이어지고 확인 사유가 없는데 대상이 없으면 해당없음
  - 그 밖에는 확인 필요
상태: review(검토 필요) / clear(해당없음) / unknown(확인 필요). 유하거리를 쓸 수 없으면 None → 기존(직선거리) 문구.
"""
from __future__ import annotations

from ..analysis.flow import STATUS_OK, TAG

ZONE_LOCAL_M, ZONE_WIDE_M = 10000, 20000
INTAKE_UP_M, INTAKE_DOWN_M = 15000, 1000


def _km(m) -> str:
    return f"약 {m / 1000:.1f}km" if m >= 1000 else f"약 {int(round(m, -1))}m"


def usable(flow) -> bool:
    return bool(flow) and flow.get("status") == STATUS_OK


def judge_zone(flow, ws) -> dict | None:
    """ws: 보호지역 분석의 상수원보호구역(직선거리)."""
    if not usable(flow):
        return None
    straight = None if not ws or ws.get("error") else ws.get("dist_m")
    none_nearby = bool(ws) and not ws.get("error") and straight is None
    name = (ws or {}).get("name") or "상수원보호구역"
    if ws and ws.get("inside"):
        return {"status": "review", "flow_m": 0, "name": name, "text": f"검토 필요 ({name} 대상지 저촉)",
                "line": f"상수원보호구역({name}) 대상지 저촉"}
    if none_nearby or (straight is not None and straight > ZONE_WIDE_M):
        why = "반경 내 상수원보호구역 없음" if none_nearby else f"{name} 직선거리 {_km(straight)}"
        return {"status": "clear", "flow_m": None, "name": name, "text": f"해당없음 ({why})", "line": why}
    straight_txt = f"{name} 직선거리 {_km(straight)}" if straight is not None else "직선거리 확인 필요"
    if flow.get("zones_error"):
        return {"status": "unknown", "flow_m": None, "name": name,
                "text": f"확인 필요 (상수원보호구역 경계 조회 실패, {straight_txt})",
                "line": f"{straight_txt}, 유하거리 확인 필요"}
    first = next(iter(flow.get("zones") or []), None)
    if first and first["flow_m"] <= ZONE_WIDE_M:
        n, d = first["name"], first["flow_m"]
        extra = "" if d <= ZONE_LOCAL_M else ", 광역상수원 해당 여부 확인 필요"
        return {"status": "review", "flow_m": d, "name": n,
                "text": f"검토 필요 ({n} 하류방향 유하거리 {_km(d)}{extra}, {TAG})",
                "line": f"상수원보호구역({n}) 하류방향 유하거리 {_km(d)}{extra} ({TAG})"}
    if flow.get("length_m", 0) >= ZONE_WIDE_M and not flow.get("review"):
        return {"status": "clear", "flow_m": None, "name": name,
                "text": f"해당없음 (하류 20km 경로에 상수원보호구역 없음, {straight_txt}, {TAG})",
                "line": "하류 20km 경로에 상수원보호구역 없음"}
    if flow.get("length_m", 0) >= ZONE_WIDE_M:
        why = "하류 20km 자동 경로에서 만나지 않으나 경로 확인 필요"
    else:
        why = f"하류 {_km(flow.get('length_m', 0))}까지만 추적됨"
    return {"status": "unknown", "flow_m": None, "name": name, "text": f"확인 필요 ({why}, {straight_txt})",
            "line": f"{straight_txt}, 유하거리 확인 필요"}


def judge_intake(flow, location: str, intake_name: str) -> dict | None:
    """location: 사용자가 입력한 취수장 위치. 없으면 None(기존 직선거리 수동 입력 방식)."""
    location = (location or "").strip()
    if not location:
        return None
    info = (flow or {}).get("intake") if usable(flow) else None

    def out(status, text, line, flow_m=None, straight=None):
        return {"status": status, "text": text, "line": line, "flow_m": flow_m, "straight_m": straight}

    if not info or info.get("location") != location:
        why = "'분석 실행'의 하류 유하거리 항목을 다시 실행해야 함" if usable(flow) else "하류 유하거리 미산정"
        return out("unknown", f"확인 필요 ({why})", f"{intake_name} 유하거리 확인 필요")
    rel, d, s = info.get("relation"), info.get("flow_m"), info.get("straight_m")
    if rel == "error":
        return out("unknown", "확인 필요 (취수장 위치를 찾지 못함)", f"{intake_name} 위치 확인 필요")
    s_txt = f"직선거리 {_km(s)}" if s is not None else "직선거리 확인 필요"
    unsure = out("unknown", f"확인 필요 ({intake_name} {s_txt}, 유하거리 확인 필요)",
                 f"{intake_name} {s_txt}, 유하거리 확인 필요", straight=s)
    if rel == "far" or (s is not None and s > INTAKE_UP_M):
        return out("clear", f"해당없음 ({intake_name} {s_txt})", f"{intake_name} {s_txt}", straight=s)
    if rel == "down":
        text = f"대상지에서 {intake_name}까지 하류방향 유하거리 {_km(d)}"
        if d <= INTAKE_UP_M:
            return out("review", f"검토 필요 ({text}, {TAG})", f"{text} ({TAG})", d, s)
        return unsure if flow.get("review") else out("clear", f"해당없음 ({text}, {TAG})", text, d, s)
    if rel == "up":
        text = f"대상지가 {intake_name} 하류, 유하거리 {_km(d)}"
        if d <= INTAKE_DOWN_M:
            return out("review", f"검토 필요 ({text}, {TAG})", f"{text} ({TAG})", d, s)
        return out("clear", f"해당없음 ({text}, {TAG})", text, d, s)
    if rel == "none" and not flow.get("review"):
        return out("clear", f"해당없음 (하류 15km 경로에 {intake_name} 없음, {s_txt}, {TAG})",
                   f"하류 15km 경로에 {intake_name} 없음", straight=s)
    return unsure


def auto_hits(items) -> list[dict]:
    """기준 유하거리(대상지 하류 15km / 대상지가 시설 하류 1km) 이내 후보, 가까운 순."""
    limit = {"down": INTAKE_UP_M, "up": INTAKE_DOWN_M}
    hits = [i for i in items if i.get("relation") in limit and i.get("flow_m") is not None
            and i["flow_m"] <= limit[i["relation"]]]
    return sorted(hits, key=lambda i: i["flow_m"])


def judge_auto(flow) -> dict | None:
    """재난안전데이터 취·정수장 후보에 의한 판정.

    자료가 취수장·정수장을 구분하지 않고 2014년 취득분이라 '해당없음'(clear)은 내지 않는다.
    후보 조회를 하지 않았으면 None → 기존 문구.
    """
    auto = (flow or {}).get("intake_auto") if usable(flow) else None
    if not auto:
        return None

    def out(status, text, line, row, ox_text, item=None):
        return {"status": status, "text": text, "line": line, "row": row, "auto": True, "item": item,
                "flow_m": item.get("flow_m") if item else None,
                "straight_m": item.get("straight_m") if item else None, "name": ox_text}

    def place(i):
        return i["address"] + (" 인근" if i.get("approx") else "")

    if auto.get("error"):
        return out("unknown", "확인 필요 (취·정수장 자료 조회 실패)", "취·정수장 위치 확인 필요",
                   "확인 필요 (취·정수장 자료 조회 실패)", "취·정수장")
    source = f"재난안전데이터 {auto.get('year') or ''}년 자료".replace(" 년", "")
    hits = auto_hits(auto.get("items") or [])
    if hits:
        i = hits[0]
        way = "하류방향" if i["relation"] == "down" else "대상지가 시설 하류,"
        more = f" 외 {len(hits) - 1}곳" if len(hits) > 1 else ""
        dist = f"{way} 유하거리 {_km(i['flow_m'])}"
        return out("review", f"검토 필요 (취·정수장 {place(i)}{more}, {dist}, 취수장 여부 확인 필요)",
                   f"취·정수장({place(i)}{more}) {dist} (취수장 여부 확인 필요, {source}, {TAG})",
                   f"{place(i)}{more} 취·정수장, {dist} (취수장 여부 확인 필요)", "취·정수장", i)
    near = next(iter(auto.get("items") or []), None)
    missing = len(auto.get("unlocated") or []) + (auto.get("errors") or 0)
    if near:
        s = f"직선거리 {_km(near['straight_m'])}"
        label = "위치 확인분 중 최근접" if missing else "최근접"     # 위치를 못 찾은 시설이 더 가까울 수 있음
        return out("unknown", f"확인 필요 ({label} 취·정수장 {place(near)} {s}, 취수장 위치·유하거리 확인 필요)",
                   f"{label} 취·정수장({place(near)}) {s}, 취수장 위치 확인 필요",
                   f"{label} 취·정수장 {s}({place(near)}), 취수장 여부 확인 필요", "취·정수장", near)
    text = f"{source}에서 직선 15km 이내 취·정수장이 확인되지 않음" + (f"(위치 미확인 {missing}곳)" if missing else "")
    return out("unknown", f"확인 필요 ({text})", f"{text}, 취수장 위치 확인 필요", f"확인 필요 ({text})", "취·정수장")
