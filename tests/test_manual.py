"""画面からの手動操作（位置・ジョグ・原点・枠の登録）"""
import json
import re
import time
from dataclasses import replace

import pytest

from kinletter.jobs.sqlite import SQLiteQueue
from kinletter.machine import UnsafeProgram
from kinletter.machine.fake import FakeMachine, FakeSerial
from kinletter.machine.grbl import GrblMachine
from kinletter.worker import Worker


class GrblSim:
    """GRBL のふり：機械座標・G54 オフセット・$10（WPos/MPos 表示）・$J ジョグ・G10 L2 を扱う。"""

    def __init__(self, mpos=(525.0, 40.0), send_wco=True, hidden=(0.0, 0.0)):
        self.hidden = list(hidden)      # 座標で動かすと足される見えないずれ（実機のくせ）
        self.mpos = list(mpos)
        self.wco = [0.0, 0.0]
        self.report_mpos = False        # $10=0 → WPos 表示（ポニーの設定）
        self.send_wco = send_wco        # False＝状態行に WCO を付けない機種
        self.lines = []

    def __call__(self, line):
        self.lines.append(line)
        if line == "?":
            if self.report_mpos:
                wco = f"|WCO:{self.wco[0]:.3f},{self.wco[1]:.3f},0.000" if self.send_wco else ""
                return f"<Idle|MPos:{self.mpos[0]:.3f},{self.mpos[1]:.3f},0.000|FS:0,0{wco}>"
            w = [self.mpos[i] - self.wco[i] for i in range(2)]
            return f"<Idle|WPos:{w[0]:.3f},{w[1]:.3f},0.000|FS:0,0>"
        if line == "$#":
            return (f"[G54:{self.wco[0]:.3f},{self.wco[1]:.3f},0.000]\n[G55:0.000,0.000,0.000]\n"
                    "[G92:0.000,0.000,0.000]\n[TLO:0.000]\nok")
        if line.startswith("$10="):
            self.report_mpos = line.endswith("1")
        elif line.startswith("$J=G91"):
            dx = float(re.search(r"X(-?[\d.]+)", line).group(1))
            dy = float(re.search(r"Y(-?[\d.]+)", line).group(1))
            self.mpos[0] += dx
            self.mpos[1] += dy
        elif re.match(r"(G90 )?G[01] X", line):          # 作業座標で動かす
            self.mpos = [float(re.search(r"X(-?[\d.]+)", line).group(1)) + self.wco[0] + self.hidden[0],
                         float(re.search(r"Y(-?[\d.]+)", line).group(1)) + self.wco[1] + self.hidden[1]]
        elif line.startswith("G10 L2 P1"):
            self.wco = [float(re.search(r"X(-?[\d.]+)", line).group(1)),
                        float(re.search(r"Y(-?[\d.]+)", line).group(1))]
        return "ok"


@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr("kinletter.machine.grbl.time.sleep", lambda _: None)


def _grbl(sim):
    return GrblMachine(port="TEST", serial_factory=lambda: FakeSerial(reply=sim))


def test_grbl_zero_and_jog(s, no_sleep):
    """電源を入れた位置がでたらめ（X525）でも、原点合わせのあとは 0,0 から動ける。"""
    sim = GrblSim(mpos=(525.0, 40.0))
    g = _grbl(sim)
    assert g.position() == (525.0, 40.0)
    with pytest.raises(UnsafeProgram):          # 原点がずれたままのジョグは止める
        g.jog(5, 0, s)
    assert g.zero_xy() == (0.0, 0.0)
    assert not sim.report_mpos                  # $10 は元に戻す
    assert "G10 L2 P1 X525.000 Y40.000" in sim.lines
    assert g.jog(10, 5, s) == (10.0, 5.0)
    assert any(l.startswith("$J=G91 G21 X10.000 Y5.000") for l in sim.lines)


def test_grbl_position_in_mpos_mode(no_sleep):
    sim = GrblSim(mpos=(30.0, 50.0))
    sim.report_mpos, sim.wco = True, [10.0, 20.0]
    assert _grbl(sim).position() == (20.0, 30.0)


def test_grbl_position_without_wco(s, no_sleep):
    """状態行が MPos で WCO を付けない機種でも、$# のずれを引いて作業座標で返す。
    （右上 Y180.7 へ動かしたのに Y141.3 と出た不具合：原点のずれ 39.4mm を引いていなかった）"""
    sim = GrblSim(mpos=(0.0, -39.4), send_wco=False)
    g = _grbl(sim)
    sim.report_mpos = True
    assert g.zero_xy() == (0.0, 0.0)
    sim.report_mpos = True                       # この機種は $10=0 でも MPos で返すとする
    g.run(["G90", "G0 X131.00 Y180.70"])
    assert g.position() == pytest.approx((131.0, 180.7))


def _worker(tmp_path, s, m):
    q = SQLiteQueue(tmp_path / "q.db")
    w = Worker(q, m, s, log=lambda _: None, sleep=lambda _: None, calibration_path=tmp_path / "calibration.json")
    return q, w


