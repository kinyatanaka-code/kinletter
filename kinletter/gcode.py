"""線 → GRBL の命令（Gコード）。ここは文字列を作るだけで、機械には触らない。

この機体のペンは Z 軸で、向きが一般と逆（Z大で紙に着く）。値は Settings が持つ。
1本の線 = 渡り(G0) → ペン下げ → 描く(G1…) → ペン上げ。上下の直後に G4 で待ち、
Z の動きが終わる前に XY が動き出して線がかすれるのを防ぐ。
"""
from __future__ import annotations

from .geometry import Strokes
from .settings import Settings


def _travel(x: float, y: float, s: Settings) -> str:
    if s.travel_feed:
        return f"G1 X{x:.2f} Y{y:.2f} F{s.travel_feed}"
    return f"G0 X{x:.2f} Y{y:.2f}"


def header(s: Settings) -> list[str]:
    return ["G21", "G90", f"G1 Z{s.pen_up_z:.2f} F{s.pen_feed}", f"G4 P{s.dwell_up:.3f}"]


def strokes_program(strokes: Strokes, s: Settings, park: bool = False) -> list[str]:
    """線の並びを、単独で実行できる命令列にする（先頭で単位・座標系・ペン上げを毎回宣言）。"""
    prog = header(s)
    for st in strokes:
        if not st:
            continue
        x0, y0 = st[0]
        prog.append(_travel(x0, y0, s))
        prog.append(f"G1 Z{s.pen_down_z:.2f} F{s.pen_feed}")
        prog.append(f"G4 P{s.dwell_down:.3f}")
        for x, y in st[1:]:
            prog.append(f"G1 X{x:.2f} Y{y:.2f} F{s.feed}")
        prog.append(f"G1 Z{s.pen_up_z:.2f} F{s.pen_feed}")
        prog.append(f"G4 P{s.dwell_up:.3f}")
    if park:
        prog += park_program(s)
    return prog


def park_program(s: Settings) -> list[str]:
    """ペンを退避高さまで上げて、書き終わりの位置へ戻る。"""
    return [f"G1 Z{s.travel_z:.2f} F{s.pen_feed}", f"G4 P{s.dwell_up:.3f}", _travel(s.park_x, s.park_y, s)]


def frame_program(s: Settings) -> list[str]:
    """便箋の枠を、ペンを退避高さに上げたままなぞる（位置合わせ用。書かない）。"""
    x0, y0, x1, y1 = s.frame_x0, s.frame_y0, s.frame_right, s.frame_top
    prog = ["G21", "G90", f"G1 Z{s.travel_z:.2f} F{s.pen_feed}", f"G4 P{s.dwell_up:.3f}"]
    for x, y in [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]:
        prog += [_travel(x, y, s), "G4 P0.4"]
    return prog + [_travel(s.park_x, s.park_y, s)]


def chunks(strokes: Strokes, n: int) -> list[Strokes]:
    return [strokes[i:i + n] for i in range(0, len(strokes), max(1, n))]
