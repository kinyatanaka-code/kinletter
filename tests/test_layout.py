"""配置・プレビュー・Gコード"""
from dataclasses import replace

from kinletter.gcode import frame_program, strokes_program
from kinletter.geometry import apply_skew, bounds
from kinletter.layout import auto_layout, manual_layout, max_columns
from kinletter.letter import compose
from kinletter.preview import to_svg

from .conftest import BODY


def test_auto_layout_fits_frame(s, glyphs):
    res = auto_layout(compose(BODY, "株式会社テスト", "山田太郎", sender=s.sender), glyphs, s, seed=1)
    assert res.ok, res.problems
    assert s.fit_h_min <= res.h <= s.fit_h_max
    x0, x1, y0, y1 = bounds(res.paper)
    tol = s.over_tol + s.jit_pos
    assert x0 >= s.frame_x0 - tol and x1 <= s.frame_right + tol
    assert y0 >= s.frame_y0 - tol and y1 <= s.frame_top + tol
    assert len(res.columns) <= max_columns(s)


def test_same_seed_same_lines(s, glyphs):
    paras = compose(BODY)
    a = auto_layout(paras, glyphs, s, seed=42).machine
    b = auto_layout(paras, glyphs, s, seed=42).machine
    assert a == b                     # プレビューと実際の書字は同じ線


def test_too_long_is_rejected(s, glyphs):
    res = auto_layout(compose(BODY * 6), glyphs, s, seed=1)
    assert not res.ok
    assert "収まりません" in res.problems[0]


def test_manual_layout_bottom_and_overflow(s, glyphs):
    res = manual_layout("拝啓\n　さて、テストです。\n＞敬具", glyphs, s, seed=1)
    assert res.ok, res.problems
    assert res.columns[2].bottom
    keigu = [st for st in res.paper if max(x for x, _ in st) < s.frame_right - 2 * s.rule_pitch]
    assert min(y for st in keigu for _, y in st) < s.frame_y0 + res.h   # 敬具は枠の下端付近

    too_many = "\n".join(["あ"] * (max_columns(s) + 1))
    assert not manual_layout(too_many, glyphs, s).ok


def test_skew_lifts_left_side():
    st = [[(0.0, 0.0), (100.0, 0.0)]]
    out = apply_skew(st, skew_comp=0.1, skew_x=0.0)
    assert out[0][0] == (0.0, 10.0) and out[0][1] == (100.0, 0.0)


def test_program_pen_order(s):
    prog = strokes_program([[(10, 10), (20, 10), (20, 20)]], s)
    assert prog[:2] == ["G21", "G90"]
    down = f"G1 Z{s.pen_down_z:.2f} F{s.pen_feed}"
    up = f"G1 Z{s.pen_up_z:.2f} F{s.pen_feed}"
    i = prog.index("G0 X10.00 Y10.00")
    assert prog[i + 1] == down and prog[i + 2].startswith("G4")
    assert prog[i + 3:i + 5] == [f"G1 X20.00 Y10.00 F{s.feed}", f"G1 X20.00 Y20.00 F{s.feed}"]
    assert prog[i + 5] == up
    slow = strokes_program([[(10, 10), (11, 11)]], replace(s, travel_feed=3000))
    assert "G1 X10.00 Y10.00 F3000" in slow


def test_frame_program_stays_lifted(s):
    zs = [ln for ln in frame_program(s) if " Z" in ln]
    assert zs and all(f"Z{s.travel_z:.2f}" in ln for ln in zs)


def test_preview_svg(s, glyphs):
    res = auto_layout(compose(BODY), glyphs, s, seed=1)
    svg = to_svg(res, s, "テスト")
    assert svg.startswith("<svg") and svg.count("<polyline") == len(res.paper)


def test_glyphs_are_thread_safe(s):
    """操作画面では複数人が同時にプレビューする。フォントの読み取りが同時に走っても落ちない。"""
    import threading
    from kinletter.glyphs import GlyphSource
    g = GlyphSource(s.path(s.font))
    text = "貴社ますますご清栄のこととお慶び申し上げます平素は格別のお引き立てを賜り厚く御礼"
    errors = []

    def work():
        try:
            for ch in text:
                g.get(ch)
        except Exception as e:          # pragma: no cover - 失敗時だけ
            errors.append(e)

    threads = [threading.Thread(target=work) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors


def test_plain_and_template_modes(s, glyphs):
    """既定は書いたとおり（空行＝1列あける）。letter_template=true で拝啓〜敬具の型を付ける。"""
    from kinletter.jobs import Job
    from kinletter.pipeline import layout_job
    job = Job(id="1", company="株式会社テスト", recipient="山田太郎", body="一行目です。\n\n　三行目です。")
    res = layout_job(job, s)
    assert [c.text for c in res.columns] == ["一行目です。", "", "　三行目です。"] and res.ok
    res = layout_job(job, replace(s, letter_template=True))
    texts = [c.text for c in res.columns]
    assert texts[0] == "拝啓" and "敬具" in texts and texts[-1].startswith("株式会社テスト")