def _run(q, w, kind, **args):
    cid = q.add_command(kind, args)
    assert w.do_commands()
    return q.get_command(cid)


def test_measure_frame_from_screen(tmp_path, s):
    """左下で原点 → 右上へジョグ → 右上を登録、で枠が決まり、calibration.json に残る。"""
    q, w = _worker(tmp_path, s, FakeMachine(mpos=(300.0, 80.0)))
    c = _run(q, w, "set_origin")
    assert c["status"] == "done" and (c["result"]["x"], c["result"]["y"]) == (0.0, 0.0)
    _run(q, w, "jog", dx=100, dy=0)
    _run(q, w, "jog", dx=30, dy=90)
    _run(q, w, "jog", dx=0, dy=90)
    c = _run(q, w, "set_top_right")
    assert c["status"] == "done", c["result"]
    saved = json.loads((tmp_path / "calibration.json").read_text())
    assert (saved["frame_x0"], saved["frame_y0"], saved["frame_w"], saved["frame_h"]) == (0.0, 0.0, 130.0, 180.0)
    assert w.s.frame_w == 130.0
    assert q.calibration()["values"]["frame_h"] == 180.0      # 画面のプレビューにも届く


def test_top_right_needs_origin_first(tmp_path, s):
    q, w = _worker(tmp_path, s, FakeMachine(mpos=(5.0, 5.0)))
    c = _run(q, w, "set_top_right")
    assert c["status"] == "error" and "小さすぎます" in c["result"]["message"]


def test_unsafe_jog_is_refused(tmp_path, s):
    m = FakeMachine(mpos=(500.0, 0.0))
    q, w = _worker(tmp_path, s, m)
    c = _run(q, w, "jog", dx=1, dy=0)
    assert c["status"] == "error" and "可動域の外" in c["result"]["message"]
    assert m.mpos == [500.0, 0.0]


def test_goto_and_frame_trace(tmp_path, s):
    s = replace(s, frame_x0=0.0, frame_y0=0.0, frame_w=120.0, frame_h=180.0)
    m = FakeMachine()
    q, w = _worker(tmp_path, s, m)
    c = _run(q, w, "goto", to="top_right")
    assert (c["result"]["x"], c["result"]["y"]) == (120.0, 180.0)
    c = _run(q, w, "frame")
    assert c["status"] == "done"
    assert all(f"Z{s.travel_z:.2f}" in ln for ln in m.programs[-1] if " Z" in ln)   # なぞりはペンを上げたまま


def test_old_commands_are_dropped(tmp_path, s):
    q, w = _worker(tmp_path, s, FakeMachine())
    cid = q.add_command("jog", {"dx": 5, "dy": 0})
    with q._conn() as c:
        c.execute("UPDATE commands SET created=? WHERE id=?", (time.time() - 60, cid))
    assert not w.do_commands()
    assert q.get_command(cid)["status"] == "expired"


def test_goto_typed_coordinates(tmp_path, s):
    """画面で打ち込んだ座標へ動く。可動域の外や数字でないものは動かさない。"""
    m = FakeMachine()
    q, w = _worker(tmp_path, s, m)
    c = _run(q, w, "goto", to="xy", x=42.5, y=100)
    assert c["status"] == "done" and (c["result"]["x"], c["result"]["y"]) == (42.5, 100.0)
    assert "X42.5 Y100" in c["result"]["message"]
    n = len(m.programs)
    c = _run(q, w, "goto", to="xy", x=999, y=0)
    assert c["status"] == "error" and len(m.programs) == n           # 範囲の外なら何も送らない
    assert "動ける範囲の外" in c["result"]["message"]
    c = _run(q, w, "goto", to="xy", x="あ", y=0)
    assert c["status"] == "error" and "数字" in c["result"]["message"]


def test_set_frame_by_typing(tmp_path, s):
    """枠の数字を打ち込んで保存できる（ロボットは動かない）。おかしな値は保存しない。"""
    m = FakeMachine()
    q, w = _worker(tmp_path, s, m)
    c = _run(q, w, "set_frame", frame_x0="1.5", frame_y0=-2, frame_w=125, frame_h=182.5, text_dx=0.5, text_dy="")
    assert c["status"] == "done", c["result"]
    saved = json.loads((tmp_path / "calibration.json").read_text())
    assert (saved["frame_x0"], saved["frame_y0"], saved["frame_w"], saved["frame_h"], saved["text_dx"]) == (1.5, -2.0, 125.0, 182.5, 0.5)
    assert m.programs == []                                          # 動かしていない
    for bad, word in ((dict(frame_w=10), "30〜220"), (dict(frame_x0="あ"), "数字"), (dict(frame_y0=150, frame_h=180), "動ける範囲"),
                      (dict(text_dy=30), "ずれ")):
        c = _run(q, w, "set_frame", **bad)
        assert c["status"] == "error" and word in c["result"]["message"], (bad, c["result"])
    assert json.loads((tmp_path / "calibration.json").read_text())["frame_w"] == 125.0   # 失敗したら前のまま


