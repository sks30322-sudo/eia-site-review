"""내보낼 hwpx 가 열려 있을 때: 오류 화면 대신 닫으라는 안내."""
import os
from pathlib import Path

import pytest

from eia.hwpx import builder


def test_locked_output_gives_close_message(tmp_path, monkeypatch):
    out = tmp_path / "검토서.hwpx"
    out.write_bytes(b"x")
    real_open = open

    def deny(path, mode="r", *a, **k):
        if str(path) == str(out) and "a" in mode:
            raise PermissionError(5, "denied")
        return real_open(path, mode, *a, **k)

    monkeypatch.setattr("builtins.open", deny)
    with pytest.raises(builder.OutputLocked) as e:
        builder.check_writable(out)
    assert "닫은 뒤" in str(e.value) and "검토서.hwpx" in str(e.value)


def test_unlocked_output_passes(tmp_path):
    builder.check_writable(tmp_path / "새파일.hwpx")
    f = tmp_path / "있는파일.hwpx"
    f.write_bytes(b"x")
    builder.check_writable(f)
