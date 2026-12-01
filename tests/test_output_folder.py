"""결과 저장 폴더 선택 테스트 (폴더 선택 창은 흉내낸다)."""
import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

from eia import config, winui

APP = str(Path(__file__).resolve().parent.parent / "src" / "app.py")


def test_pick_output_folder(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    old_out, new_out = tmp_path / "old", tmp_path / "new"
    (old_out / "기존대상지").mkdir(parents=True)
    (old_out / "기존대상지" / "project.json").write_text(json.dumps({"site": "기존대상지"}), encoding="utf-8")
    new_out.mkdir()
    s = dict(config.settings())
    s["output_dir"] = str(old_out)
    (data / "settings.json").write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
    monkeypatch.delenv("EIA_OUTPUT_DIR", raising=False)
    monkeypatch.setattr(config, "DATA_DIR", data)
    monkeypatch.setattr(config, "SETTINGS_PATH", data / "settings.json")
    monkeypatch.setattr(config, "_settings_cache", None)
    monkeypatch.setattr(winui, "pick_folder", lambda *a, **k: str(new_out))

    at = AppTest.from_file(APP, default_timeout=120).run()
    assert not at.exception, at.exception
    assert str(old_out) in [c.value for c in at.code]
    assert at.selectbox[0].value == "기존대상지"            # 기존 폴더의 프로젝트

    [b for b in at.button if b.key == "pick_out"][0].click().run()
    assert not at.exception, at.exception
    saved = json.loads((data / "settings.json").read_text(encoding="utf-8"))
    assert saved["output_dir"] == str(new_out)
    assert str(new_out) in [c.value for c in at.code]
    assert any("저장된 프로젝트가 없습니다" in i.value for i in at.info) or at.radio[0].value == "새 프로젝트"
    monkeypatch.setattr(config, "_settings_cache", None)


def test_picker_start_folder(tmp_path):
    """시작 폴더가 아직 없으면 가장 가까운 상위 폴더에서 연다."""
    assert winui.existing_folder(str(tmp_path)) == str(tmp_path)
    assert winui.existing_folder(str(tmp_path / "없는폴더" / "하위")) == str(tmp_path)
    assert winui.existing_folder("") is None and winui.existing_folder(None) is None
