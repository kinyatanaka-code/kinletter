"""1列ぶんの縦書きを線にする（字の大きさ・字送り・句読点・回転の作法）

ポニーの skeleton2gcode.text_to_strokes（縦書き部分）を移植。
  ・漢字は h、ひらがなは h × kana_ratio。「お慶び」「ご清栄」の お/ご は漢字サイズ
  ・ひらがな同士は縦送りを詰める（kana_adv_ratio）。それ以外は全角マス 1.05h
  ・、。は字の右上に寄せる。ー「」（）などは90度回す
  ・字だけ char_shrink 分小さく（マスと字送りはそのまま）
  ・文字位置にわずかなゆらぎ（jit_pos）
"""
from __future__ import annotations

import random

from .geometry import Strokes, optimize_strokes
from .glyphs import GlyphSource
from .settings import Settings

ROTATE_VERTICAL = set("ーｰ－—―‐〜～「」『』（）()")
PUNCT_TOPRIGHT = set("、。，．")
CELL = 1.05   # 全角マスの縦送り ÷ 漢字の高さ


def is_hiragana(ch: str) -> bool:
    return 0x3040 <= ord(ch) <= 0x309F


def _honor_prefix(text: str, i: int) -> bool:
    """「お」「ご」の次が漢字など（ひらがな・空白以外）なら接頭辞扱い。"""
    nxt = text[i + 1] if i + 1 < len(text) else ""
    return text[i] in ("お", "ご") and nxt not in ("", "\n", "　", " ") and not is_hiragana(nxt)


def advance(text: str, i: int, h: float, s: Settings) -> float:
    """i 文字目の次の字までの縦送り(mm)。"""
    ch = text[i]
    tight = is_hiragana(ch) and not _honor_prefix(text, i)
    return h * (s.kana_adv_ratio if tight else CELL)


def column_length(text: str, h: float, s: Settings) -> float:
    """1列の長さ(mm)＝先頭マスの上端から最後のマスの下端まで。線を作らずに計算できる。"""
    advs = [advance(text, i, h, s) for i in range(len(text))]
    return sum(advs[:-1]) + h if advs else 0.0


def typeset_column(text: str, h: float, cx: float, y_top: float, glyphs: GlyphSource,
                   s: Settings, rng: random.Random | None = None) -> tuple[Strokes, list[str]]:
    """列の中心 X = cx、1文字目のマスの上端 Y = y_top に縦書きする。
    返り値: (線, フォントに無かった字)。線は字ごとに連結最適化済み（字をまたがない）。"""
    rng = rng or random.Random()
    kana_h = h * s.kana_ratio
    strokes: Strokes = []
    missing: list[str] = []
    ycur = y_top

    for i, ch in enumerate(text):
        if ch.isspace():                       # 空白（全角含む）は全角マス1つ
            ycur -= h * CELL
            continue
        if not glyphs.has(ch):
            missing.append(ch)
            ycur -= h * CELL
            continue

        if ch in PUNCT_TOPRIGHT:
            ch_h = kana_h
        elif _honor_prefix(text, i):
            ch_h = h
        elif is_hiragana(ch):
            ch_h = kana_h
        else:
            ch_h = h
        ch_h = max(ch_h - s.char_shrink, 1.0)

        g = glyphs.get(ch)
        scale = ch_h / s.em_px
        cy = ycur - h / 2.0                    # マスの中心（かなもマス中心に置く）
        jx = rng.uniform(-s.jit_pos, s.jit_pos)
        jy = rng.uniform(-s.jit_pos, s.jit_pos)
        hr, hw = g.rows / 2.0, g.width / 2.0
        char_lines: Strokes = []
        for line in g.lines:
            pts = []
            for r, c in line:
                if ch in ROTATE_VERTICAL:      # 90度回す（時計回り）
                    x = cx + (hr - r) * scale * s.glyph_x
                    y = cy - (c - hw) * scale * s.glyph_y
                elif ch in PUNCT_TOPRIGHT:     # 右上に寄せる
                    x = cx + (c - hw) * scale * s.glyph_x + s.rule_pitch * 0.28
                    y = cy + (hr - r) * scale * s.glyph_y + ch_h * 0.30
                else:
                    x = cx + (c - hw) * scale * s.glyph_x
                    y = cy + (hr - r) * scale * s.glyph_y
                pts.append((x + jx, y + jy))
            char_lines.append(pts)
        strokes.extend(optimize_strokes(char_lines, gap=s.join_gap))
        ycur -= advance(text, i, h, s)

    return strokes, missing
