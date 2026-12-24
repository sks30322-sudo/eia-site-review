"""환경입지검토서 자동작성 — Streamlit 화면.

실행: run.bat  (또는 .venv\\Scripts\\streamlit run app.py)
"""
from __future__ import annotations

import datetime as dt
import glob
import os
from pathlib import Path

import pandas as pd
import streamlit as st

from eia import config, parcel, pipeline, updater
from eia.maps.layers import MAP_TITLES, MAPS, format_percent, parse_percent
from eia.project import BAD_CHARS, PROJECT_TYPES, Project
from eia.rules.engine import lake_dist

st.set_page_config(page_title="환경입지검토서 작성", page_icon=str(Path(__file__).resolve().parent / "icon.png"), layout="wide")

# 페이지 언어를 한국어로 표시하고 번역 제안 차단 (Streamlit 기본값 lang="en" 때문에 Edge가 번역을 제안함)
import streamlit.components.v1 as _components  # noqa: E402

_components.html("""<script>
const d = window.parent.document;
d.documentElement.lang = 'ko';
d.documentElement.setAttribute('translate', 'no');
d.documentElement.classList.add('notranslate');
if (!d.querySelector('meta[name="google"]')) {
  const m = d.createElement('meta'); m.name = 'google'; m.content = 'notranslate'; d.head.appendChild(m);
}
</script>""", height=0)

# 화면 모양 (색상·글꼴은 .streamlit/config.toml)
st.html(Path(__file__).resolve().parent / "style.css")


SHP_HELP = """
**올리는 파일**
- 이름이 같은 **.shp · .shx · .dbf · .prj** 를 한 번에 선택합니다. 대상지는 **한 세트씩** 올립니다.

**좌표계**
- **EPSG:5186(중부원점, GRS80)** 을 권장합니다. 다른 좌표계도 올바른 **.prj** 가 있으면 자동 변환합니다.
- **.prj 가 없으면 EPSG:5186 으로 간주**합니다. 실제 좌표계가 다르면 위치가 크게 틀립니다.
- 옛 지적 좌표계(Bessel)는 수백 m 어긋날 수 있으므로 **5186 으로 변환해서** 올립니다.
- QGIS 변환: 원본 좌표계를 확인한 뒤 **내보내기 → 객체를 다른 이름으로 저장 → EPSG:5186**
  (좌표계 설정만 바꾸면 좌표값은 변환되지 않습니다.)

**도형**
- **폴리곤(면)만** 사용합니다. 선·점은 안 되며, CAD 선은 닫힌 상태를 확인해 면으로 변환합니다.
- 파일의 **모든 도형을 하나의 대상지로 합칩니다.** 참고 도형·다른 사업지는 지우고 올립니다.
- 제척지는 별도 도형이 아니라 **대상지 면에서 빼서 구멍**으로 만듭니다.

**불러온 뒤 확인** — 좌표계나 도형이 틀려도 **경고가 나오지 않을 수 있습니다.**
- 지도에서 경계가 실제 위치의 도로·지형과 맞는지 확대해 확인합니다.
- 면적이 0이 아니고 계획 면적과 비슷한지 확인합니다. 인허가 면적을 쓰려면 직접 수정하고 **저장**합니다.
"""


def intake_candidates(auto):
    """재난안전데이터 취·정수장 후보 목록과 '취수장으로 지정'."""
    from eia.rules.flow_rules import auto_hits
    if auto.get("error"):
        st.warning("취·정수장 자료를 조회하지 못했습니다: " + auto["error"])
        return
    items = auto.get("items") or []
    st.markdown(f"**취·정수장 후보 (재난안전데이터 {auto.get('year', '')}년 자료):** 주변 {len(items)}곳 조회, "
                f"대상지 하류 15km(유하거리) 이내 {len(auto_hits(items))}곳")
    st.caption("취수장과 정수장을 **구분하지 않고** 모두 '취·정수장'으로 봅니다. 같은 수계에서 대상지 **하류**에 있는 시설만 "
               "대상지 경계에서 **시설 주소 지적 필지의 중심**까지 하천중심선을 따라 잰 유하거리로 판정합니다. 직선거리는 쓰지 않습니다.")
    if auto.get("stale"):
        st.warning("API 를 갱신하지 못해 이 PC에 저장된 이전 목록을 사용했습니다.")
    if not items:
        return
    rel = {"down": "대상지 하류", "up": "대상지 상류(제외)", "none": "하류 경로에 없음", "unknown": "확인 불가"}
    st.dataframe([{"주소": i["address"],
                   "경로와의 관계": rel.get(i.get("relation"), "-"),
                   "유하거리(km)": None if i.get("flow_m") is None else round(i["flow_m"] / 1000, 1),
                   "위치": "근사(필지 확인 불가)" if i.get("approx") else "필지 중심"} for i in items],
                 use_container_width=True, hide_index=True)
    p = pj()
    st.caption("지정하면 **그 시설 하나만** 취수장으로 보고 판정합니다(다른 후보는 판정에서 빠짐). "
               "자동 후보로 되돌리려면 ② 분석 옵션의 취수장 위치를 지우고 다시 분석하세요.")
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    pick = c1.selectbox("실제 취수장으로 확인한 시설", range(len(items)), index=None, placeholder="선택",
                        format_func=lambda n: items[n]["address"], key=f"intake_pick_{p.site}")
    if c2.button("취수장 위치로 지정", disabled=pick is None, use_container_width=True, key=f"intake_set_{p.site}"):
        lon, lat = items[pick]["lonlat"]
        p.manual["intake_location"] = f"{lat:.6f}, {lon:.6f}"
        p.manual["intake_name"] = f"{items[pick]['address']} 취수장"
        p.save()
        st.toast("취수장 위치로 지정했습니다. 정확한 취수 지점의 좌표를 알면 고친 뒤 '하류 유하거리'를 다시 분석하세요.")
        st.rerun()


