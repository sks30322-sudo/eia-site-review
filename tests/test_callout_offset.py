"""'설명상자 좌우 이동 / 상하 이동(%)' 입력 변환."""
import pytest

from eia.maps.layers import format_percent, parse_percent


@pytest.mark.parametrize("text, ratio", [("", None), ("  ", None), ("20", 0.2), ("-20", -0.2), ("25%", 0.25),
                                         ("0", 0.0), ("\u221210", -0.1), ("-100", -1.0)])
def test_parse(text, ratio):
    assert parse_percent(text) == ratio


@pytest.mark.parametrize("text", ["abc", "0,2", "101", "-101", "nan", "inf", "20%%x"])
def test_parse_invalid(text):
    with pytest.raises(ValueError):
        parse_percent(text)


@pytest.mark.parametrize("ratio, text", [(None, ""), (0.2, "20"), (-0.25, "-25"), (0.07, "7"), (0.125, "12.5")])
def test_saved_ratio_shown_as_percent(ratio, text):
    """이전에 비율(0.2)로 저장한 값은 20(%)으로 보이고, 다시 읽어도 같다."""
    assert format_percent(ratio) == text
    assert parse_percent(text) == (None if ratio is None else pytest.approx(ratio))
