"""Writing Robot T-A4（GRBL 1.1h）を USB シリアルで動かす

ポニーで実機確定した通信のやり方:
  ・接続時に DTR/RTS を立てない＝GRBL をリセットしない（いまの位置を失わない）
  ・接続直後に $X でアラームロック解除、G92.1 で G92 オフセットを消す
  ・この機体にはホーミング（決まった原点へ戻る機能）が無く、電源を入れた位置も当てにならない。
    原点は「ここを原点にする」（G10 L2 P1＝G54 オフセット）で、紙の角に合わせて毎回決める。
    G92 は Y を 0 にできない不具合があるので使わない（ポニーで実機確認済み）
  ・character-counting 方式で、受信バッファ(128B)いっぱいまで先に流す（1行ずつ ok 待ちより速い）
  ・run() 1回ごとに接続し直す。CH340 の USB が切れても、次の run() で復帰できる
"""
from __future__ import annotations

import time

import re

from . import MachineError, UnsafeProgram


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
        self.last_status = ""              # いちばん最近の状態行（画面で原因を調べる用）
        self.last_offsets = ""             # いちばん最近の $# の G54・G92（同上）
        # このロボットのくせ：座標で動かすと、位置の答えより Y が一定量ずれる（実機で -39.4mm）。
        # 「左下」を押したときに測って原点（G54）側で打ち消し、位置の答えからはこの分を引く。
        self.hidden = [0.0, 0.0]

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


    # ─────────────── 手動操作（ブラウザから）───────────────
    # 位置を読む → 安全範囲を確かめる → 動かす、を1回の接続の中で行う。

    def _session(self):
        ser = self._open()
        self._unlock(ser)
        return ser

    @staticmethod
    def _status_line(ser, timeout: float = 0.5) -> str:
        """`?`（改行なしのリアルタイム要求）で状態行 <Idle|WPos:..|..> を1つ読む。"""
        ser.reset_input_buffer()
        ser.write(b"?")
        deadline = time.time() + timeout
        while time.time() < deadline:
            line = ser.readline().decode(errors="ignore").strip()
            if line.startswith("<"):
                return line
        return ""

    def _status(self, ser, wco: list[float]) -> tuple[str, float, float, float] | None:
        """(状態, 作業座標X, Y, Z)。MPos 表示なら WCO を引く（WCO は時々しか来ないので覚えておく）。"""
        line = self._status_line(ser)
        if not line:
            return None
        self.last_status = line
        body = line.strip("<>").split("|")
        mpos = wpos = None
        for f in body[1:]:
            if f.startswith("WCO:"):
                wco[:] = [float(v) for v in f[4:].split(",")[:3]]
            elif f.startswith("MPos:"):
                mpos = [float(v) for v in f[5:].split(",")]
            elif f.startswith("WPos:"):
                wpos = [float(v) for v in f[5:].split(",")]
        hx, hy = self.hidden
        if wpos:
            return body[0], wpos[0] - hx, wpos[1] - hy, (wpos[2] if len(wpos) > 2 else 0.0)
        if mpos:
            return (body[0], mpos[0] - wco[0] - hx, mpos[1] - wco[1] - hy,
                    (mpos[2] - wco[2] if len(mpos) > 2 else 0.0))
        return None

    def _wait_idle3(self, ser, wco: list[float], timeout: float = 30.0) -> tuple[float, float, float]:
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            st = self._status(ser, wco)
            if st:
                last = st
                if st[0].startswith(("Idle", "Check")):
                    return st[1], st[2], st[3]
                if st[0].startswith("Alarm"):
                    raise GrblError("GRBL がアラーム状態です。電源とUSBを確認してください")
            time.sleep(0.1)
        if last:
            return last[1], last[2], last[3]
        raise MachineError("いまの位置を読めません（GRBL が状態を返しません）")

    def _wait_idle(self, ser, wco: list[float], timeout: float = 30.0) -> tuple[float, float]:
        x, y, _ = self._wait_idle3(ser, wco, timeout)
        return x, y

    def _offsets(self, ser) -> list[float] | None:
        """`$#` で作業座標のずれ（G54 ＋ G92）を GRBL から直接もらう。読めなければ None。
        状態行の WCO は時々しか来ない（来ない機種もある）ので、こちらを先に使う。"""
        self.last_offsets = ""
        try:
            ser.reset_input_buffer()
            ser.write(b"$#\n")
            got: dict[str, list[float]] = {}
            for _ in range(20):
                line = ser.readline().decode(errors="ignore").strip()
                if line == "ok" or line.startswith("error") or (line == "" and got):
                    break
                m = re.match(r"\[(G54|G92):(-?[\d.]+),(-?[\d.]+)(?:,(-?[\d.]+))?", line)
                if m:
                    self.last_offsets = (self.last_offsets + " " + line).strip()
                    got[m.group(1)] = [float(m.group(2)), float(m.group(3)), float(m.group(4) or 0)]
            if "G54" not in got:
                return None
            g92 = got.get("G92", [0.0, 0.0, 0.0])
            return [got["G54"][i] + g92[i] for i in range(3)]
        except Exception:
            return None

    def _warm_wco(self, ser, wco: list[float]):
        """MPos 表示のときに引くずれを用意する。まず `$#`、だめなら WCO 付きの状態行を待つ（来なければ0）。"""
        off = self._offsets(ser)
        if off is not None:
            wco[:] = off
            return
        for _ in range(25):
            line = self._status_line(ser)
            if "WPos:" in line:
                return
            if "WCO:" in line:
                for f in line.strip("<>").split("|"):
                    if f.startswith("WCO:"):
                        wco[:] = [float(v) for v in f[4:].split(",")[:3]]
                return
            time.sleep(0.05)

    def _with_session(self, fn):
        ser = self._session()
        try:
            wco = [0.0, 0.0, 0.0]
            self._warm_wco(ser, wco)
            return fn(ser, wco)
        except (MachineError, GrblError, UnsafeProgram):
            raise
        except Exception as e:
            raise MachineError(str(e)) from e
        finally:
            try:
                ser.close()
            except Exception:
                pass

    def position(self) -> tuple[float, float]:
        return self._with_session(lambda ser, wco: self._wait_idle(ser, wco))

    def position3(self) -> tuple[float, float, float]:
        """X・Y・Z（ペンの高さ）。"""
        return self._with_session(lambda ser, wco: self._wait_idle3(ser, wco))

    def jog(self, dx: float, dy: float, s) -> tuple[float, float]:
        """ペンを退避高さ（いちばん上）まで上げてから相対的に動かす。行き先が安全範囲の外なら動かさない。
        （ポニーの位置合わせと同じ。書字中の上げ位置 pen_up_z だと紙をこすることがある）"""
        def go(ser, wco):
            x, y = self._wait_idle(ser, wco)
            tx, ty = x + dx, y + dy
            _check_xy(tx, ty, s)
            self._stream(ser, [f"G90 G1 Z{s.travel_z:.2f} F{s.pen_feed}", f"G4 P{s.dwell_up:.3f}",
                               f"$J=G91 G21 X{dx:.3f} Y{dy:.3f} F{s.jog_feed}"])
            return self._wait_idle(ser, wco)
        return self._with_session(go)

    PROBE = (5.0, 60.0)     # くせを測るときに一度動かす先（紙の左下から、紙の内側）

    def zero_xy(self, s=None) -> tuple[float, float]:
        """いまのペン位置を作業座標の X0 Y0 にする（ペンの高さ Z は変えない）。
        ポニーと同じく $10=1 で機械座標(MPos)を読み、G10 L2 P1 で G54 オフセットに入れる。
        s があれば、続けて座標で紙の内側へ一度動かし、着いた位置の答えとのずれ（このロボットのくせ）を測る。
        ずれていれば原点（G54）をその分ずらして打ち消し、左下へ戻る。"""
        mpat = re.compile(r"MPos:(-?[\d.]+),(-?[\d.]+)")

        def set_g54(ser, x, y):
            self._stream(ser, [f"G10 L2 P1 X{x:.3f} Y{y:.3f}", "$10=0"])
            time.sleep(0.2)

        def read(ser):
            wco = [0.0, 0.0, 0.0]
            self._warm_wco(ser, wco)
            return self._wait_idle(ser, wco)

        def go(ser, wco):
            self.hidden = [0.0, 0.0]
            self._wait_idle(ser, wco)
            self._stream(ser, ["$10=1"])
            m = None
            for _ in range(20):
                m = mpat.search(self._status_line(ser))
                if m:
                    break
                time.sleep(0.05)
            if not m:
                self._stream(ser, ["$10=0"])
                raise MachineError("機械の位置(MPos)を読めませんでした")
            mx, my = float(m.group(1)), float(m.group(2))
            set_g54(ser, mx, my)
            x, y = read(ser)
            if abs(x) > 0.5 or abs(y) > 0.5:
                raise MachineError(f"原点を合わせた後の位置が 0,0 になりません（X{x:.2f} Y{y:.2f}）")
            if s is None:
                return x, y

            # くせを測る：ペンを上げて紙の内側の点へ座標で動かし、答えとの差を見る
            px, py = self.PROBE
            _check_xy(px, py, s)
            self._stream(ser, ["G21", "G90", f"G1 Z{s.travel_z:.2f} F{s.pen_feed}", f"G4 P{s.dwell_up:.3f}",
                               f"G0 X{px:.3f} Y{py:.3f}"])
            rx, ry = read(ser)
            hx, hy = round(rx - px, 3), round(ry - py, 3)
            if abs(hx) > 0.3 or abs(hy) > 0.3:
                if abs(hx) > 80 or abs(hy) > 80:
                    raise MachineError(f"座標で動かした先が大きくずれます（X{hx:+.1f} Y{hy:+.1f}mm）。電源とUSBを確認してください")
                set_g54(ser, mx - hx, my - hy)      # 動くときに足されるずれを原点側で打ち消す
                self.hidden = [hx, hy]
            else:
                hx = hy = 0.0
            self._stream(ser, ["G90", "G0 X0.000 Y0.000"])
            x, y = read(ser)
            if abs(x) > 0.5 or abs(y) > 0.5:
                raise MachineError(f"左下へ戻れません（X{x:.2f} Y{y:.2f}、くせ X{hx:+.1f} Y{hy:+.1f}mm）")
            return x, y
        return self._with_session(go)


def _check_xy(x: float, y: float, s):
    if not (s.safe_x_min <= x <= s.safe_x_max and s.safe_y_min <= y <= s.safe_y_max):
        raise UnsafeProgram(f"行き先 X{x:.1f} Y{y:.1f} は可動域の外です。"
                            "原点がずれているかもしれません。ペン先を紙の左下に合わせて「左下」を押してください")
