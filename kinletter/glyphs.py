"""フォントの字を「1本線（中心線）」にする

輪郭フォントは そのまま書くと袋文字（二重線）になる。
字を画像にして skeletonize で中心線を取り出し、sknw で線（グラフの辺）として辿る。

結果は「字の画像の中のピクセル座標」で持ち、1字につき1回だけ計算してキャッシュする。
mm への変換（大きさ・位置・回転）は typeset.py が行う。
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class Glyph:
    rows: int                                   # 字の画像の高さ(px)
    width: int                                  # 字の画像の幅(px)
    lines: tuple[tuple[tuple[int, int], ...], ...]  # 中心線。各点は (row, col)


EMPTY = Glyph(0, 0, ())


class GlyphSource:
    """1つのフォントから単線グリフを作る（字ごとにキャッシュ）。"""

    def __init__(self, font_path: str | Path, em_px: int = 256, threshold: int = 100,
                 min_edge_px: int = 4, sample_px: int = 3):
        import freetype  # 重いので使うときに読む

        font_path = Path(font_path)
        if not font_path.exists():
            raise FileNotFoundError(f"フォントがありません: {font_path}")
        self.face = freetype.Face(str(font_path))
        self.face.set_pixel_sizes(0, em_px)
        self._ft = freetype
        self.em_px = em_px
        self.threshold = threshold
        self.min_edge_px = min_edge_px
        self.sample_px = sample_px
        self._cache: dict[str, Glyph] = {}
        # freetype の Face は同時に2つの処理から使えない（操作画面は複数人が同時にプレビューする）
        self._lock = threading.Lock()

    def has(self, ch: str) -> bool:
        with self._lock:
            return self.face.get_char_index(ord(ch)) != 0

    def get(self, ch: str) -> Glyph:
        g = self._cache.get(ch)
        if g is None:
            with self._lock:
                g = self._cache.get(ch)
                if g is None:
                    g = self._build(ch)
                    self._cache[ch] = g
        return g

    def _build(self, ch: str) -> Glyph:
        """ロックを持った状態で呼ぶこと。"""
        from skimage.morphology import skeletonize
        import sknw

        if self.face.get_char_index(ord(ch)) == 0:
            return EMPTY
        self.face.load_char(ch, self._ft.FT_LOAD_RENDER)
        bmp = self.face.glyph.bitmap
        rows, width = bmp.rows, bmp.width
        if rows == 0 or width == 0:
            return Glyph(rows, width, ())
        arr = np.array(bmp.buffer, dtype=np.uint8).reshape(rows, width)
        binary = arr > self.threshold
        if not binary.any():
            return Glyph(rows, width, ())
        skel = skeletonize(binary)
        if not skel.any():
            return Glyph(rows, width, ())
        graph = sknw.build_sknw(skel.astype(np.uint16), multi=True)
        lines = []
        for s, e, k in graph.edges(keys=True):
            ps = graph[s][e][k]["pts"]
            if len(ps) < self.min_edge_px:          # ヒゲは捨てる
                continue
            idx = list(range(0, len(ps), self.sample_px))
            if idx[-1] != len(ps) - 1:
                idx.append(len(ps) - 1)
            lines.append(tuple((int(ps[i][0]), int(ps[i][1])) for i in idx))
        return Glyph(rows, width, tuple(lines))
