"""手紙の組み立て（作法どおりの型）

頭語・前文・末文・結語・後付けは定型で固定し、主文だけを差し込む（AI でも手入力でもよい）。
  拝啓 / 時候の挨拶（月から自動）、繁栄を喜ぶ言葉、日頃のお礼 / さて、主文 /
  末筆ながら… / 敬具（下揃え） / 日付（和暦） / 差出人（下揃え） / 宛名
作法の出典はポニーの letter-writing-guide.md。
"""
from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass

JIKO = {1: "新春の候", 2: "立春の候", 3: "早春の候", 4: "陽春の候", 5: "新緑の候", 6: "初夏の候",
        7: "盛夏の候", 8: "残暑の候", 9: "初秋の候", 10: "仲秋の候", 11: "晩秋の候", 12: "師走の候"}
PROSPERITY = "貴社ますますご清栄のこととお慶び申し上げます"
GRATITUDE = "平素は格別のお引き立てを賜り、厚く御礼申し上げます"
CLOSING_WISH = "末筆ながら、貴社のますますのご発展を心よりお祈り申し上げます"
HEADWORD, CLOSEWORD = "拝啓", "敬具"


@dataclass(frozen=True)
class Paragraph:
    text: str
    indent: int = 0          # 段落の頭を何字下げるか
    bottom: bool = False     # 下揃え（敬具・差出人）


_KANSUJI = "〇一二三四五六七八九"


def kansuji(n: int) -> str:
    """1〜99 を漢数字に（8→八, 11→十一, 26→二十六）。"""
    tens, ones = divmod(n, 10)
    s = ("" if tens <= 1 else _KANSUJI[tens]) + ("十" if tens else "")
    return s + (_KANSUJI[ones] if ones else "")


def wareki(d: _dt.date | None = None) -> str:
    """令和の日付（例: 令和八年十二月五日）。"""
    d = d or _dt.date.today()
    y = d.year - 2018
    return f"令和{'元' if y == 1 else kansuji(y)}年{kansuji(d.month)}月{kansuji(d.day)}日"


def atena(company: str = "", recipient: str = "") -> str:
    """宛名。氏名に敬称が無ければ「様」、会社だけなら「御中」。"""
    company, recipient = (company or "").strip(), (recipient or "").strip()
    if recipient:
        if not recipient.endswith(("様", "御中", "殿")):
            recipient += "　様"
        return f"{company}　{recipient}" if company else recipient
    return f"{company}　御中" if company else ""


_LABELS = ("主文案", "主文", "案", "本文", "下書き", "文面案", "文案")


def clean_body(text: str) -> str:
    """AI が付けがちな見出し・ラベル・箇条書き記号・マークダウンを除き、便箋に書ける本文だけにする。
    段落（改行）は残す。"""
    paras = []
    for ln in (text or "").splitlines():
        s = ln.strip()
        s = re.sub(r"^#{1,6}\s*", "", s)
        s = re.sub(r"^\s*[-*>・●○]\s*", "", s)
        s = re.sub(r"^(?:" + "|".join(_LABELS) + r")\s*[:：]?\s*$", "", s)
        s = re.sub(r"^(?:" + "|".join(_LABELS) + r")\s*[:：]\s*", "", s)
        for ch in "#*`>_":
            s = s.replace(ch, "")
        s = s.strip()
        if s:
            paras.append(s)
    return "\n".join(paras)


def compose(body: str, company: str = "", recipient: str = "", sender: str = "",
            date: _dt.date | None = None) -> list[Paragraph]:
    """主文から手紙全体（段落のリスト）を組み立てる。"""
    date = date or _dt.date.today()
    body = clean_body(body)
    if not body:
        raise ValueError("主文が空です")
    if not body.startswith("さて"):
        body = "さて、" + body

    paras = [Paragraph(HEADWORD),
             Paragraph(f"{JIKO[date.month]}、{PROSPERITY}。{GRATITUDE}。", indent=1)]
    paras += [Paragraph(p, indent=1) for p in body.split("\n")]
    paras += [Paragraph(f"{CLOSING_WISH}。", indent=1),
              Paragraph(CLOSEWORD, bottom=True),
              Paragraph(wareki(date), indent=1)]
    if sender:
        paras.append(Paragraph(sender, bottom=True))
    to = atena(company, recipient)
    if to:
        paras.append(Paragraph(to))
    return paras


def plain(text: str) -> list[Paragraph]:
    """書いたとおりにする（型を付けない）。1行＝1段落。行頭の全角スペース（字下げ）と空行（1列あける）はそのまま。"""
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        raise ValueError("本文が空です")
    return [Paragraph(ln.rstrip()) for ln in lines]


def to_plain_text(paras: list[Paragraph]) -> str:
    """確認用のプレーンテキスト（段落ごとに改行）。"""
    return "\n".join(("　" * p.indent) + p.text for p in paras)
