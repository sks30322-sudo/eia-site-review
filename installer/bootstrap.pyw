"""설치 폴더의 진입점 (바로가기 대상). 업데이트가 준비되어 있으면 src를 교체한 뒤 실행기를 시작한다.

이 파일은 설치 프로그램으로만 배포되며 자동 업데이트 대상이 아니다(최소 기능 유지).
"""
import os
import runpy
import shutil
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent
SRC = APP / "src"
DATA = Path(os.environ.get("EIA_DATA_DIR") or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "EIA-SiteReview")
STAGED = DATA / "update" / "src.new"
READY = DATA / "update" / "READY"


def apply_update():
    if not (READY.exists() and STAGED.exists()):
        return
    old = APP / "src.old"
    shutil.rmtree(old, ignore_errors=True)
    try:
        os.replace(SRC, old)
        shutil.move(str(STAGED), str(SRC))
        READY.unlink(missing_ok=True)
        shutil.rmtree(old, ignore_errors=True)
    except Exception:
        if not SRC.exists() and old.exists():      # 실패 시 되돌림
            os.replace(old, SRC)


apply_update()
sys.path.insert(0, str(SRC))
os.chdir(SRC)
runpy.run_path(str(SRC / "launcher.py"), run_name="__main__")