def flow_panel(fl):
    """② 하류 유하거리 결과와 경로 확인 지도."""
    if not fl or fl.get("error"):
        return
    st.subheader("하류 유하거리 (하천중심선)")
    if fl.get("status") != "산정":
        st.info(f"확인 필요: {fl.get('status')}")
        return
    st.markdown(f"하류 추적 **{fl['length_m'] / 1000:,.1f}km** "
                f"(시작 구간 직선 {fl['approach_m']:,}m + 하천 {fl['river_m'] / 1000:,.1f}km, "
                f"끊긴 곳 연결 {fl['joins']['count']}회·합 {fl['joins']['total_m']:,}m)")
    if fl.get("names"):
        st.markdown("**경유 하천(누적 유하거리):** " + " → ".join(
            f"{n['name']} {n['from_m'] / 1000:.1f}\\~{n['to_m'] / 1000:.1f}km" for n in fl["names"]))
    if fl.get("zones_error"):
        st.warning(fl["zones_error"])
    elif fl.get("zones"):
        st.markdown("**상수원보호구역:** " + ", ".join(
            f"{z['name']} 유하거리 {z['flow_m'] / 1000:.1f}km" for z in fl["zones"]))
    else:
        st.markdown("**상수원보호구역:** 추적한 하류 경로에서 만나지 않음")
    it = fl.get("intake")
    if it:
        rel = {"down": "대상지 하류에 있음", "up": "대상지 상류에 있음(제외)", "none": "하류 경로에 없음",
               "far": "탐색 범위 밖", "unknown": "경로 확인 불가", "error": "위치를 찾지 못함"}
        dist = f", 유하거리 {it['flow_m'] / 1000:.1f}km" if it.get("relation") == "down" and it.get("flow_m") is not None else ""
        st.markdown(f"**취수장:** {rel.get(it.get('relation'), '-')}{dist}"
                    + (f" ({it['error']})" if it.get("error") else ""))
    if fl.get("intake_auto"):
        intake_candidates(fl["intake_auto"])
    st.warning("자동 산정 결과입니다. 아래 지도에서 경로가 실제 물길의 하류 방향인지 확인하세요."
               + "".join(f"\n- {r}" for r in fl.get("review") or []))
    if fl.get("map") and os.path.exists(fl["map"]):
        st.columns(2)[0].image(fl["map"], use_container_width=True)     # 화면 폭의 절반
    elif fl.get("map_error"):
        st.warning("확인 지도 작성 실패: " + fl["map_error"])


# ====================================================================== 설정·점검
def settings_panel():
    s = config.settings()
    with st.form("settings"):
        st.markdown("**경로 설정** (이 PC에만 저장)")
        nas = st.text_input("NAS 공유 GIS 폴더", s["nas_root"])
        fb = st.text_input("보조 GIS 폴더(선택) — NAS에 없는 자료를 찾을 곳", s.get("fallback_root", ""))
        key = st.text_input("V-World API 키 파일", s["vworld_key_file"],
                            help="{nas_root} 는 NAS 공유 폴더로 바뀝니다")
        tpl = st.text_input("양식(골프장)", s["template"])
        tpl_g = st.text_input("양식(일반사업)", s.get("template_general") or config.DEFAULTS["template_general"])
        tpl_s = st.text_input("양식(육상태양광)", s.get("template_solar") or config.DEFAULTS["template_solar"])
        out = st.text_input("입지검토서 저장 위치", s["output_dir"])
        inp = st.text_input("대상지 자료 폴더(선택, shp 목록용)", s.get("input_dir", ""))
        upd = st.checkbox("시작할 때 업데이트 확인", s.get("check_updates", True))
        if st.form_submit_button("설정 저장", type="primary"):
            config.save_settings(dict(nas_root=nas.strip(), fallback_root=fb.strip(), vworld_key_file=key.strip(),
                                      template=tpl.strip(), template_general=tpl_g.strip(),
                                      template_solar=tpl_s.strip(), output_dir=out.strip(), input_dir=inp.strip(),
                                      check_updates=upd))
            st.session_state.pop("diag", None)
            st.rerun()


def project_type_block(new_project: bool):
    """사업 유형 선택 — 유형에 따라 NAS 작성예시(양식)·지도·검토문구 구성이 바뀐다."""
    st.markdown("**:material/category: 사업 유형**")
    types = list(PROJECT_TYPES)
    p = None if new_project else pj()
    if p is None:
        sel = st.radio("사업 유형", types, format_func=PROJECT_TYPES.get, horizontal=True,
                       label_visibility="collapsed", key="ptype_new")
        st.caption("새 프로젝트에 적용됩니다.")
    else:
        cur = p.project_type if p.project_type in types else types[0]
        sel = st.radio("사업 유형", types, index=types.index(cur), format_func=PROJECT_TYPES.get, horizontal=True,
                       label_visibility="collapsed", key=f"ptype_{p.site}")
        if sel != p.project_type:
            p.project_type = sel
            p.content = None                     # 유형별 검토문구 구성이 달라 다시 생성
            p.save()
            st.toast(f"사업 유형 변경: {PROJECT_TYPES[sel]} — ③ 항목별 분석도와 ④ 문구 검토·수정을 확인하세요")
            st.rerun()
    tpl = config.template_path(sel)
    st.caption(f"양식: {tpl.name}" + ("" if tpl.exists() else " — 파일 없음(왼쪽 [설정] 확인)"))


def output_folder_block():
    """입지검토서 저장 위치 표시·변경 (윈도우 폴더 선택 창)."""
    cur = str(config.output_dir())
    st.markdown("**:material/save: 입지검토서 저장 위치 지정**")
    st.code(cur, language=None, wrap_lines=True)
    c1, c2 = st.columns(2)
    if c1.button("폴더 선택", use_container_width=True, key="pick_out"):
        path = None
        try:
            from eia import winui
            path = winui.pick_folder("입지검토서를 저장할 위치를 선택하세요", cur)
        except Exception as e:
            st.error(f"폴더 선택 창을 열 수 없습니다: {e}  — 왼쪽 [설정]에서 경로를 직접 입력하세요.")
        if path and os.path.normcase(path) != os.path.normcase(cur):
            config.save_settings({"output_dir": path})
            st.session_state.pop("pj", None)          # 새 폴더의 프로젝트 목록으로 전환
            st.session_state.pop("diag", None)
            st.toast(f"입지검토서 저장 위치 변경: {path}")
            st.rerun()
    p = pj()
    target = p.dir if p else Path(cur)                 # 프로젝트를 불러왔으면 그 프로젝트 폴더
    if c2.button("폴더 열기", use_container_width=True, key="open_out",
                 help=f"열 폴더: {target}"):
        target.mkdir(parents=True, exist_ok=True)
        os.startfile(target)


def diag():
    if "diag" not in st.session_state:
        st.session_state["diag"] = config.diagnostics()
    return st.session_state["diag"]


def show_diag(rows):
    for name, ok, info in rows:
        st.write((":green[:material/check_circle:] " if ok else ":red[:material/cancel:] ") + f"**{name}** — {info}")


# ====================================================================== 상태
def pj() -> Project | None:
    return st.session_state.get("pj")


def open_project(p: Project):
    """프로젝트를 연다. 열 때마다 번호를 올려 입력칸 이름을 바꾸므로 이전 프로젝트의 입력값이 남지 않는다(wkey)."""
    st.session_state["pj"] = p
    st.session_state["open_no"] = st.session_state.get("open_no", 0) + 1
    for k in ("build_res", "pages", "pdf"):              # ⑤의 결과·미리보기도 이전 프로젝트 것
        st.session_state.pop(k, None)


