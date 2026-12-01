r"""설치 파일에 담을 런타임 검사. 하나라도 실패하면 종료 코드 1 (build.ps1 이 빌드를 중단한다).

사용: runtime\python.exe -B check_runtime.py <runtime 폴더> <src 폴더>
  1) 런타임 밖 패키지 폴더를 보지 않는가
  2) requirements.txt 의 의존성이 하위까지 모두 런타임 안에 있는가
  3) Visual C++ DLL 이 런타임에 들어 있는가
  4) 빈 사용자 폴더·최소 PATH 에서 내부 서버가 실제로 응답하고, 앱이 쓰는 패키지가 불러와지는가
"""
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from importlib import metadata
from pathlib import Path

from pip._vendor.packaging.requirements import Requirement
from pip._vendor.packaging.utils import canonicalize_name

rt, src = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
failed = []


def outside_paths():
    return [p for p in sys.path if "site-packages" in p.lower() and not Path(p).resolve().is_relative_to(rt)]


def missing_deps():
    inner = {canonicalize_name(d.metadata["Name"]): d
             for d in metadata.distributions(path=[str(rt / "Lib" / "site-packages")])}
    todo = [Requirement(s.strip()) for s in (src / "requirements.txt").read_text(encoding="utf-8-sig").splitlines()
            if s.strip() and not s.strip().startswith("#")]
    seen, missing = set(), set()
    while todo:
        r = todo.pop()
        d = inner.get(canonicalize_name(r.name))
        if d is None or (r.specifier and not r.specifier.contains(d.version, prereleases=True)):
            missing.add(str(r))
            continue
        key = (canonicalize_name(r.name), tuple(sorted(r.extras)))
        if key in seen:
            continue
        seen.add(key)
        for s in d.requires or []:
            q = Requirement(s)
            if q.marker is None or any(q.marker.evaluate({"extra": e}) for e in ["", *r.extras]):
                todo.append(q)
    return sorted(missing), len(inner)


def clean_env(home: Path) -> dict:
    root = os.environ.get("SystemRoot", r"C:\Windows")
    env = {"SystemRoot": root, "SystemDrive": os.environ.get("SystemDrive", "C:"),
           "PATH": rf"{root}\System32;{root}", "USERPROFILE": str(home), "EIA_DATA_DIR": str(home / "data"),
           "TEMP": str(home), "TMP": str(home), "MPLCONFIGDIR": str(home / "mpl"),
           "APPDATA": str(home / "Roaming"), "LOCALAPPDATA": str(home / "Local")}
    return env


def smoke(home: Path):
    py = str(rt / "python.exe")
    code = ("import sys; sys.path.insert(0, sys.argv[1]); "
            "import numpy, pandas, pyarrow, shapely, pyproj, shapefile, pyogrio, rasterio, scipy.ndimage, "
            "matplotlib.pyplot, PIL.Image, lxml.etree, yaml, folium, streamlit_folium, win32com.client, pymupdf; "
            "from eia import config, pipeline, updater; from eia.hwpx import fit; print('OK')")
    r = subprocess.run([py, "-B", "-X", "utf8", "-c", code, str(src)], env=clean_env(home), cwd=str(home),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    if r.returncode:
        failed.append("패키지 불러오기 실패:\n" + r.stderr[-1500:])
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = home / "server.log"
    with open(log, "w", encoding="utf-8") as f:
        p = subprocess.Popen([py, "-B", "-m", "streamlit", "run", str(src / "app.py"), "--server.port", str(port),
                              "--server.address", "127.0.0.1", "--server.headless", "true",
                              "--browser.gatherUsageStats", "false"],
                             env=clean_env(home), cwd=str(src), stdout=f, stderr=subprocess.STDOUT)
    ok = False
    try:
        end = time.time() + 120
        while time.time() < end and p.poll() is None and not ok:
            try:
                ok = urllib.request.urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=2).status == 200
            except Exception:
                time.sleep(0.5)
    finally:
        p.kill()
        p.wait()
    if not ok:
        failed.append("내부 서버 시작 실패:\n" + log.read_text(encoding="utf-8", errors="replace")[-1500:])


if outside_paths():
    failed.append(f"런타임 밖 패키지 폴더 사용: {outside_paths()}")
miss, count = missing_deps()
if miss:
    failed.append(f"런타임에 없는 의존성 {len(miss)}개: " + ", ".join(miss))
lack = [n for n in ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_atomic_wait.dll") if not (rt / n).is_file()]
if lack:
    failed.append("런타임에 없는 Visual C++ DLL: " + ", ".join(lack))
with tempfile.TemporaryDirectory(prefix="eia check ", ignore_cleanup_errors=True) as d:
    smoke(Path(d))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if failed:
    print("[런타임 검사 실패]\n" + "\n".join(failed))
    sys.exit(1)
print(f"[런타임 검사 통과] 패키지 {count}개, 외부 폴더 미사용, 서버 응답 확인")
