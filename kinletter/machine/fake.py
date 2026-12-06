"""ロボットなしで流れを確かめるための偽物"""
from __future__ import annotations


import re

_XY = re.compile(r"\b([XY])(-?\d+(?:\.\d+)?)")


class FakeMachine:
    """命令を記録するだけ。fail_times 回だけ通信エラーを起こせる（再接続のテスト用）。
    手動操作（位置・ジョグ・原点）も、機械座標と G54 オフセットをまねて動く。"""

    def __init__(self, fail_times: int = 0, mpos: tuple[float, float] = (0.0, 0.0)):
        self.programs: list[list[str]] = []
        self.fail_times = fail_times
        self.mpos = list(mpos)          # 機械座標
        self.offset = [0.0, 0.0]        # G54 オフセット
        self.z = 0.0                    # ペンの高さ（作業座標）

    def _fail(self):
        from . import MachineError
        if self.fail_times > 0:
            self.fail_times -= 1
            raise MachineError("偽の切断")

    def run(self, program: list[str]) -> None:
        self._fail()
        self.programs.append(list(program))
        for line in program:                       # 絶対座標の移動で位置を追う
            if line.startswith(("G0", "G1", "G90 G1")):
                for axis, v in _XY.findall(line):
                    i = 0 if axis == "X" else 1
                    self.mpos[i] = float(v) + self.offset[i]
                mz = re.search(r"\bZ(-?\d+(?:\.\d+)?)", line)
                if mz:
                    self.z = float(mz.group(1))

    def position(self) -> tuple[float, float]:
        self._fail()
        return self.mpos[0] - self.offset[0], self.mpos[1] - self.offset[1]

    def position3(self) -> tuple[float, float, float]:
        x, y = self.position()
        return x, y, self.z

    def jog(self, dx: float, dy: float, s) -> tuple[float, float]:
        from .grbl import _check_xy
        x, y = self.position()
        _check_xy(x + dx, y + dy, s)
        self.mpos[0] += dx
        self.mpos[1] += dy
        self.programs.append([f"$J=G91 G21 X{dx:.3f} Y{dy:.3f}"])
        return self.position()

    def zero_xy(self, s=None) -> tuple[float, float]:
        self._fail()
        self.offset = list(self.mpos)
        self.programs.append(["G10 L2 P1"])
        return self.position()

    @property
    def lines(self) -> list[str]:
        return [ln for p in self.programs for ln in p]


class FakeSerial:
    """GRBL のふりをするシリアル。受け取った1行ごとに ok を返す。"""

    def __init__(self, reply=lambda line: "ok"):
        self.written: list[str] = []
        self._out: list[bytes] = []
        self._reply = reply
        self.closed = False

    def write(self, data: bytes):
        for line in data.decode().splitlines():
            line = line.strip()
            if not line:
                continue
            self.written.append(line)
            r = self._reply(line)
            if r is not None:
                self._out.append((r + "\r\n").encode())

    def readline(self) -> bytes:
        return self._out.pop(0) if self._out else b""

    @property
    def in_waiting(self) -> int:
        return len(self._out)

    def reset_input_buffer(self):
        self._out.clear()

    def close(self):
        self.closed = True