def wkey(name: str, value=None) -> str:
    """입력칸 이름. 이름이 같으면 화면이 옛 값을 유지하므로, 프로젝트를 새로 열거나 value(저장된 문구)가 바뀌면 달라지게 한다."""
    import hashlib
    import json
    tail = "" if value is None else "_" + hashlib.md5(json.dumps(value, ensure_ascii=False, default=str).encode()).hexdigest()[:8]
    return f"{name}_{st.session_state.get('open_no', 0)}{tail}"


def save(msg: str | None = None):
    pj().save()
    if msg:
        st.toast(msg)


def progress_cb(bar):
    return lambda f, m: bar.progress(min(max(f, 0.0), 1.0), text=m)


TAB_NAMES = ["① 대상지 개요", "② 종합분석", "③ 항목별 분석도", "④ 문구 검토·수정", "⑤ 입지검토서(hwpx) 생성"]


def comma_input(box, label: str, key: str, get, put, unit: str, help: str | None = None):
    """천단위 쉼표로 표시하는 숫자 입력칸. 숫자 입력칸(number_input)은 쉼표를 지원하지 않아 글자 입력칸을 쓴다.
    get()은 현재 값, put(v)은 입력값(0 이상 정수) 저장."""
    shown = f"{get() or 0:,.0f}"
    if key not in st.session_state or st.session_state.get(key + "_src") != shown:   # 다른 동작으로 값이 바뀜
        st.session_state[key] = st.session_state[key + "_src"] = shown

    def changed():
        text = st.session_state[key].replace(",", "").replace(unit, "").strip()
        try:
            v = float(text or 0)
            if not 0 <= v < 1e12:
                raise ValueError
            put(float(round(v)))
        except ValueError:
            st.toast("0 이상의 숫자를 입력하세요. 이전 값으로 되돌렸습니다.")
        st.session_state[key] = st.session_state[key + "_src"] = f"{get() or 0:,.0f}"

    box.text_input(label, key=key, on_change=changed, help=help)


def keep_input(box, label: str, name: str, value: str, **kw) -> str:
    """저장된 값을 보여 주고 입력값을 돌려주는 글자 입력칸.
    value 를 입력칸에 바로 넘기면 고칠 때마다 다른 칸으로 바뀌어 연달아 고친 두 번째 값이 사라진다.
    그래서 이름을 고정하고, 다른 동작으로 저장값이 바뀐 때만 칸의 내용을 바꾼다."""
    key, value = wkey(name), value or ""
    if key not in st.session_state or st.session_state.get(key + "_src") != value:
        st.session_state[key] = value
    out = box.text_input(label, key=key, **kw)
    st.session_state[key + "_src"] = out
    return out


def set_boundary(g, msg: str):
    """경계 저장. 경계가 달라졌으면 이전 분석·도면·문구가 비워지므로 입력칸·결과 표시도 새로 연다."""
    p = pj()
    cleared = p.set_geom(g)
    p.area_m2 = round(parcel.area_m2(g))
    if cleared:
        open_project(p)
        msg += " — 경계가 바뀌어 이전 분석·도면·문구를 비웠습니다. 대표 주소와 ② 분석 옵션을 확인하고 다시 분석하세요."
    save(msg)
    st.rerun()


def area_input(P: Project):
    comma_input(st, "면적(㎡) — 경계에서 자동 계산, 수정 가능", f"area_{P.site}",
                lambda: P.area_m2, lambda v: setattr(P, "area_m2", v), "㎡")


def water_summary(w: dict) -> str:
    """소하천·저수지 최근접 결과를 문장으로 (소하천 거리는 천단위 쉼표, 저수지는 km 근삿값)."""
    sm = w.get("small")
    a = f"{sm['name']} (이격 {sm['dist_m']:,}m)" if sm else "반경 내 없음"
    rs, status = w.get("reservoir"), w.get("reservoir_status") or "자료 미확보"
    if rs and status == "수치지형도":
        b = (f"{rs['name']} {lake_dist(rs['dist_m'])}" if rs.get("dist_m") is not None
             else "반경 5km 내 이름 있는 저수지·호소 없음")
        eff = rs.get("eff_1000m3")
        b += (f" · 유효저수량 약 {eff / 10:,.1f}만㎥" if eff else " · 유효저수량 확인 필요")
        b += f" (수치지형도 경계 기준 · 300m 이내 {rs['within300']:,}개)"
        if rs.get("spec_note"):
            b += f"  \n:red[{rs['spec_note']}]"
        un = rs.get("unnamed_near")
        if un:
            b += f"  \n:red[확인 필요] 300m 안에 이름 없는 수면 {un['area_m2']:,}㎡ ({lake_dist(un['dist_m'])})"
    else:
        b = f":red[확인 필요] ({status})"
    return f"##### 소하천\n\n{a}\n\n##### 저수지·호소\n\n{b}"


def save_upload(up, sub="inputs") -> str:
    d = pj().dir / sub
    d.mkdir(parents=True, exist_ok=True)
    p = d / up.name
    p.write_bytes(up.getbuffer())
    return str(p)


