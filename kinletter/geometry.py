"""線（ストローク）の小道具。座標はすべて mm。

Stroke  = 点 (x, y) の並び。ペンを下ろして端から端まで1筆で書く
Strokes = Stroke の並び（書く順）
"""
from __future__ import annotations

Point = tuple[float, float]
Stroke = list[Point]
Strokes = list[Stroke]


def bounds(strokes: Strokes) -> tuple[float, float, float, float]:
    """(x最小, x最大, y最小, y最大)。"""
    xs = [x for st in strokes for x, _ in st]
    ys = [y for st in strokes for _, y in st]
    if not xs:
        return (0.0, 0.0, 0.0, 0.0)
    return min(xs), max(xs), min(ys), max(ys)


def translate(strokes: Strokes, dx: float, dy: float) -> Strokes:
    return [[(x + dx, y + dy) for x, y in st] for st in strokes]


def optimize_strokes(strokes: Strokes, gap: float = 1.0) -> Strokes:
    """近い線を繋ぎ、最近傍順に並べてペン上下と空走を減らす（見た目は変わらない）。
    gap(mm) 以内の端点同士はペンを上げずに繋ぐ。"""
    if len(strokes) <= 1:
        return [list(s) for s in strokes]
    g2 = gap * gap
    remaining = [list(s) for s in strokes]
    cur = remaining.pop(0)
    out: Strokes = []
    while remaining:
        cx, cy = cur[-1]
        best_i, best_d2, best_rev = 0, None, False
        for i, st in enumerate(remaining):
            ds = (st[0][0] - cx) ** 2 + (st[0][1] - cy) ** 2
            de = (st[-1][0] - cx) ** 2 + (st[-1][1] - cy) ** 2
            if best_d2 is None or ds < best_d2:
                best_i, best_d2, best_rev = i, ds, False
            if de < best_d2:
                best_i, best_d2, best_rev = i, de, True
        nxt = remaining.pop(best_i)
        if best_rev:
            nxt = nxt[::-1]
        if best_d2 <= g2:
            cur = cur + nxt
        else:
            out.append(cur)
            cur = nxt
    out.append(cur)
    return out


def apply_skew(strokes: Strokes, skew_comp: float, skew_x: float) -> Strokes:
    """機械のゆがみを打ち消す（紙の座標 → 機械に送る座標）。必ず配置の「後」に掛ける。
    skew_comp: 右端を基準に、左へ行くほど Y を持ち上げる（右→左で下がる癖の相殺）
    skew_x   : 上端を基準に、下へ行くほど X を右へ寄せる（列が左へ流れる癖の相殺）"""
    if not (skew_comp or skew_x) or not strokes:
        return [list(s) for s in strokes]
    _, mx, _, my = bounds(strokes)
    return [[(x + skew_x * (my - y), y + skew_comp * (mx - x)) for x, y in st] for st in strokes]