def test_pen_up_goes_all_the_way_up(tmp_path, s, no_sleep):
    """「ペンを上げる」と矢印での移動は、退避高さ（いちばん上）まで上げる。"""
    m = FakeMachine()
    q, w = _worker(tmp_path, s, m)
    _run(q, w, "pen", to="down")
    assert f"G1 Z{s.pen_down_z:.2f} F{s.pen_feed}" in m.programs[-1]
    _run(q, w, "pen", to="up")
    assert f"G1 Z{s.travel_z:.2f} F{s.pen_feed}" in m.programs[-1]
    sim = GrblSim(mpos=(10.0, 10.0))
    _grbl(sim).jog(1, 0, s)
    assert f"G90 G1 Z{s.travel_z:.2f} F{s.pen_feed}" in sim.lines


def test_pen_height_calibration(tmp_path, s):
    """ペンを少しずつ下げて紙に着いたところで「紙に着く高さ」を保存。上げ位置は保存した高さから決まる。"""
    s = replace(s, pen_down_z=9.0, pen_up_z=5.8)
    m = FakeMachine()
    q, w = _worker(tmp_path, s, m)
    for dz in (1, 1, 0.2):
        c = _run(q, w, "pen_jog", dz=dz)
    assert c["status"] == "done" and c["result"]["z"] == 2.2
    c = _run(q, w, "set_pen_down")
    assert c["status"] == "done", c["result"]
    saved = json.loads((tmp_path / "calibration.json").read_text())
    assert (saved["pen_down_z"], saved["pen_up_z"]) == (2.2, -1.0)     # 書字中の浮き 3.2mm はそのまま
    assert w.s.travel_z == round(2.2 - s.travel_lift, 2)
    assert m.z == w.s.travel_z                                         # 保存したらペンを上げる
    c = _run(q, w, "pen", to="up")
    assert c["result"]["z"] == w.s.travel_z


def test_pen_z_out_of_range_is_refused(tmp_path, s):
    m = FakeMachine()
    q, w = _worker(tmp_path, s, m)
    m.z = 14.5
    c = _run(q, w, "pen_jog", dz=1)
    assert c["status"] == "error" and "可動域の外" in c["result"]["message"]


def test_set_travel_speed_and_tilt(tmp_path, s):
    """手紙の列の頭が1列ごとに下がる → 画面から移動の速さと傾きの直しを変えられる。"""
    m = FakeMachine()
    q, w = _worker(tmp_path, s, m)
    r = w._command("set_frame", {"travel_feed": "3000", "skew_comp": "0.25"})
    assert "移動の速さ 3000" in r["message"]
    assert w.s.travel_feed == 3000 and isinstance(w.s.travel_feed, int) and w.s.skew_comp == 0.25
    with pytest.raises(RuntimeError, match="移動の速さ"):
        w._command("set_frame", {"travel_feed": "50"})
    with pytest.raises(RuntimeError, match="傾き"):
        w._command("set_frame", {"skew_comp": "2"})


class ShortMachine(FakeMachine):
    """絶対座標の移動で Y が 39.4mm 手前に止まるロボット（実機で起きた症状）。相対移動は正しい。"""
    def run(self, program):
        super().run(program)
        if any(l.startswith("G0 ") for l in program):
            self.mpos[1] -= 39.4


def test_goto_fixes_short_stop(tmp_path, s):
    m = ShortMachine()
    q, w = _worker(tmp_path, s, m)
    r = w._command("goto", {"to": "xy", "x": 131, "y": 170})
    assert (r["x"], r["y"]) == pytest.approx((131.0, 170.0))
    assert "足しました" in r["message"]


def test_origin_cancels_hidden_offset(s, no_sleep):
    """実機のくせ：座標で動かすと Y が 39.4mm 手前に止まる（位置の答えもそこ）。
    「左下」で測って打ち消すと、右上 (131,170) へ座標で動かしたとき、本当に左下から 131・170 の所へ行く。"""
    sim = GrblSim(mpos=(10.0, 20.0), hidden=(0.0, -39.4))
    g = _grbl(sim)
    assert g.zero_xy(s) == pytest.approx((0.0, 0.0))
    assert sim.mpos == pytest.approx([10.0, 20.0])            # 左下へ戻っている
    assert g.hidden == pytest.approx([0.0, -39.4])
    g.run(["G90", "G0 X131.00 Y170.00"])
    assert sim.mpos == pytest.approx([141.0, 190.0])          # 実際に左下から (131,170)
    assert g.position() == pytest.approx((131.0, 170.0))


def test_origin_without_hidden_offset(s, no_sleep):
    sim = GrblSim(mpos=(10.0, 20.0))
    g = _grbl(sim)
    assert g.zero_xy(s) == pytest.approx((0.0, 0.0))
    assert g.hidden == [0.0, 0.0]
    assert sim.mpos == pytest.approx([10.0, 20.0])
