"""Writing Robot T-A4（GRBL 1.1h）を USB シリアルで動かす

ポニーで実機確定した通信のやり方:
  ・接続時に DTR/RTS を立てない＝GRBL をリセットしない（原点＝電源ON位置を失わない）
  ・接続直後に $X でアラームロック解除、G92.1 で作業座標オフセットを消す
  ・character-counting 方式で、受信バッファ(128B)いっぱいまで先に流す（1行ずつ ok 待ちより速い）
  ・run() 1回ごとに接続し直す。CH340 の USB が切れても、次の run() で復帰できる
"""
from __future__ import annotations

import time

from . import MachineError


class GrblError(RuntimeError):
    """GRBL が命令を拒否した／アラーム。再送しても直らないので、やり直さずに止める。"""

MAX_NO_PROGRESS = 100   # ok が来ないまま情報行が続いたら異常とみなす上限


def detect_port(default: str = "COM3") -> str:
    """CH340 / USB-SERIAL を探す。見つからなければ候補1つならそれ、無ければ default。"""
    try:
        from serial.tools import list_ports
        ports = list(list_ports.comports())
    except Exception:
        return default
    for p in ports:
        sig = " ".join(str(x) for x in (p.description, getattr(p, "manufacturer", ""), p.hwid) if x).upper()
        if any(k in sig for k in ("CH340", "USB-SERIAL", "USB SERIAL", "1A86")):
            return p.device
    if len(ports) == 1:
        return ports[0].device
    return default


class GrblMachine:
    def __init__(self, port: str = "auto", baud: int = 115200, rx_buffer: int = 128,
                 timeout: float = 5.0, serial_factory=None):
        self.port = detect_port() if port in ("", "auto") else port
        self.baud = baud
        self.rx_buffer = rx_buffer
        self.timeout = timeout
        self._factory = serial_factory     # テストで偽のシリアルを差し込む用

    # ── 接続 ──
    def _open(self):
        if self._factory:
            return self._factory()
        import serial
        s = serial.Serial()
        s.port, s.baudrate, s.timeout = self.port, self.baud, self.timeout
        s.dtr = False
        s.rts = False
        try:
            s.open()
        except serial.SerialException as e:
            raise MachineError(f"{self.port} に接続できません: {e}") from e
        return s

    @staticmethod
    def _unlock(ser):
        """アラームロックを解除（位置は保持）し、作業座標オフセットを消す。失敗しても続行。"""
        try:
            ser.reset_input_buffer()
            ser.write(b"\r\n")
            time.sleep(0.2)
            ser.reset_input_buffer()
            ser.write(b"$X\n")
            for _ in range(5):
                line = ser.readline().decode(errors="ignore").strip()
                if line in ("", "ok") or line.startswith("error"):
                    break
            ser.reset_input_buffer()
            ser.write(b"G92.1\n")
            time.sleep(0.1)
            ser.reset_input_buffer()
        except Exception:
            pass

    # ── 実行 ──
    def run(self, program: list[str]) -> None:
        ser = self._open()
        try:
            self._unlock(ser)
            self._stream(ser, program)
        except (MachineError, GrblError):
            raise
        except Exception as e:                    # serial.SerialException など
            raise MachineError(str(e)) from e
        finally:
            try:
                ser.close()
            except Exception:
                pass

    def _read_reply(self, ser, pending: list[int], state: dict, where: str):
        resp = ser.readline().decode(errors="ignore").strip()
        if resp == "":
            state["empty"] += 1
            if state["empty"] > 3:
                raise MachineError(f"GRBL の応答が途絶えました（{where}）")
            return
        state["empty"] = 0
        if resp == "ok":
            pending.pop(0)
            state["noise"] = 0
        elif resp.startswith("error"):
            pending.pop(0)
            raise GrblError(f"GRBL {resp}（{where}）")
        elif resp.startswith("ALARM"):
            raise GrblError(f"GRBL {resp}（{where}）。機械を確認してください")
        else:                                            # [..] <..> などの情報行
            state["noise"] += 1
            if state["noise"] > MAX_NO_PROGRESS:
                raise MachineError(f"GRBL から ok が返りません（{where}）。ボーレート・配線・電源を確認")

    def _stream(self, ser, program: list[str]):
        pending: list[int] = []
        state = {"empty": 0, "noise": 0}
        ser.reset_input_buffer()
        for i, line in enumerate(program):
            pending.append(len(line) + 1)
            while sum(pending) >= self.rx_buffer - 1 or ser.in_waiting:
                self._read_reply(ser, pending, state, f"行{i}")
            ser.write((line + "\n").encode())
        while pending:                                   # 最後の ok まで待つ
            self._read_reply(ser, pending, state, "終端")
