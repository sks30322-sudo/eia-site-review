"""한국농어촌공사 저수지 시설제원 CSV(NAS) → 수치지형도 저수지 도형에 유효저수량 연결.

CSV에는 좌표가 없고 이름이 짧다('동천'). 엉뚱한 값이 붙지 않게 아래 세 조건을 모두 만족하는
후보가 정확히 1건일 때만 연결한다.
  1) 행정구역: 도형 위치의 필지 주소(V-World)와 CSV 소재지의 시·군·구와 읍·면·동이 같다
  2) 이름: 도형 이름에서 '저수지' 등을 뺀 이름이 CSV 시설명과 같다 (앞에 읍·면 이름이 붙은 경우 포함)
  3) 면적: 도형 면적 / CSV 만수면적이 AREA_RATIO 범위
연결되지 않으면 유효저수량은 '확인 필요'로 남는다.
"""
from __future__ import annotations

import csv
import io
import re
from functools import lru_cache

from .. import config, gisio, vworld

AREA_RATIO = (0.4, 2.5)      # 수치지형도 수면은 상류 습지·수로까지 그려져 만수면적보다 큰 경우가 많음
SUFFIX = re.compile(r"(저수지|소류지|방죽|호수|저수|지|제|못|호)$")


def spec_file() -> str | None:
    """NAS의 시설제원 CSV (여러 개면 파일 이름의 날짜가 가장 늦은 것)."""
    files = config.gis_files(config.layer("lake").get("spec_globs") or [])
    return sorted(files)[-1] if files else None


@lru_cache(maxsize=4)
def _load(path: str) -> tuple:
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("저수지 CSV 인코딩을 읽을 수 없습니다")
    rows = list(csv.DictReader(io.StringIO(text)))
    need = {"시설명", "소재지", "만수면적", "유효저수량"}
    if not rows or not need <= set(rows[0]):
        raise ValueError(f"저수지 CSV에 필요한 열이 없습니다: {', '.join(sorted(need))}")
    return tuple(rows)


def rows() -> tuple:
    path = spec_file()
    return _load(path) if path else ()


def _num(v) -> float:
    try:
        return float(str(v).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def province(s: str) -> set[str]:
    """시·도 이름 → 약칭 집합. '전라남도'·'전남광주통합특별시'(2026 통합)·'전북특별자치도' 등을 같은 키로."""
    s = (s or "").strip()
    if "통합" in s and len(s) >= 4:
        return {s[:2], s[2:4]}
    if len(s) >= 3 and s[1] in "라상청":
        return {s[0] + s[2]}
    return {s[:2]}


def _compact(s) -> str:
    return re.sub(r"\s+|\(.*?\)", "", s or "")


def name_matches(shape_name: str, spec_name: str, emd: str) -> bool:
    """'동천저수지'~'동천', '영인상성저수지'~'상성'(영인면)."""
    a, b = _compact(shape_name), _compact(spec_name)
    if not a or not b:
        return False
    bases = {a, SUFFIX.sub("", a)}
    names = {b, SUFFIX.sub("", b) or b}
    town = emd[:-1] if len(emd) > 2 else emd
    return any(x == n or (town and x == town + n) for x in bases for n in names)


def match(shape_name: str, area_m2: float, parcel_addr: str, table=None) -> dict | None:
    """도형 1개 → {'eff_1000m3', 'code', 'spec_name'} 또는 None (후보가 0건이거나 2건 이상)."""
    where = (parcel_addr or "").split()
    if len(where) < 3:
        return None
    hits = []
    for r in (rows() if table is None else table):
        loc = str(r.get("소재지", "")).split()
        if len(loc) < 3 or not province(loc[0]) & province(where[0]):
            continue
        common = set(loc[1:]) & set(where[1:])
        city = {t for t in common if t.endswith(("시", "군", "구"))}
        town = [t for t in common if t.endswith(("읍", "면", "동", "가"))]
        if not city or not town or not name_matches(shape_name, r.get("시설명", ""), town[0]):
            continue
        full = _num(r.get("만수면적")) * 1e4           # ha → ㎡
        if not full or not AREA_RATIO[0] <= area_m2 / full <= AREA_RATIO[1]:
            continue
        hits.append(r)
    if len(hits) != 1:
        return None
    eff = _num(hits[0].get("유효저수량"))               # 천㎥
    return {"eff_1000m3": eff, "code": hits[0].get("표준코드"), "spec_name": hits[0].get("시설명")} if eff > 0 else None


def parcel_address(geom5186) -> str:
    """도형 안 한 점의 필지 주소 (시·도 ~ 리)."""
    pt = gisio.reproject(geom5186.representative_point(), gisio.WORK_CRS, "EPSG:4326")
    feats = vworld.get_features("LP_PA_CBND_BUBUN", f"POINT({pt.x} {pt.y})", size=3)
    return str(feats[0]["properties"].get("addr", "")) if feats else ""


def lookup(shape_name: str, geom5186) -> dict | None:
    if not rows():
        return None
    return match(shape_name, geom5186.area, parcel_address(geom5186))
