"""ロボットなしで流れを確かめるための偽物"""
from __future__ import annotations


class FakeMachine:
    """命令を記録するだけ。fail_times 回だけ通信エラーを起こせる（再接続のテスト用）。"""

    def __init__(self, fail_times: int = 0):
        self.programs: list[list[str]] = []
        self.fail_times = fail_times

    def run(self, program: list[str]) -> None:
        from . import MachineError
        if self.fail_times > 0:
            self.fail_times -= 1
            raise MachineError("偽の切断")
        self.programs.append(list(program))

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
