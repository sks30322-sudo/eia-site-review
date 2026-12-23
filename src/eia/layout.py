"""쪽 배치 기준값 (hwpunit, 1mm ≈ 283). 세 양식(일반사업·골프장·육상태양광) 공통: A4, 본문 45,640 × 66,616.

- 생태자연도: 한 쪽에 꽉 차게
- 위치도: 한 쪽 (캡션 없음, 짝이 되는 도면이 없어 전체 크기 유지)
- 그 외 도면: 한 쪽에 2개
지도 이미지는 이 상자 비율로 그리고, hwpx 그림은 상자 크기와 똑같이 넣는다(여백 없음).
"""
BODY_H = 66616          # 본문 높이 = 용지 84,188 − 위·아래 여백 − 머리말·꼬리말
TEXT_W = 45640          # 본문 폭
BOX_W = 45355           # 도면 표(그림 칸) 폭
HEAD = 1800             # 제목 문단 1줄 + 문단 간격
CAP = 3000              # 캡션 행 (2줄)
GAP = 900               # 두 도면 사이 간격
SAFE = 1500             # 한글 실제 조판 오차 여유
FUDGE = 2000            # 도면 1개당 문단 간격·표 바깥 여백 여유 (양식 실측 기준)
TABLE_SAFE = 3000       # 표 한 쪽 맞춤 여유

FULL_H = BODY_H - HEAD - CAP - SAFE                         # 생태자연도
LOC_H = BODY_H - HEAD - SAFE                                # 위치도 (캡션 없음)
HALF_H = (BODY_H - 2 * (HEAD + CAP) - GAP - SAFE) // 2      # 한 쪽 2개


ZONING_H = 33000                                            # 용도지역 현황 쪽의 도면 칸 높이 (예시 양식 실측)
ZONING_ASPECT = BOX_W / ZONING_H


def box_h(key: str) -> int:
    return {"eco": FULL_H, "loc": LOC_H}.get(key, HALF_H)


def aspect(key: str) -> float:
    """지도 이미지 가로/세로 비율 (그림 상자와 같게)."""
    return BOX_W / box_h(key)
