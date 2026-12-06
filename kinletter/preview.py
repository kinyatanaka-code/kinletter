"""配置の結果を SVG の絵にする（ロボットなしで仕上がりを確認）

描くもの: 書ける領域の枠、罫線（列のマス）、ロボットが書く線そのもの、はみ出した列の赤い帯。
線は傾き補正の前（＝紙の上での見た目）。
"""
from __future__ import annotations

from html import escape

from .layout import LayoutResult
from .settings import Settings

MARGIN = 10.0


def to_svg(res: LayoutResult, s: Settings, title: str = "", footer: bool = True) -> str:
    x0, y0 = s.frame_x0 - MARGIN, s.frame_y0 - MARGIN
    w, h = s.frame_w + 2 * MARGIN, s.frame_h + 2 * MARGIN + 12
    top = s.frame_top + MARGIN

    def X(x):
        return x - x0

    def Y(y):          # 機械の Y は上向き、SVG は下向き
        return top - y

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:.1f} {h:.1f}" '
           f'width="{w * 4:.0f}" height="{h * 4:.0f}">',
           f'<rect x="0" y="0" width="{w:.1f}" height="{h:.1f}" fill="#fbfaf6"/>']
    right = s.frame_right + s.text_dx
    n = int((s.frame_w + s.over_tol) // s.rule_pitch)
    for i in sorted(set(res.over_columns)):
        cx = right - s.rule_pitch * (i + 1)
        out.append(f'<rect x="{X(cx):.2f}" y="{Y(s.frame_top):.2f}" width="{s.rule_pitch:.2f}" '
                   f'height="{s.frame_h:.2f}" fill="#f6c9c9"/>')
    for i in range(n + 1):
        lx = right - i * s.rule_pitch
        out.append(f'<line x1="{X(lx):.2f}" y1="{Y(s.frame_top):.2f}" x2="{X(lx):.2f}" '
                   f'y2="{Y(s.frame_y0):.2f}" stroke="#c9d6e8" stroke-width="0.2"/>')
    out.append(f'<rect x="{X(s.frame_x0):.2f}" y="{Y(s.frame_top):.2f}" width="{s.frame_w:.2f}" '
               f'height="{s.frame_h:.2f}" fill="none" stroke="#8a9bb3" stroke-width="0.3" stroke-dasharray="1.5 1"/>')
    for st in res.paper:
        pts = " ".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in st)
        out.append(f'<polyline points="{pts}" fill="none" stroke="#1d2a5a" stroke-width="0.45" '
                   f'stroke-linecap="round" stroke-linejoin="round"/>')
    if not footer:
        out.append("</svg>")
        return "\n".join(out)
    status = "OK" if res.ok else "NG: " + " / ".join(res.problems)
    info = f"{title}  文字{res.h}mm・{len(res.columns)}列・線{len(res.paper)}本  {status}"
    out.append(f'<text x="2" y="{h - 3:.1f}" font-size="3.2" fill="{"#1d2a5a" if res.ok else "#b3261e"}" '
               f'font-family="sans-serif">{escape(info.strip())}</text>')
    out.append("</svg>")
    return "\n".join(out)