# ====================================================================== 사이드바
with st.sidebar:
    st.header(":material/folder_open: 프로젝트")
    sites = Project.list_sites()
    mode = st.radio("선택", ["기존 프로젝트", "새 프로젝트"], horizontal=True,
                    index=0 if sites else 1, label_visibility="collapsed")
    if mode == "기존 프로젝트":
        if sites:
            cur = pj().site if pj() else None
            sel = st.selectbox("대상지", sites, index=sites.index(cur) if cur in sites else 0)
            b1, b2 = st.columns(2)
            if b2.button("목록에서 삭제", use_container_width=True, key="hide_site",
                         help="목록에서만 뺍니다. 작업 폴더와 파일은 그대로 남습니다."):
                Project.set_hidden(sel, True)
                if pj() and pj().site == sel:
                    for k in ("pj", "build_res", "pages", "pdf"):
                        st.session_state.pop(k, None)
                st.toast(f"'{sel}'을(를) 목록에서 삭제했습니다. 작업 폴더는 그대로 있습니다.")
                st.rerun()
            if b1.button("불러오기", use_container_width=True) or (pj() is None):
                open_project(Project.load(sel))
                st.rerun()
        else:
            st.info("저장된 프로젝트가 없습니다.")
        gone = Project.list_sites(hidden=True)
        if gone:
            with st.expander(f"목록에서 삭제한 프로젝트 ({len(gone)})"):
                back = st.selectbox("대상지", gone, key="hidden_pick", label_visibility="collapsed")
                if st.button("다시 표시", use_container_width=True, key="unhide_site"):
                    Project.set_hidden(back, False)
                    st.rerun()
    else:
        name = st.text_input("대상지명(결과 폴더명)", placeholder="예: ○○군 ○○면 ○○리")
        if name.strip():
            st.caption(f"저장 위치: `{config.output_dir(name.strip())}`")
        bad_name = any(ch in BAD_CHARS for ch in name)
        if bad_name:
            st.error(f"대상지명에 쓸 수 없는 글자가 있습니다: {' '.join(BAD_CHARS)}")
        old = bool(name.strip()) and not bad_name and Project.exists(name.strip())
        if old:
            st.info("같은 이름의 작업 폴더가 이미 있습니다. 덮어쓰지 않고 기존 프로젝트를 불러옵니다.")
        if st.button("기존 프로젝트 불러오기" if old else "만들기", type="primary", use_container_width=True,
                     disabled=not name.strip() or bad_name, key="make_site"):
            if old:
                Project.set_hidden(name.strip(), False)
                open_project(Project.load(name.strip()))
                st.rerun()
            p = Project(site=name.strip(), project_type=st.session_state.get("ptype_new", "general"),
                        date=dt.date.today().strftime("%Y. %m").replace(". 0", ". "))
            open_project(p)
            p.save()
            st.rerun()
    st.divider()
    project_type_block(mode == "새 프로젝트")
    st.divider()
    output_folder_block()
    st.divider()
    with st.expander("설정", icon=":material/settings:", expanded=not all(ok for _, ok, _ in diag())):
        show_diag(diag())
        c1, c2 = st.columns(2)
        if c1.button("다시 점검"):
            config.reset_search()
            st.session_state.pop("diag", None)
            st.rerun()
        if c2.button("NAS 자동 찾기", icon=":material/search:"):
            found = config.detect_nas()
            if found:
                config.save_settings({"nas_root": found, "nas_autodetected": found})
                st.session_state.pop("diag", None)
                st.toast(f"NAS 찾음: {found}")
                st.rerun()
            else:
                st.error("연결된 드라이브에서 '00_Shared GIS Data' 폴더를 찾지 못했습니다. "
                         "탐색기에서 NAS를 연결하거나 아래에 경로(예: \\\\서버\\공유\\00_Shared GIS Data)를 입력하세요.")
        settings_panel()
    with st.expander(f"업데이트(v {config.VERSION})", icon=":material/sync:"):
        if updater.pending():
            st.info(f"v{updater.pending()} 업데이트가 준비되어 있습니다. 프로그램을 닫고 다시 실행하면 적용됩니다.")
        elif st.button("업데이트 확인"):
            try:
                info = updater.check()
                st.session_state["upd"] = info or "latest"
            except Exception as e:
                st.error(f"확인 실패: {e}")
        info = st.session_state.get("upd")
        if info == "latest":
            st.success("최신 버전입니다.")
        elif isinstance(info, dict):
            st.write(f"새 버전 **v{info['version']}**")
            if info.get("notes"):
                st.caption(info["notes"][:500])
            if st.button("내려받기", type="primary"):
                with st.spinner("업데이트 내려받는 중…"):
                    try:
                        updater.stage(info, log=lambda s: None)
                        st.session_state.pop("upd", None)
                        st.rerun()
                    except Exception as e:
                        st.error(str(e))
    if pj():
        st.divider()
        P_ = pj()
        steps = list(zip(TAB_NAMES, [bool(P_.parcel), bool(P_.analysis),
                                     bool(P_.maps) and not pipeline.missing_maps(P_),
                                     bool(P_.content), P_.hwpx_path.exists()]))
        done = sum(ok for _, ok in steps)
        st.progress(done / len(steps), text=f"**진행 상태** {done}/{len(steps)} ({done * 100 // len(steps)}%)")
        nxt = next((n for n, ok in steps if not ok), None)
        st.caption(f"다음 단계: {nxt}" if nxt else ":green[:material/check_circle:] 모든 단계 완료")
        st.caption(f"마지막 저장 {(P_.updated or '-').replace('T', ' ')}")

if pj() is None:
    with st.container(key="panel_empty"):
        st.title("환경입지검토서 자동작성")
        st.info("왼쪽에서 프로젝트를 만들거나 불러오세요.")
    st.stop()

P = pj()
with st.container(horizontal=True, vertical_alignment="center", gap="small", key="topbar"):
    st.image(str(Path(__file__).resolve().parent / "icon.png"), width=30)
    st.title(P.site, width="content")
    st.badge(PROJECT_TYPES.get(P.project_type, P.project_type), color="blue")
tabs = st.tabs(TAB_NAMES)

