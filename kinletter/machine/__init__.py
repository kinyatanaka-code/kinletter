"""ロボットを動かす層

  Machine     … 命令列を実行するもの（本物の GrblMachine か、記録するだけの FakeMachine）
  Control     … 一時停止・中止を伝える旗（Web画面・キュー・Ctrl+C から立てる）
  draw()      … 線を小分けにして Machine に送る。区切りごとに一時停止・中止を見る

安全網は Machine に命令を渡す直前（check_program）で必ず掛ける。
呼び出し側が範囲チェックを忘れても、可動域の外へは1命令も出ない。
"""
from __future__ import annotations

import re
import threading
import time
from typing import Callable, Protocol

from ..geometry import Strokes
from ..gcode import chunks, park_program, strokes_program
from ..settings import Settings


class MachineError(RuntimeError):
    """機械との通信で起きた失敗（再接続で直る可能性があるもの）。"""


class UnsafeProgram(RuntimeError):
    """可動域の外へ動かそうとした。送らずに止める。"""


class Cancelled(Exception):
    """中止の合図で書くのを打ち切った。"""


class Machine(Protocol):
    def run(self, program: list[str]) -> None: ...


class Control:
    """一時停止・中止の旗。スレッドから安全に立てられる。"""

    def __init__(self):
        self._resume = threading.Event()
        self._resume.set()
        self._cancel = threading.Event()

    @property
    def paused(self) -> bool:
        return not self._resume.is_set()

    def pause(self):
        self._resume.clear()

    def resume(self):
        self._resume.set()

    def cancel(self):
        self._cancel.set()
        self._resume.set()

    def reset(self):
        self._cancel.clear()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def checkpoint(self, poll: Callable[[], None] | None = None):
        """区切りで呼ぶ。一時停止中は待ち、中止なら Cancelled。poll は外部の合図を取り込む関数。"""
        while True:
            if poll:
                poll()
            if self.cancelled:
                raise Cancelled()
            if not self.paused:
                return
            time.sleep(0.3)


_XYZ = re.compile(r"([XYZ])(-?\d+(?:\.\d+)?)")


def check_program(program: list[str], s: Settings):
    for line in program:
        if line.startswith("G10"):                 # 原点の設定（機械座標を入れるので範囲外でもよい）
            continue
        for axis, v in _XYZ.findall(line):
            v = float(v)
            lo, hi = {"X": (s.safe_x_min, s.safe_x_max), "Y": (s.safe_y_min, s.safe_y_max),
                      "Z": (s.safe_z_min, s.safe_z_max)}[axis]
            if not lo <= v <= hi:
                raise UnsafeProgram(f"可動域の外です: {line}（{axis} は {lo}〜{hi}）")


def run_safely(machine: Machine, program: list[str], s: Settings, retries: int | None = None,
               log: Callable[[str], None] = print):
    """安全確認してから実行。通信が切れたら少し待って同じ命令列をやり直す。"""
    check_program(program, s)
    retries = s.retries if retries is None else retries
    for attempt in range(retries):
        try:
            machine.run(program)
            return
        except MachineError as e:
            if attempt == retries - 1:
                raise
            log(f"  通信エラー（{e}）。2秒待って再接続します（{attempt + 1}/{retries - 1}）")
            time.sleep(2)


def draw(machine: Machine, strokes: Strokes, s: Settings, control: Control | None = None,
         on_progress: Callable[[int, int], None] | None = None,
         poll: Callable[[], None] | None = None, log: Callable[[str], None] = print):
    """線を書く。chunk 本ごとに区切り、区切りで一時停止・中止を確認する。
    中止されたらペンを上げて書き終わり位置へ戻し、Cancelled を投げる。"""
    control = control or Control()
    parts = chunks(strokes, s.chunk)
    done = 0
    try:
        for part in parts:
            control.checkpoint(poll)
            run_safely(machine, strokes_program(part, s), s, log=log)
            done += len(part)
            if on_progress:
                on_progress(done, len(strokes))
    except Cancelled:
        run_safely(machine, park_program(s), s, log=log)
        raise
    run_safely(machine, park_program(s), s, log=log)
