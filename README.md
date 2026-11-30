# 환경입지검토서 작성 프로그램

대상지 주소(또는 shp)를 넣으면 다음을 차례로 처리해 hwpx 검토서를 만드는 Windows 프로그램입니다.
- GIS 분석
- 지도 작성 (사업 유형별 6~8종)
- 검토 문구 초안 작성(규칙 기반)
- 양식 hwpx 채우기

## 사업 유형 (v1.0.3~)
왼쪽 **🏗️ 사업 유형**에서 고릅니다. 유형에 따라 NAS의 작성예시를 양식으로 써서 구성이 바뀝니다.

| 유형 | 양식 | 구성 |
|---|---|---|
| 일반사업 | `00_자동화 보고서 양식\2_입지검토 작성예시\일반사업_입지검토.hwpx` | 종합 O/X, 검토사항·검토결과, ①②③ 중점검토, 지도 8종 |
| 골프장 | `00_자동화 보고서 양식\입지검토서 양식.hwpx` | 종합분석, ①②③, 골프장 중점평가항목·입지기준, 지도 8종 |
| 육상태양광 | `00_자동화 보고서 양식\2_입지검토 작성예시\육상태양광_입지검토.hwpx` | 종합 O/X(동시센서스·철새도래지 포함), 검토사항·검토결과, ①②③, 협의지침 회피·신중검토, 경사도 구간 면적표, 지도 6종(동시센서스·산사태 포함) |

- 작성예시에 남아 있는 다른 사업지의 지명·수치는 자동으로 찾아 잔존 여부를 경고합니다.
- 산사태위험지도: 생활안전지도 WMS(`safemap.go.kr/openapi2/IF_0046_WMS`, 키 `{nas_root}\API Key\생활안전정보_safemap.go.kr_산사태위험지도.txt`)로 지도를 그리고 대상지 내 1~4등급 비율을 계산해 협의지침 '산사태위험 1,2등급지'와 ③ 재해 항목을 판정합니다. 색→등급 대응은 `src\config.yaml`의 `landslide.colors`에서 바꿀 수 있습니다(짙은 빨강 220,16,16은 공식 범례 미확인으로 1등급에 포함).
- 결과물에서 '확인 필요'가 들어간 구절은 **붉은 글씨**로 표시됩니다. 작성예시에 있던 다른 글자색은 검은색으로 정리됩니다.

## 설치
1. [Releases](../../releases)에서 `EIA-SiteReview-Setup-<버전>.exe`를 내려받아 실행합니다. 관리자 권한은 필요 없습니다.
2. 바탕화면의 **환경입지검토서 작성** 아이콘을 누르면 전용 창이 열립니다.
3. 처음 실행하면 왼쪽 **⚙️ 설정**에서 경로를 확인합니다. 설정은 PC별로 `%LOCALAPPDATA%\EIA-SiteReview\settings.json`에 저장됩니다.