# ====================================================================== ① 대상지
with tabs[0]:
    left, right = st.columns([2, 3])                     # 왼쪽 입력 패널, 오른쪽 지도
    with left.container(key="panel_site"):
        P.address = keep_input(st, "대표 주소(표지·개요에 표기)", "address", P.address,
                               placeholder="○○도 ○○군 ○○면 ○○리 산00-0")
        src = st.radio("대상지 경계", ["주소로 필지 조회(V-World)", "shp 파일", "GeoJSON 파일"], horizontal=True)
        if P.analysis or P.content:
            st.caption("경계를 바꾸면 이전 분석·도면·문구가 비워집니다. 비우기 전 내용은 프로젝트 폴더에 보관합니다.")
        if src.startswith("주소"):
            txt = st.text_area("필지 주소 (한 줄에 하나, 여러 필지는 합쳐짐)",
                               "\n".join(P.addresses or ([P.address] if P.address else [])), height=110)
            if st.button("필지 조회", type="primary"):
                adds = [x.strip() for x in txt.splitlines() if x.strip()]
                try:
                    with st.spinner("V-World 연속지적도 조회 중…"):
                        g, props = parcel.from_addresses(adds)
                    P.addresses = adds
                    if not P.address:
                        P.address = adds[0]
                except Exception as e:
                    st.error(config.mask(str(e)))
                else:
                    set_boundary(g, f"필지 {len(props)}건 조회 완료")
        elif src == "shp 파일":
            with st.expander("shp 파일 준비 방법 (좌표계·폴리곤)", icon=":material/info:", expanded=False):
                st.markdown(SHP_HELP)
            idir = config.input_dir()
            cands = sorted(glob.glob(str(idir / "**" / "*.shp"), recursive=True)) if idir else []
            pick = st.selectbox("대상지 자료 폴더의 shp (설정에서 폴더 지정)", [""] + cands,
                                format_func=lambda s: os.path.relpath(s, idir) if s else "선택…")
            ups = st.file_uploader("또는 shp 세트 업로드(.shp .shx .dbf .prj)", accept_multiple_files=True)
            if st.button("경계 불러오기", type="primary"):
                path = pick
                if ups:
                    paths = [save_upload(u) for u in ups]
                    path = next((x for x in paths if x.lower().endswith(".shp")), "")
                if path:
                    g = parcel.from_shp(path)
                    set_boundary(g, "경계 불러옴")
                else:
                    st.warning("shp 파일을 선택하세요.")
        else:
            up = st.file_uploader("GeoJSON", type=["geojson", "json"])
            if up and st.button("경계 불러오기", type="primary"):
                g = parcel.from_geojson(save_upload(up))
                set_boundary(g, "경계 불러옴")
    with left.container(key="panel_info"):
        area_input(P)
        st.caption(f"약 {(P.area_m2 or 0) * 0.3025:,.0f}평")
        z1, z2 = st.columns([3, 2], vertical_alignment="bottom")
        typed = keep_input(z1, "용도지역", "zoning", P.zoning, placeholder="V-World 에서 불러오기 또는 직접 입력")
        if typed != P.zoning:
            P.zoning = typed
            P.manual["zoning_auto"] = False                  # 직접 고친 값은 분석 때 덮어쓰지 않음
        if z2.button("V-World 조회", disabled=not P.parcel, use_container_width=True, key="zoning_lookup"):
            from eia.pipeline import fill_zoning
            msg = fill_zoning(P, force=True)
            if msg:
                st.warning(msg)
            else:
                save("용도지역 조회")
                st.rerun()
        P.date = keep_input(st, "작성년월", "date", P.date or dt.date.today().strftime("%Y. %m"))
        if st.button("저장", key="save_site"):
            save("저장됨")
    with right.container(key="panel_map" if P.parcel else "panel_nomap"):
        if P.parcel:
            import folium
            from streamlit_folium import st_folium
            g = P.geom
            c = g.centroid
            m = folium.Map(location=[c.y, c.x], zoom_start=14, tiles=None)
            folium.TileLayer("OpenStreetMap", name="지도").add_to(m)
            folium.TileLayer("Esri.WorldImagery", name="위성").add_to(m)
            folium.GeoJson(P.parcel, style_function=lambda _: {"color": "#e60000", "weight": 3, "fillOpacity": 0}).add_to(m)
            folium.LayerControl().add_to(m)
            m.fit_bounds([[g.bounds[1], g.bounds[0]], [g.bounds[3], g.bounds[2]]])
            st_folium(m, height=720, use_container_width=True, returned_objects=[])
        else:
            st.info("대상지 경계를 먼저 불러오세요.")

# ====================================================================== ② 분석
from eia.analysis import STEPS  # noqa: E402

