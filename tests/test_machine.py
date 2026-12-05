"""機械の層（ロボットなし：偽の機械・偽のシリアル）"""
from dataclasses import replace

import pytest

from kinletter.machine import Cancelled, Control, MachineError, UnsafeProgram, draw, run_safely
from kinletter.machine.fake import FakeMachine, FakeSerial
from kinletter.machine.grbl import GrblError, GrblMachine

STROKES = [[(20.0 + i, 50.0), (21.0 + i, 60.0)] for i in range(25)]


def test_unsafe_program_is_never_sent(s):
    m = FakeMachine()
    with pytest.raises(UnsafeProgram):
        run_safely(m, ["G21", "G0 X500.00 Y10.00"], s)
    assert m.programs == []


def test_draw_chunks_and_parks(s):
    m = FakeMachine()
    progress = []
    draw(m, STROKES, replace(s, chunk=10), on_progress=lambda d, n: progress.append(d), log=lambda _: None)
    assert progress == [10, 20, 25]
    assert len(m.programs) == 4                      # 3チャンク＋戻り
    assert m.programs[-1][-1] == f"G0 X{s.park_x:.2f} Y{s.park_y:.2f}"


def test_retry_after_disconnect(s, monkeypatch):
    monkeypatch.setattr("kinletter.machine.time.sleep", lambda _: None)
    m = FakeMachine(fail_times=2)
    draw(m, STROKES[:3], s, log=lambda _: None)
    assert len(m.programs) == 2


def test_cancel_parks_and_raises(s):
    m = FakeMachine()
    c = Control()
    c.cancel()
    with pytest.raises(Cancelled):
        draw(m, STROKES, s, control=c, log=lambda _: None)
    assert len(m.programs) == 1 and "G0 X20.00 Y20.00" in m.programs[0][-1]


def test_grbl_streams_every_line(monkeypatch):
    monkeypatch.setattr("kinletter.machine.grbl.time.sleep", lambda _: None)
    ser = FakeSerial()
    g = GrblMachine(port="TEST", serial_factory=lambda: ser)
    prog = ["G21", "G90"] + [f"G1 X{i}.00 Y{i}.00 F6000" for i in range(200)]
    g.run(prog)
    assert ser.written[-len(prog):] == prog
    assert ser.closed


def test_grbl_error_is_not_retried(monkeypatch):
    monkeypatch.setattr("kinletter.machine.grbl.time.sleep", lambda _: None)
    ser = FakeSerial(reply=lambda line: "error:20" if line.startswith("G99") else "ok")
    g = GrblMachine(port="TEST", serial_factory=lambda: ser)
    with pytest.raises(GrblError):
        g.run(["G21", "G99"])


def test_grbl_silence_is_machine_error(monkeypatch):
    monkeypatch.setattr("kinletter.machine.grbl.time.sleep", lambda _: None)
    ser = FakeSerial(reply=lambda line: None if line.startswith("G1") else "ok")
    g = GrblMachine(port="TEST", rx_buffer=32, serial_factory=lambda: ser)
    with pytest.raises(MachineError):
        g.run(["G21"] + ["G1 X1.00 Y1.00 F6000"] * 10)
