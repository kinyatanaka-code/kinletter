"""折り返し・手紙の組み立て"""
import datetime as dt

from kinletter.letter import atena, clean_body, compose, kansuji, wareki
from kinletter.wrap import KINSOKU_HEAD, wrap_paragraph

from .conftest import BODY


def test_wrap_keeps_text_and_kinsoku():
    text = "さて、" + BODY
    for n in (8, 12, 17, 23):
        cols = wrap_paragraph(text, n)
        assert "".join(cols) == text
        assert not any(c[0] in KINSOKU_HEAD for c in cols), cols


def test_wrap_avoids_stray_short_column():
    text = "お話を伺い、御社の採用のお悩みに少しでもお力添えできればと感じております。"
    cols = wrap_paragraph(text, 34)
    assert len(cols) == 2
    assert min(len(c) for c in cols) >= 4      # 「ります。」だけの列にしない


def test_kansuji_and_wareki():
    assert [kansuji(n) for n in (1, 8, 10, 11, 26)] == ["一", "八", "十", "十一", "二十六"]
    assert wareki(dt.date(2026, 12, 5)) == "令和八年十二月五日"
    assert wareki(dt.date(2019, 5, 1)) == "令和元年五月一日"


def test_atena():
    assert atena("株式会社テスト", "山田太郎") == "株式会社テスト　山田太郎　様"
    assert atena("株式会社テスト", "") == "株式会社テスト　御中"
    assert atena("", "山田太郎様") == "山田太郎様"


def test_clean_body_removes_ai_noise():
    raw = "# 主文案\n\n**さて、**先日は誠にありがとうございました。\n- 今後ともよろしくお願いいたします。"
    assert clean_body(raw) == "さて、先日は誠にありがとうございました。\n今後ともよろしくお願いいたします。"


def test_compose_structure():
    paras = compose(BODY, "株式会社テスト", "山田太郎", sender="株式会社ネオキャリア", date=dt.date(2026, 12, 5))
    texts = [p.text for p in paras]
    assert texts[0] == "拝啓"
    assert texts[1].startswith("師走の候、")
    assert texts[2].startswith("さて、")
    assert texts[-4] == "敬具" and paras[-4].bottom
    assert texts[-3] == "令和八年十二月五日"
    assert paras[-2].bottom and texts[-1] == "株式会社テスト　山田太郎　様"


def test_plain_keeps_what_was_typed():
    from kinletter.letter import plain
    paras = plain("\n先日はありがとうございました。\n\n　今後ともよろしくお願いいたします。\n\n")
    assert [p.text for p in paras] == ["先日はありがとうございました。", "", "　今後ともよろしくお願いいたします。"]
    import pytest
    with pytest.raises(ValueError):
        plain(" \n \n")