**NAS 자동 탐색 (v1.0.1~)**
- 설정된 NAS 경로가 없으면, 연결된 모든 드라이브에서 `00_Shared GIS Data` 폴더를 찾아 자동으로 지정합니다. 네트워크 드라이브를 먼저 찾습니다.
- 공유폴더 자체가 드라이브 최상위로 연결된 경우(예: `Y:\`가 곧 `00_Shared GIS Data`)도 찾습니다.
- 표식 폴더(임상도, API Key, 각종 보호지역 shp 등)가 2개 이상 있어야 NAS로 인정합니다.
- 드라이브 연결 없이 쓰는 PC는 설정에 UNC 경로(`\\서버\공유\00_Shared GIS Data`)를 한 번 입력하면 됩니다. **🔍 NAS 자동 찾기** 버튼으로 다시 탐색할 수도 있습니다.

| 설정 | 기본값 |
|---|---|
| NAS 공유 GIS 폴더 | `Z:\00_Shared GIS Data` |
| V-World 키 파일 | `{nas_root}\API Key\브이월드_회사계정_…txt` |
| 생태자연도 API 키 파일 | `{nas_root}\API Key\공공테이터포털_회사계정_data.go.kr_생태자연도.txt` |
| 양식(골프장/일반사업/육상태양광) | NAS `00_자동화 보고서 양식` 폴더 (`00_Shared GIS Data`와 같은 위치) — 위 '사업 유형' 표 참조 |
| 결과 저장 폴더 | `문서\환경입지검토` |

## 자료 출처
| 자료 | 출처 |
|---|---|
| 필지 경계, 하천망, 배경지도 | V-World API |
| 생태자연도 | 국립생태원 생태자연도 WFS API(공공데이터포털). 실패하면 NAS의 `생태자연도` shp로 대체 |
| 경사도 | SRTM 30m(자동, 참고값). 정밀 DEM GeoTIFF나 등고선 shp를 지정하면 10m 격자로 계산 |
| 임상도(gdb), 산줄기, 수질오염총량 단위유역·특대유역, 소하천, 저수지 | NAS 공유폴더 |

**보호지역 (v1.0.2~)**

| 보호지역 | 출처 | 비고 |
|---|---|---|
| 야생생물보호구역 / 특별보호구역 | V-World `LT_C_UM221` | API만 (NAS shp 삭제) |
| 자연공원(국립·도립·군립) | V-World `LT_C_WGISNPGUG/NPDO/NPGUN` | API만 (NAS shp 삭제) |
| 산림유전자원보호구역 | V-World `LT_C_UF151`(산림보호구역 중 해당 구분) | API만 (NAS shp 삭제) |
| 백두대간보호지역(핵심·완충) | V-World `LT_C_UF901` | API만 (NAS shp 삭제) |
| 국가유산보호구역 | V-World `LT_C_UO301` | API만 |
| 습지주변관리지역 | V-World `LT_C_UM901` | API만 (신규 항목) |
| 습지보호지역(국가·시도) | V-World `LT_C_UM901` **+** NAS shp | API에 연안(갯벌) 습지가 없어 병행 |
| 상수원보호구역 | V-World `LT_C_UM710` **+** NAS shp | API에 일부 지역(예: 온양)이 없어 병행 |
| 생태·경관보전지역, 수변구역, 수산자원보호구역, 철새도래지, 겨울철새 동시센서스, 내륙습지 | NAS shp | V-World에 레이어 없음 |

레이어와 출처는 `src\config.yaml`의 `protect` 항목에서 바꿀 수 있습니다.

API 키와 GIS 자료는 이 저장소에 포함하지 않습니다.

## 업데이트
- 프로그램은 시작할 때 GitHub Releases의 최신 버전을 확인합니다. 새 버전이 있으면 확인 창이 뜨고, 내려받은 뒤 다시 시작해 적용합니다. 왼쪽 **🔄 업데이트** 메뉴에서 직접 확인할 수도 있습니다.
- 새 버전 배포(관리자):
  1. `src\VERSION`의 버전을 올립니다.
  2. 아래 명령을 실행합니다.
     ```
     powershell -ExecutionPolicy Bypass -File installer\release.ps1 -Notes "변경 내용"
     ```
  3. 릴리스에 `eia-src.zip`(자동 업데이트용)과 설치 파일이 함께 올라갑니다.
- 패키지 목록(`src\requirements.txt`)이 바뀌면, 각 PC가 업데이트할 때 자동으로 설치합니다. Python 버전을 바꿀 때는 `-FullBuild`로 설치 파일을 새로 만들어 다시 설치해야 합니다.

## 개발
```
python -m venv .venv && .venv\Scripts\pip install -r src\requirements.txt pytest
.venv\Scripts\python -m pytest tests -q
.venv\Scripts\streamlit run src\app.py           # 개발용 실행
powershell -ExecutionPolicy Bypass -File installer\build.ps1   # 설치 파일 빌드 (Inno Setup 6 필요)
```

## 구조
```
src/
  launcher.py      실행기: 업데이트 확인 → 내부 서버 → 전용 창(Edge 앱 모드)
  app.py           화면 (Streamlit)
  config.yaml      레이어 레지스트리(NAS 상대경로, API 코드)
  eia/             분석(analysis), 지도(maps), 규칙(rules), hwpx 빌더(hwpx), 업데이트(updater)
installer/
  bootstrap.pyw    바로가기 진입점: 준비된 업데이트 적용 후 launcher 실행
  installer.iss    Inno Setup 스크립트
  build.ps1        Python 임베디드 런타임 + 패키지 + 설치 파일 빌드
  release.ps1      GitHub Release 배포
```

## 주의사항
- 경사도: SRTM 30m는 급경사를 과소평가합니다. 골프장의 25°·40% 판정에는 정밀 DEM을 쓰세요.
- 상수원·취수장 거리는 직선거리입니다. 유하거리는 따로 확인해야 합니다.
- 취수장 위치, 저수지 유효저수량, 별도관리지역은 자료가 없어 "확인 필요"로 표기됩니다.