with tabs[1]:
    if not P.parcel:
        st.warning("① 대상지 경계가 필요합니다.")
    else:
        with st.expander("분석 옵션 (정밀 DEM · 수동 입력값)", icon=":material/tune:", expanded=not P.analysis):
            m = P.manual
            st.markdown("**정밀 DEM** — 골프장 규정(10m×10m)용. 없으면 SRTM 30m 참고값으로 계산")
            d1, d2 = st.columns(2)
            with d1:
                m["dem_tif"] = keep_input(st, "DEM GeoTIFF 경로", "dem_tif", m.get("dem_tif", ""))
                up = st.file_uploader("또는 GeoTIFF 업로드", type=["tif", "tiff"], key="tif")
                if up:
                    m["dem_tif"] = save_upload(up)
            with d2:
                m["contour_shp"] = keep_input(st, "수치지형도 등고선 shp 경로", "contour_shp", m.get("contour_shp", ""))
                m["contour_field"] = keep_input(st, "표고 필드명(비우면 자동)", "contour_field", m.get("contour_field", ""))
            st.markdown("**자료 미확보 항목 수동 입력** (비우면 '확인 필요'로 기재)")
            e1, e2, e3 = st.columns(3)
            m.setdefault("intake_dist_m", None)
            comma_input(e1, "최근접 취수장 거리(m)", f"intake_{P.site}", lambda: m.get("intake_dist_m"),
                        lambda v: m.__setitem__("intake_dist_m", v if v > 0 else None), "m", help="0이면 미입력으로 처리")
            m["intake_name"] = keep_input(e2, "취수장 명칭", "intake_name", m.get("intake_name", ""))
            m["heritage"] = keep_input(e3, "문화재보호구역 검토 문구", "heritage", m.get("heritage", ""))
            g1, g2 = st.columns(2)
            m["intake_location"] = keep_input(
                g1, "취수장 위치 (유하거리 산정용)", "intake_location", m.get("intake_location", ""), placeholder="주소 또는 위도, 경도",
                help="비우면 재난안전데이터의 취·정수장 후보를 자동으로 찾습니다. 입력하면 그 위치를 취수장으로 보고 "
                     "하천중심선을 따라 유하거리를 계산합니다.")
            m["flow_start"] = keep_input(
                g2, "배수 시작점 직접 지정 (선택)", "flow_start", m.get("flow_start", ""), placeholder="위도, 경도",
                help="비우면 대상지 경계의 가장 낮은 곳에서 시작합니다. 확인 지도에서 방향이 틀리면 지정하세요.")
            st.caption("취수장 위치나 시작점을 바꾼 뒤에는 '하류 유하거리' 항목을 다시 분석하고, ④에서 문구를 다시 생성하세요. "
                       "이 PC에서 처음 실행할 때는 하천중심선 색인을 만드느라 몇 분 걸릴 수 있습니다.")
            for k in ("dem_tif", "contour_shp", "contour_field", "intake_location", "flow_start"):
                if not m.get(k):
                    m.pop(k, None)
            if st.button("옵션 저장"):
                save("옵션 저장됨")
        sel = st.multiselect("실행 항목", [k for k, _ in STEPS], default=[k for k, _ in STEPS],
                             format_func=dict(STEPS).get)
        if st.button("분석 실행", icon=":material/play_arrow:", type="primary"):
            bar = st.progress(0.0, text="시작")
            pipeline.run_analysis(P, sel, progress_cb(bar))
            save("분석 완료")
            st.rerun()

        A = P.analysis
        COMMA_COLS = {c: st.column_config.NumberColumn(c, format="localized") for c in ("이격(m)", "통과(m)")}
        if A:
            errs = {k: v["error"] for k, v in A.items() if isinstance(v, dict) and v.get("error")}
            for k, e in errs.items():
                st.error(f"{dict(STEPS).get(k, k)}: {e}")
            prot = {k: v for k, v in (A.get("protect") or {}).items() if isinstance(v, dict)}
            bad = [f"{v['title']}({v['error']})" for v in prot.values() if v.get("error")]
            if bad:
                st.error("보호지역 일부를 조회하지 못했습니다. 검토서에는 '확인 필요'로 적힙니다. "
                         "'보호지역 이격거리'를 다시 분석한 뒤 ④에서 문구를 다시 생성하세요: " + ", ".join(bad))
            eco, sl, bas = A.get("eco", {}), A.get("slope", {}), A.get("basin", {})
            k1, k2, k3, k4, k5 = st.columns(5, gap="small")
            k1.metric("생태자연도 1등급", f"{eco.get('grade1_pct', '-')}%", border=True, height="stretch")
            k2.metric("생태자연도 2등급", f"{eco.get('grade2_pct', '-')}%", border=True, height="stretch")
            k3.metric("경사 25° 이상", f"{sl.get('ge25', '-')}%",
                      help=sl.get("dem"), delta="참고값(SRTM)" if sl.get("reference_only") else "정밀 DEM",
                      delta_color="off", border=True, height="stretch")
            k4.metric("평균 경사", f"{sl.get('mean', '-')}°", border=True, height="stretch")
            k5.metric("총량 단위유역", (bas.get("main") or {}).get("name", "-"), border=True, height="stretch")
            if sl.get("ge25") is not None and sl.get("reference_only"):
                st.warning("경사도는 SRTM 30m 참고값입니다. 30m DEM은 급경사를 과소평가하므로 골프장 25°·40% 기준 판정에는 "
                           "정밀 DEM(등고선/GeoTIFF)을 옵션에 지정해 다시 분석하세요.")
            fl_ = A.get("flow")
            if fl_ and not fl_.get("error"):
                with st.container(key="panel_sec_flow"):
                    flow_panel(fl_)
            lu = A.get("landuse") or {}
            if lu and not lu.get("error"):
                with st.container(key="panel_sec_landuse"):
                    st.subheader("용도지역·지역지구")
                    st.write("**국계법에 따른 지역지구** " + ", ".join(lu.get("national") or ["-"]))
                    st.write("**다른 법령에 따른 지역지구**")
                    st.dataframe(pd.DataFrame(lu.get("other", [])).rename(columns={"name": "지역지구", "law": "근거 법령"}),
                                 hide_index=True, use_container_width=True)
                    if lu.get("unknown_law"):
                        st.warning("근거 법령 이름을 모르는 지역지구: " + ", ".join(lu["unknown_law"])
                                   + " — ④ 문구에서 법령 이름을 직접 적어 주세요.")
                    st.caption(f"조회 필지 {lu.get('pnus')}개 · {lu.get('source', '')}")
            elif not lu:
                st.info("용도지역·지역지구 분석이 아직 없습니다. 위 '실행 항목'에서 '용도지역·지역지구'를 선택해 [분석 실행]을 누르세요.")
            r1, r2 = st.columns(2)
            with r1.container(key="panel_sec_ridge"):
                st.subheader("산줄기")
                rid = A.get("ridge", {})
                st.dataframe(pd.DataFrame(rid.get("items", [])).rename(
                    columns={"name": "명칭", "cls": "구분", "dist_m": "이격(m)", "cross_m": "통과(m)"}),
                    hide_index=True, use_container_width=True, column_config=COMMA_COLS)
            with r1.container(key="panel_sec_water"):
                st.subheader("하천·저수지")
                w = A.get("water", {})
                st.dataframe(pd.DataFrame(w.get("rivers", [])).rename(
                    columns={"name": "하천", "cat": "구분", "dist_m": "이격(m)"}), hide_index=True,
                    use_container_width=True, column_config=COMMA_COLS)
                st.markdown(water_summary(w))
                for e in w.get("errors", []):
                    st.warning(e)
            with r2.container(key="panel_sec_protect"):
                st.subheader("보호지역 이격거리")
                rows = [{"구분": v["title"], "저촉": "O" if v.get("inside") else "조회 실패" if v.get("error") else "",
                         "이격(m)": v.get("dist_m"), "명칭": v.get("name")} for v in prot.values()]
                st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True, column_config=COMMA_COLS)
            with r2.container(key="panel_sec_forest"):
                st.subheader("임상도")
                fr = A.get("forest", {})
                for lab, key in (("임상", "type"), ("영급", "age"), ("경급", "diameter")):
                    st.write(f"**{lab}** " + ", ".join(f"{k} {v}%" for k, v in (fr.get(key) or {}).items()))
            with r2.container(key="panel_sec_slope"):
                st.subheader("경사도 구간")
                st.dataframe(pd.DataFrame([sl.get("bins", {})]), hide_index=True, use_container_width=True)
            with st.expander("원자료(JSON)"):
                st.json(A)

# ====================================================================== ③ 지도
with tabs[2]:
    if not P.analysis:
        st.warning("② 종합분석을 먼저 실행하세요.")
    else:
        if not P.map_settings:
            P.map_settings = pipeline.default_map_settings(P)
        cA, cB = st.columns([1, 3])
        if cA.button("지도 전체 작성", icon=":material/map:", type="primary"):
            bar = st.progress(0.0)
            r = pipeline.run_maps(P, progress=progress_cb(bar))
            for k, e in r["errors"].items():
                st.error(f"{MAP_TITLES[k]}: {e}")
            for k, n in r.get("notes", {}).items():
                st.warning(f"{MAP_TITLES[k]}: {n}")
            save("지도 작성 완료")
            st.rerun()
        cB.caption("각 지도의 [도면 수정]에서 범위·이동·설명상자 위치를 바꾼 뒤 [다시 그리기]를 누르세요. "
                   "설명상자 이동(%)은 화살표 끝에서의 거리이며 지도 폭·높이 기준입니다 "
                   "(좌우: +오른쪽, 상하: +위 · 두 칸을 비우면 자동 배치).")
        from eia.maps import maps_for
        TMAPS = maps_for(P.project_type)
        _old = pipeline.stale_maps(P)
        if _old:
            st.warning("이전 버전 방식으로 그린 도면이 있습니다: " + ", ".join(MAP_TITLES[k] for k in _old)
                       + " — [지도 전체 작성]을 누르세요. (누르지 않아도 ④ hwpx 생성 때 자동으로 다시 그립니다)")
        st.caption(f"{PROJECT_TYPES.get(P.project_type)} 지도 {len(TMAPS)}종: " + ", ".join(MAP_TITLES[k] for k in TMAPS))
        for row in range(0, len(TMAPS), 2):
            cols = st.columns(2)
            for col, key in zip(cols, TMAPS[row:row + 2]):
                with col.container(key=f"panel_fig_{key}"):
                    stg = P.map_settings.setdefault(key, {})
                    st.markdown(f"**{MAP_TITLES[key]}**")
                    p = P.maps.get(key)
                    if p and os.path.exists(p):
                        st.image(p, use_container_width=True)
                    else:
                        st.caption("아직 작성되지 않았습니다 — [지도 전체 작성] 또는 [도면 수정]의 [다시 그리기]")
                    with st.expander("도면 수정"):
                        a1, a2, a3 = st.columns(3)
                        stg["width_m"] = a1.number_input("폭(m)", value=float(stg.get("width_m", 3000)), step=100.0,
                                                         key=wkey(f"w_{key}"))
                        stg["shift_x"] = a2.number_input("동서 이동(m)", value=float(stg.get("shift_x", 0)),
                                                         step=50.0, key=wkey(f"sx_{key}"))
                        stg["shift_y"] = a3.number_input("남북 이동(m)", value=float(stg.get("shift_y", 0)),
                                                         step=50.0, key=wkey(f"sy_{key}"))
                        b1, b2 = st.columns(2)
                        bad = False
                        for box, label, name, wk in ((b1, "설명상자 좌우 이동(%)", "callout_dx", wkey(f"dx_{key}")),
                                                       (b2, "설명상자 상하 이동(%)", "callout_dy", wkey(f"dy_{key}"))):
                            raw = box.text_input(label, format_percent(stg.get(name)), key=wk,
                                                 placeholder="예: 20 또는 -20")
                            try:
                                stg[name] = parse_percent(raw)
                            except ValueError:
                                bad = True
                                box.error("-100~100 사이 숫자로 입력하세요.")
                        if not bad and (stg.get("callout_dx") is None) != (stg.get("callout_dy") is None):
                            st.caption("좌우·상하를 모두 입력해야 적용됩니다. 한 칸만 있으면 자동 배치합니다.")
                        if st.button("다시 그리기", key=f"re_{key}", disabled=bad):
                            with st.spinner("작성 중…"):
                                r = pipeline.run_maps(P, keys=[key])
                            if r["errors"]:
                                st.error(r["errors"][key])
                            save()
                            st.rerun()

