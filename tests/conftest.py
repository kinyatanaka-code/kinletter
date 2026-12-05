from dataclasses import replace

import pytest

from kinletter.settings import ROOT, Settings

BODY = ("この度は貴重なお時間をいただき、誠にありがとうございました。"
        "お話を伺い、御社の採用のお悩みに少しでもお力添えできればと、改めて感じております。"
        "今後ともご縁を大切に、誠心誠意ご支援してまいります。")


@pytest.fixture
def s() -> Settings:
    # テストは既定値（ファイルの設定・校正に左右されない）
    return replace(Settings(), font=str(ROOT / "fonts" / "HitoriGothic.ttf"), confirm_each_sheet=False)


@pytest.fixture
def glyphs(s):
    from kinletter.pipeline import glyph_source
    return glyph_source(s)
