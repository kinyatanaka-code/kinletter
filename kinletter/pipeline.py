"""Job（1通の依頼）→ 便箋に置いた線。プレビューも実際の書字もここを通る。"""
from __future__ import annotations

import datetime as _dt

from .glyphs import GlyphSource
from .jobs import Job
from .layout import LayoutResult, auto_layout, manual_layout
from .letter import compose, plain
from .settings import Settings

_glyph_cache: dict[tuple, GlyphSource] = {}


def glyph_source(s: Settings) -> GlyphSource:
    """同じフォント・同じ単線化設定なら使い回す（字の単線化は1字1回だけ）。"""
    key = (str(s.path(s.font)), s.em_px, s.threshold, s.min_edge_px, s.sample_px)
    if key not in _glyph_cache:
        _glyph_cache[key] = GlyphSource(s.path(s.font), s.em_px, s.threshold, s.min_edge_px, s.sample_px)
    return _glyph_cache[key]


def layout_job(job: Job, s: Settings, date: _dt.date | None = None) -> LayoutResult:
    glyphs = glyph_source(s)
    if job.layout.strip():
        return manual_layout(job.layout, glyphs, s, h=job.h or None, seed=job.seed)
    if s.letter_template:
        paras = compose(job.body, job.company, job.recipient, sender=s.sender, date=date)
    else:
        paras = plain(job.body)
    return auto_layout(paras, glyphs, s, seed=job.seed)
