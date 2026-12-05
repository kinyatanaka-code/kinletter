"""主文を AI（Claude API）で書く。頭語・前文・末文・結語は letter.py の定型が付ける。

API キーは 環境変数 ANTHROPIC_API_KEY か secrets/anthropic_key.txt。コードには書かない。
"""
from __future__ import annotations

import os

from .letter import clean_body
from .settings import ROOT, Settings

SYSTEM_PROMPT = """あなたは法人営業の「手書きDM」の主文を書くプロのコピーライターです。
手紙の頭語・前文（時候の挨拶など）・末文・結語は別で用意されるので、
あなたが書くのは「さて、」に続く【主文】だけです。

# 方針
- 商談状況に応じて、相手の背中を押す内容を、押しつけず誠意をもって書く
- 上申で詰まっている相手 → 上申を通しやすくする材料（導入効果・他社事例・リスクの小ささ）を簡潔に
- 決裁前で止まっている相手 → 決断を後押しする一言（期限のメリット・担当者への信頼・導入後のサポート）
- 手書きの強みは「人の手で書かれた誠意」。売り込み一辺倒にせず、相手への配慮と感謝を軸に

# 形式
- 「さて、」で始める
- 3〜5文、全体で200字以内（便箋1枚に手書きできる分量）
- 出力は主文の本文だけ（見出し・ラベル・説明・マークダウンを付けない）"""


def _api_key() -> str:
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    f = ROOT / "secrets" / "anthropic_key.txt"
    if not key and f.exists():
        key = f.read_text(encoding="utf-8").strip()
    if not key:
        raise RuntimeError("API キーがありません（ANTHROPIC_API_KEY か secrets/anthropic_key.txt）")
    return key


def generate_body(company: str, situation: str, s: Settings, recipient: str = "") -> str:
    from anthropic import Anthropic

    client = Anthropic(api_key=_api_key())
    user = (f"## 宛先企業\n{company}\n\n## 宛名\n{recipient or '（担当者様）'}\n\n"
            f"## 商談状況・相手の心理\n{situation}\n\n"
            "上記を踏まえ、背中を押す手紙の【主文】（「さて、」に続く部分）を書いてください。")
    resp = client.messages.create(
        model=s.ai_model, max_tokens=800,
        system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user}])
    return clean_body("".join(b.text for b in resp.content if b.type == "text"))