# ====================================================================== ④ 검토문구
def lines_to_text(x):
    return "\n".join(x) if isinstance(x, list) else (x or "")


def text_to_lines(s):
    return [ln for ln in s.splitlines()]


with tabs[3]:
    if not P.analysis:
        st.warning("② 종합분석을 먼저 실행하세요.")
    else:
        b1, b2 = st.columns([1, 3])
        regen = b1.button("규칙으로 문구 다시 생성", icon=":material/refresh:", type="primary" if P.content is None else "secondary")
        b2.caption("분석값이 바뀌었거나 수동 입력값을 고쳤으면 다시 생성하세요. (편집한 문구는 덮어씁니다)")
        if regen or P.content is None or P.content.get("project_type", "golf") != P.project_type:
            pipeline.make(P)
            save("문구 생성")
            st.rerun()
        C = P.content
        if not C.get("zoning") or (C["zoning"].get("national") or [""])[0].startswith("○ 확인 필요"):
            from eia.rules.engine import zoning_content          # 이전 프로젝트: 분석이 있으면 문구를 채움
            C["zoning"] = zoning_content((P.analysis or {}).get("landuse"))
        is_golf = P.project_type == "golf"
        with st.form("content"):
            st.subheader("표지·개요")
            f1, f2 = st.columns(2)
            t1 = f1.text_input("표지 제목", C["title"][0], key=wkey("title", C["title"][0]))
            dte = f2.text_input("작성년월", C["date"], key=wkey("cdate", C["date"]))
            o1 = f1.text_input("위치", C["overview"].get("위치", ""), key=wkey("ov1", C["overview"]))
            o2 = f2.text_input("규모", C["overview"].get("규모", ""), key=wkey("ov2", C["overview"]))
            o3 = None if is_golf else f1.text_input("용도지역", C["overview"].get("용도지역", ""),
                                                      key=wkey("ov3", C["overview"]))

            box_txt, review = None, {}
            if is_golf:
                st.subheader("주요 환경검토 내용 및 종합분석")
                st.caption("블록마다 첫 줄은 ○ 제목, 다음 줄부터 본문. 블록 사이는 빈 줄로 구분")
                box_txt = st.text_area("종합분석", "\n\n".join(
                    "\n".join([b["head"]] + list(b.get("body") or [])) for b in C["summary_box"]), height=260,
                                       key=wkey("sbox", C["summary_box"]))
            else:
                st.subheader("입지검토 종합 (검토사항 · 검토결과)")
                st.caption("한 줄 = 한 문단")
                names = {"policy": "○ 환경보전시책에 대한 중점검토대상 저촉여부",
                         "nature": "○ 자연환경 및 자연생태계에 중대한 부정적 영향이 미칠 것으로 예상되는 지역",
                         "water": "○ 상수원 및 하천수질보전 등에 중대한 영향을 미치는 지역", "etc": "○ 기타"}
                for k, lab in names.items():
                    if k in C.get("review", {}):
                        review[k] = st.text_area(lab, lines_to_text(C["review"][k]), height=100,
                                                 key=wkey(f"rv_{k}", C["review"][k]))

            st.subheader("입지검토 종합표")
            sum_df = st.data_editor(pd.DataFrame(C["summary_table"]), hide_index=True, use_container_width=True,
                                    key=wkey("sumtbl", C["summary_table"]),
                                    column_config={"optional": None,          # 내부용 값 — 화면에서만 숨김
                                                   "label": st.column_config.TextColumn("항목", disabled=True),
                                                   "ox": st.column_config.SelectboxColumn("해당여부",
                                                                                          options=["O", "X", "-"]),
                                                   "text": st.column_config.TextColumn("내용", width="large")})
            chk = {}
            for key, title in (("check1", "① 환경보전시책 지역"), ("check2", "② 자연환경·자연생태계"),
                               ("check3", "③ 상수원·하천수질")):
                st.subheader(f"중점검토 {title}")
                chk[key] = st.data_editor(pd.DataFrame(C[key]), hide_index=True, use_container_width=True,
                                          key=wkey(f"de_{key}", C[key]),
                                          column_config={"label": st.column_config.TextColumn("항목(라벨)", disabled=True),
                                                         "value": st.column_config.TextColumn("해당 여부",
                                                                                              width="large")})
            golf = {}
            if P.project_type == "golf":
                st.subheader("골프장 중점 환경영향평가항목 (환경부 고시)")
                names1 = {"2": "1. 지형 및 경관", "4": "2. 녹지 및 생태 (가·나·다)",
                          "6": "3. 수질 환경 (가·(1)·(2)·(3))", "8": "4. 그 밖에 지역적 특성"}
                g1 = {}
                for r, lab in names1.items():
                    g1[r] = st.text_area(lab + " — 한 줄 = 한 칸", lines_to_text(C["golf1"].get(r, [])),
                                         height=90, key=wkey(f"g1_{r}", C["golf1"].get(r, [])))
                st.subheader("골프장 입지기준 (문체부 고시)")
                g2 = {"1": st.text_area("1항 / 가 / 나 — 한 줄 = 한 칸", lines_to_text(C["golf2"].get("1", [])),
                                        height=90, key=wkey("g2_1", C["golf2"].get("1", [])))}
                golf = {"golf1": g1, "golf2": g2}
            solar = {}
            if P.project_type == "solar":
                for key, title in (("solar_avoid", "육상태양광 협의지침 ① 입지를 회피해야 할 지역"),
                                   ("solar_careful", "육상태양광 협의지침 ② 입지의 신중한 검토 필요지역")):
                    st.subheader(title)
                    solar[key] = st.data_editor(
                        pd.DataFrame(C[key]), hide_index=True, use_container_width=True,
                        key=wkey(f"de_{key}", C[key]),
                        column_config={"label": st.column_config.TextColumn("항목(라벨)", disabled=True),
                                       "value": st.column_config.TextColumn("해당 여부", width="large")})
                if C.get("slope_table"):
                    st.caption("경사도 구간표 (5°미만 / 5~10° / 10~15° / 15~20° / 20°이상 / 합계) — 분석값 자동 기입")
                    st.dataframe(pd.DataFrame(C["slope_table"], index=["5°미만", "5~10°", "10~15°", "15~20°",
                                                                       "20°이상", "총합계"]).T,
                                 use_container_width=True)

            st.subheader("1. 용도지역 현황 (지역지구)")
            if "landuse" not in (P.analysis or {}):
                st.warning("② 종합분석에서 '용도지역·지역지구' 항목을 실행하면 자동으로 채워집니다.")
            zc = C.get("zoning") or {"national": [], "other": []}
            zn = st.text_area("국계법에 따른 지역지구 — 한 줄 = 한 항목", lines_to_text(zc.get("national", [])),
                              height=max(110, 30 * len(zc.get("national", [])) + 40), key=wkey("zn_nat", zc))
            zo = st.text_area("다른 법령에 따른 지역지구 — 한 줄 = 한 항목 (예: ○ 임업용산지<산지관리법>)",
                              lines_to_text(zc.get("other", [])),
                              height=max(160, 30 * len(zc.get("other", [])) + 40), key=wkey("zn_oth", zc))

            st.subheader("지도 캡션")
            from eia.maps import maps_for
            caps = {k: st.text_input(MAP_TITLES.get(k, k), v, key=wkey(f"cap_{k}", v)) for k, v in C["captions"].items()
                    if k in maps_for(P.project_type)}

            if st.form_submit_button("문구 저장", icon=":material/save:", type="primary"):
                C["title"][0] = t1
                C["date"] = dte
                C["overview"] = {"위치": o1, "규모": o2} | ({"용도지역": o3} if o3 is not None else {})
                if box_txt is not None:
                    blocks = []
                    for blk in [b for b in box_txt.split("\n\n") if b.strip()]:
                        ls = blk.splitlines()
                        blocks.append({"head": ls[0], "body": ls[1:]})
                    C["summary_box"] = blocks
                for k, s in review.items():
                    C["review"][k] = text_to_lines(s)
                C["summary_table"] = [{k: v for k, v in r.items() if k != "optional" or v is True}   # 표가 채운 빈 값(NaN) 제거
                                      for r in sum_df.to_dict("records")]
                for key, df in chk.items():
                    C[key] = df.to_dict("records")
                if golf:
                    C["golf1"] = {r: text_to_lines(s) for r, s in golf["golf1"].items()}
                    C["golf2"] = {r: text_to_lines(s) for r, s in golf["golf2"].items()}
                for key, df in solar.items():
                    C[key] = df.to_dict("records")
                C["captions"].update(caps)
                C["zoning"] = {"national": text_to_lines(zn), "other": text_to_lines(zo)}
                save("문구 저장됨")
                st.rerun()                       # 입력칸 이름이 저장된 문구에 따라 바뀌므로 바로 다시 그린다

