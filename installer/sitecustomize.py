r"""설치 런타임 전용: PC에 따로 설치된 Python 의 사용자 패키지 폴더를 쓰지 않는다.

런타임의 ._pth 에 'import site' 가 있으면(pywin32 .pth 처리에 필요) 사용자 패키지 폴더도 sys.path 에 들어온다.
build.ps1 이 이 파일을 runtime\Lib\site-packages 에 복사한다.
"""
import os
import site
import sys

_user = os.path.normcase(os.path.abspath(site.getusersitepackages()))
sys.path[:] = [p for p in sys.path
               if not (os.path.normcase(os.path.abspath(p)) + os.sep).startswith(_user + os.sep)]
site.ENABLE_USER_SITE = False
os.environ["PYTHONNOUSERSITE"] = "1"          # 하위 프로세스(서버·pip)에도 적용
