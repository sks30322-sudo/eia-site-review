"""한컴오피스 COM으로 hwpx → PDF 변환, PDF → 쪽별 PNG (검증·미리보기용).

한글이 설치된 Windows에서만 동작한다. 별도 프로세스로 실행해 대화상자로 멈추면 시간 제한으로 끊는다.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

_SCRIPT = r'''
import sys, pythoncom, win32com.client as w
src, dst = sys.argv[1], sys.argv[2]
pythoncom.CoInitialize()
hwp = w.gencache.EnsureDispatch("HWPFrame.HwpObject")
try:
    hwp.RegisterModule("FilePathCheckDLL", "FilePathCheckerModule")
except Exception:
    pass
try:
    hwp.XHwpWindows.Item(0).Visible = False
except Exception:
    pass
ok = hwp.Open(src, "HWPX", "forceopen:true")
if not ok:
    print("OPEN_FAIL"); hwp.Quit(); sys.exit(2)
hwp.SaveAs(dst, "PDF", "")
print("PAGES", hwp.PageCount)
hwp.Clear(1)
hwp.Quit()
'''


def to_pdf(hwpx: str | Path, pdf: str | Path | None = None, timeout: int = 180) -> Path:
    hwpx = Path(hwpx).resolve()
    pdf = Path(pdf).resolve() if pdf else hwpx.with_suffix(".pdf")
    r = subprocess.run([sys.executable, "-c", _SCRIPT, str(hwpx), str(pdf)],
                       capture_output=True, text=True, timeout=timeout)
    if not pdf.exists():
        raise RuntimeError(f"PDF 변환 실패: {r.stdout.strip()} {r.stderr.strip()[-400:]}")
    return pdf


def pdf_pages(pdf: str | Path, out_dir: str | Path, zoom: float = 1.2) -> list[str]:
    import pymupdf
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    with pymupdf.open(pdf) as doc:
        for i, page in enumerate(doc):
            p = out_dir / f"page_{i + 1:02d}.png"
            page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(p)
            paths.append(str(p))
    return paths
