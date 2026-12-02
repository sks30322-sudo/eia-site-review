"""하류 유하거리 판정 (상수원보호구역·취수장).

기준: 일반상수원 10km / 광역상수원 20km / 취·정수장 15km (대상지 하류 유하거리).
같은 수계에서 대상지의 하류에 있는 경우만 유하거리를 보고, 직선거리는 문구에 쓰지 않는다.
  - 상수원보호구역: 대상지 경계에서 보호구역 경계까지 하천중심선 거리
  - 취·정수장: 대상지 경계에서 시설 주소 필지 중심까지 하천중심선 거리 (취수장·정수장을 구분하지 않음)
하류 경로에서 만나지 않으면(하류에 없으면) 경로·위치 확인 문구 없이 '해당없음'으로 쓴다.
조회·산정 자체가 실패한 경우만 '확인 필요'.
상태: review(검토 필요) / clear(해당없음) / unknown(확인 필요). 유하거리를 쓸 수 없으면 None → 기존(직선거리) 문구.
"""
from __future__ import annotations

from ..analysis.flow import STATUS_OK, TAG

ZONE_LOCAL_M, ZONE_WIDE_M = 10000, 20000
INTAKE_DOWN_M = 15000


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
        why = "반경 내 상수원보호구역 없음" if none_nearby else "하류 20km 이내 상수원보호구역 없음"
        return {"status": "clear", "flow_m": None, "name": name, "text": f"해당없음 ({why})", "line": why}
    if flow.get("zones_error"):
        return {"status": "unknown", "flow_m": None, "name": name,
                "text": "확인 필요 (상수원보호구역 경계 조회 실패)", "line": "상수원보호구역 유하거리 확인 필요"}
    first = next(iter(flow.get("zones") or []), None)
    if first and first["flow_m"] <= ZONE_WIDE_M:
        n, d = first["name"], first["flow_m"]
        extra = "" if d <= ZONE_LOCAL_M else ", 광역상수원 해당 여부 확인 필요"
        return {"status": "review", "flow_m": d, "name": n,
                "text": f"검토 필요 ({n} 하류방향 유하거리 {_km(d)}{extra}, {TAG})",
                "line": f"상수원보호구역({n}) 하류방향 유하거리 {_km(d)}{extra} ({TAG})"}
    why = "하류 20km 이내 상수원보호구역 없음"
    return {"status": "clear", "flow_m": None, "name": name, "text": f"해당없음 ({why})", "line": why}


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
    if rel == "down" and d is not None and d <= INTAKE_DOWN_M:
        text = f"대상지에서 {intake_name}까지 하류방향 유하거리 {_km(d)}"
        return out("review", f"검토 필요 ({text}, {TAG})", f"{text} ({TAG})", d, s)
    why = f"하류 {INTAKE_DOWN_M // 1000}km 이내 {intake_name} 없음"       # 하류가 아니거나 기준 밖
    return out("clear", f"해당없음 ({why})", why, straight=s)


def auto_hits(items) -> list[dict]:
    """대상지 하류 15km(유하거리) 이내 후보, 가까운 순. 상류에 있는 시설은 보지 않는다."""
    hits = [i for i in items if i.get("relation") == "down" and i.get("flow_m") is not None
            and i["flow_m"] <= INTAKE_DOWN_M]
    return sorted(hits, key=lambda i: i["flow_m"])


def judge_auto(flow) -> dict | None:
    """재난안전데이터 취·정수장(취수장·정수장 구분 없음)에 의한 판정.

    시설 주소 필지 중심까지의 하류방향 유하거리만 본다. 직선거리는 쓰지 않는다.
    하류에 후보가 없으면 위치 미확인·경로 확인 문구 없이 '해당없음'.
    후보 조회를 하지 않았으면 None → 기존 문구.
    """
    auto = (flow or {}).get("intake_auto") if usable(flow) else None
    if not auto:
        return None

    def out(status, text, line, row, item=None):
        return {"status": status, "text": text, "line": line, "row": row, "auto": True, "item": item,
                "flow_m": item.get("flow_m") if item else None, "straight_m": None, "name": "취·정수장"}

    def place(i):
        return i["address"] + (" 인근" if i.get("approx") else "")

    if auto.get("error"):
        t = "확인 필요 (취·정수장 자료 조회 실패)"
        return out("unknown", t, "취·정수장 유하거리 확인 필요", t)
    source = f"재난안전데이터 {auto.get('year') or ''}년 자료".replace(" 년", "")
    items = auto.get("items") or []
    hits = auto_hits(items)
    if hits:
        i = hits[0]
        more = f" 외 {len(hits) - 1}곳" if len(hits) > 1 else ""
        dist = f"하류방향 유하거리 {_km(i['flow_m'])}"
        return out("review", f"검토 필요 (취·정수장 {place(i)}{more}, {dist}, {TAG})",
                   f"취·정수장({place(i)}{more}) {dist} ({source}, {TAG})",
                   f"{place(i)}{more} 취·정수장, {dist}", i)
    why = f"하류 {INTAKE_DOWN_M // 1000}km 이내 취·정수장 없음"
    t = f"해당없음 ({why})"
    return out("clear", t, why, t)