# ====================================================================== ⑤ hwpx
with tabs[4]:
    if not (P.content and P.maps):
        st.warning("③ 항목별 분석도와 ④ 문구 검토·수정이 준비되어야 합니다.")
    else:
        with st.container(key="panel_build"):
            tpl = config.template_path(P.project_type)
            st.write(f":blue[**■**] **양식({PROJECT_TYPES.get(P.project_type)}):** `{tpl}`")
            if not tpl.exists():
                st.error("검토서 양식 파일이 없습니다. 왼쪽 [설정]에서 경로를 지정하세요.")
            st.write(f":blue[**■**] **출력:** `{P.hwpx_path}`")
            missing = [MAP_TITLES[k] for k in pipeline.missing_maps(P)]
            if missing:
                st.warning("지도 없음: " + ", ".join(missing))
            pdf_too = st.checkbox("한글로 PDF 변환해 미리보기 (한컴오피스 필요, 약 30초)", value=False)
            if st.button("hwpx 생성", icon=":material/description:", type="primary"):
                from eia.hwpx.builder import OutputLocked
                res = None
                try:
                    with st.spinner("hwpx 작성 중…"):
                        res = pipeline.build_hwpx(P)
                except OutputLocked as e:
                    st.error(str(e))
                if res is None:
                    st.stop()
                save()
                st.session_state["build_res"] = res
                if pdf_too:
                    from eia.hwpx import render
                    try:
                        with st.spinner("PDF 변환 중…"):
                            pdf = render.to_pdf(res["path"])
                            st.session_state["pages"] = render.pdf_pages(pdf, P.dir / "_preview")
                            st.session_state["pdf"] = str(pdf)
                    except Exception as e:
                        st.error(f"PDF 변환 실패: {e}")
            res = st.session_state.get("build_res")
            if res:
                st.success(f"생성 완료 ({res['size'] / 1e6:.1f} MB)")
                if res["residual"]:
                    st.error("양식 문구 잔존: " + ", ".join(res["residual"]) + " — ④에서 확인하세요.")
                for w in res["warnings"]:
                    st.warning(w)
                with open(res["path"], "rb") as f:
                    st.download_button("hwpx 다운로드", f, icon=":material/download:", file_name=Path(res["path"]).name)
                if st.session_state.get("pdf") and os.path.exists(st.session_state["pdf"]):
                    with open(st.session_state["pdf"], "rb") as f:
                        st.download_button("PDF 다운로드", f, icon=":material/download:", file_name=Path(st.session_state["pdf"]).name)
                pages = st.session_state.get("pages") or []
                if pages:
                    st.subheader(f"미리보기 ({len(pages)}쪽)")
                    for i in range(0, len(pages), 3):
                        cols = st.columns(3)
                        for c, p in zip(cols, pages[i:i + 3]):
                            c.image(p, caption=Path(p).stem, use_container_width=True)
