"""便箋への配置（列を罫線のマスに置き、枠に収まるか判定する）

2つの決め方があり、どちらも最後は同じ render() で線にする:
  auto_layout   … 手紙（段落）を、枠に収まる最大の文字高さで自動改行する
  manual_layout … 人が書いた改行どおり（1行＝1列）。行頭「＞」で下揃え、全角スペースで字下げ

座標の流れ:
  紙の座標（罫線のマスに置いた見た目）→ apply_skew → 機械に送る座標
プレビューは紙の座標、ロボットへは機械の座標を使う。乱数の種(seed)を同じにすれば、
プレビューと実際に書く線は完全に一致する。
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from .geometry import Strokes, apply_skew, bounds
from .glyphs import GlyphSource
from .letter import Paragraph
from .settings import Settings
from .typeset import CELL, column_length, typeset_column
from .wrap import wrap_paragraph

BOTTOM_MARKS = ("＞", ">")


@dataclass(frozen=True)
class Column:
    text: str
    bottom: bool = False     # 下揃え


@dataclass
class LayoutResult:
    columns: list[Column]
    h: float                               # 漢字の高さ(mm)
    paper: Strokes = field(default_factory=list)     # 紙の上での線（プレビュー用）
    machine: Strokes = field(default_factory=list)   # 傾き補正後（ロボットへ送る線）
    problems: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    over_columns: list[int] = field(default_factory=list)  # はみ出した列（0始まり）

    @property
    def ok(self) -> bool:
        return not self.problems

    def as_text(self) -> str:
        """レイアウト文字列（manual_layout にそのまま渡せる形）。"""
        return "\n".join(("＞" if c.bottom else "") + c.text for c in self.columns)


def max_columns(s: Settings) -> int:
    return int((s.frame_w + s.over_tol) // s.rule_pitch)


def rows_for(h: float, s: Settings) -> int:
    """文字高さ h で1列に入る全角の字数。"""
    return max(1, math.floor((s.frame_h + s.over_tol - h) / (h * CELL)) + 1)


# ─────────────── 列の決め方 ───────────────
def columns_from_paragraphs(paras: list[Paragraph], rows: int) -> list[Column]:
    cols: list[Column] = []
    for p in paras:
        if not p.text.strip():                 # 空行＝1列あける
            cols.append(Column(""))
            continue
        for t in wrap_paragraph("　" * p.indent + p.text, rows):
            cols.append(Column(t, bottom=p.bottom))
    return cols


def _fits(cols: list[Column], h: float, s: Settings) -> bool:
    if len(cols) > max_columns(s):
        return False
    return all(column_length(c.text, h, s) <= s.frame_h + s.over_tol for c in cols)


def choose_auto(paras: list[Paragraph], s: Settings) -> tuple[float, list[Column]] | None:
    """枠に収まる最大の文字高さ（0.1mm刻み）と、その時の列。収まらなければ None。"""
    h = s.fit_h_max
    while h >= s.fit_h_min - 1e-9:
        cols = columns_from_paragraphs(paras, rows_for(h, s))
        if _fits(cols, h, s):
            return round(h, 2), cols
        h = round(h - 0.1, 2)
    return None


def parse_manual(layout: str) -> list[Column]:
    cols = []
    for line in layout.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        t = line.rstrip()
        bottom = t.startswith(BOTTOM_MARKS)
        cols.append(Column(t[1:] if bottom else t, bottom))
    while cols and not cols[-1].text.strip():
        cols.pop()
    return cols


def auto_height(cols: list[Column], s: Settings) -> float:
    """いちばん長い列が枠に収まる最大の文字高さ（fit_h_max で頭打ち、0.1mm刻みで切り捨て）。"""
    units = max((column_length(c.text, 1.0, s) for c in cols if c.text.strip()), default=0.0)
    if not units:
        return s.fit_h_max
    return min(s.fit_h_max, math.floor((s.frame_h + s.over_tol) / units * 10) / 10.0)


# ─────────────── 線にする ───────────────
def render(cols: list[Column], h: float, glyphs: GlyphSource, s: Settings,
           seed: int | None = None) -> LayoutResult:
    rng = random.Random(seed)
    res = LayoutResult(columns=cols, h=h)
    right = s.frame_right + s.text_dx
    top = s.frame_top + s.text_dy
    bottom_y = s.frame_y0 + s.text_dy
    tol = s.over_tol

    if len(cols) > max_columns(s):
        res.problems.append(f"列が多すぎます（{len(cols)}列／この便箋は最大{max_columns(s)}列）")
    if h < s.fit_h_min - 1e-9:
        res.problems.append(f"文字高さ {h}mm は最小 {s.fit_h_min}mm 未満です")

    for i, col in enumerate(cols):
        if not col.text.strip():
            continue
        cx = right - s.rule_pitch / 2.0 - i * s.rule_pitch
        y_top = (bottom_y + column_length(col.text, h, s)) if col.bottom else top
        st, miss = typeset_column(col.text, h, cx, y_top, glyphs, s, rng)
        res.missing += miss
        if not st:
            continue
        x0, x1, y0, y1 = bounds(st)
        over = []
        if y0 < s.frame_y0 - tol or y1 > s.frame_top + tol:
            over.append("縦にはみ出し")
        if x0 < s.frame_x0 - tol:
            over.append("枠の左にはみ出し")
        if x1 > s.frame_right + tol:
            over.append("枠の右にはみ出し")
        if over:
            res.over_columns.append(i)
            res.problems.append(f"{i + 1}列目: {'・'.join(over)}")
        res.paper += st

    if not res.paper:
        res.problems.append("書く文字がありません")
    res.missing = sorted(set(res.missing))
    res.machine = apply_skew(res.paper, s.skew_comp, s.skew_x)
    res.problems += safety_problems(res.machine, s)
    return res


def safety_problems(machine: Strokes, s: Settings) -> list[str]:
    """機械の可動域（安全範囲）の外へ出る点があれば問題として返す。"""
    pts = [p for st in machine for p in st] + [(s.park_x, s.park_y)]
    for x, y in pts:
        if not (s.safe_x_min <= x <= s.safe_x_max and s.safe_y_min <= y <= s.safe_y_max):
            return [f"可動域の外の座標があります（X{x:.1f} Y{y:.1f}）。校正値を確認してください"]
    return []


def auto_layout(paras: list[Paragraph], glyphs: GlyphSource, s: Settings,
                seed: int | None = None) -> LayoutResult:
    chosen = choose_auto(paras, s)
    if chosen is None:
        h = s.fit_h_min
        cols = columns_from_paragraphs(paras, rows_for(h, s))
        res = render(cols, h, glyphs, s, seed)
        res.problems.insert(0, f"最小の文字高さ {s.fit_h_min}mm でも収まりません。"
                               f"文面を短くしてください（{len(cols)}列／最大{max_columns(s)}列）")
        return res
    h, cols = chosen
    return render(cols, h, glyphs, s, seed)


def manual_layout(layout: str, glyphs: GlyphSource, s: Settings, h: float | None = None,
                  seed: int | None = None) -> LayoutResult:
    cols = parse_manual(layout)
    return render(cols, h if h else auto_height(cols, s), glyphs, s, seed)
