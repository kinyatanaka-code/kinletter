"""ロボットPCの常駐係：キューから1通ずつ取り出して書く

  待機中 → Job を取る → 配置を計算 → 問題があれば書かずに error
                       → 書く（区切りで 一時停止/中止 を確認）→ done
  1枚書いたら「紙の交換待ち」になり、next の合図で次の1枚へ（confirm_each_sheet=true のとき）
  書字中に失敗したら、その Job を error にして worker 自体を一時停止する
  （失敗した紙の上に次の注文を重ねて書かないため。確認して resume で再開）

  画面からの手動操作（矢印で動かす・ペン上下・原点・枠の角の登録・枠なぞり）は、
  書いていないとき（待機中・一時停止中・紙の交換待ち）だけ実行する。
"""
from __future__ import annotations

import time
from typing import Callable

from pathlib import Path

from .gcode import frame_program
from .jobs import CANCEL, CANCELLED, DONE, ERROR, NEXT, PAUSE, RESTART, RESTART_EXIT_CODE, RESUME, Job, JobQueue
from .machine import Cancelled, Control, Machine, draw, run_safely
from .pipeline import layout_job
from .settings import ROOT, Settings, calibration_of, save_calibration

HEARTBEAT = 15.0     # 秒。書いている最中も、この間隔で「生きている」を伝える


class Worker:
    def __init__(self, queue: JobQueue, machine: Machine, settings: Settings,
                 log: Callable[[str], None] = print, sleep: Callable[[float], None] = time.sleep,
                 calibration_path: str | Path | None = None):
        self.q = queue
        self.calibration_path = Path(calibration_path) if calibration_path else ROOT / "calibration.json"
        self.machine = machine
        self.s = settings
        if hasattr(machine, "hidden"):           # 前回「左下」で測ったロボットのくせ
            machine.hidden = [settings.hidden_x, settings.hidden_y]
        self.log = log
        self.sleep = sleep
        self.control = Control()
        self._next = False
        self.need_paper = False      # 起動時は紙がセット済みとみなす
        self._state = ("", "")
        self._state_sent = 0.0
        self.restart_requested = False

    def set_state(self, state: str, job_id: str = ""):
        """状態を伝える。同じ状態でも HEARTBEAT 秒ごとに送り直す（画面で「オンライン」を保つ）。"""
        now = time.monotonic()
        if (state, job_id) != self._state or now - self._state_sent >= HEARTBEAT:
            self.q.set_worker_state(state, job_id)
            self._state, self._state_sent = (state, job_id), now

    # ── 合図の取り込み ──
    def poll(self):
        if self._state[0]:
            self.set_state(*self._state)          # 書字の区切りごとに生存連絡（間隔は HEARTBEAT）
        act = self.q.take_action()
        if act == PAUSE and not self.control.paused:
            self.log("合図：一時停止")
            self.control.pause()
        elif act == RESUME:
            self.log("合図：再開")
            self.control.resume()
        elif act == CANCEL:
            self.log("合図：中止（いまの1通を打ち切り）")
            self.control.cancel()
        elif act == NEXT:
            self._next = True
        elif act == RESTART:
            self.log("合図：更新・再起動（いまの1枚を書き終えてから）")
            self.restart_requested = True

    def _wait_for_paper(self, job: Job):
        self.set_state("紙の交換待ち", job.id)
        self.log("紙を交換して、原点を確認したら next を送ってください")
        self._next = False
        while not self._next:
            self.control.checkpoint(self.poll)
            if not self._next and not self.do_commands():
                self.sleep(1.0)
        self._next = False
        self.need_paper = False

    # ── 手動操作 ──
    def do_commands(self) -> bool:
        """画面からの手動操作を1つ実行する。実行したら True。"""
        take = getattr(self.q, "take_command", None)
        if not take:
            return False
        cmd = take()
        if not cmd:
            return False
        kind, args = cmd["kind"], cmd.get("args") or {}
        self.log(f"手動操作: {kind} {args or ''}")
        try:
            result = self._command(kind, args)
            ok = True
        except Exception as e:
            ok, result = False, {"message": f"{e}"}
            self.log(f"  失敗: {e}")
        try:
            result.setdefault("calibration", calibration_of(self.s))
            self.q.finish_command(cmd["id"], ok, result)
        except Exception as e:
            self.log(f"  結果を返せませんでした: {e}")
        return True

    def _save_calibration(self, **changes):
        self.s = save_calibration(self.s, self.calibration_path, **changes)
        self.publish_calibration()

    def _command(self, kind: str, args: dict) -> dict:
        m, s = self.machine, self.s
        if not hasattr(m, "position"):
            raise RuntimeError("この機械は手動操作に対応していません")

        def here(msg: str) -> dict:
            if hasattr(m, "position3"):
                x, y, z = m.position3()
                return {"message": msg, "x": round(x, 2), "y": round(y, 2), "z": round(z, 2),
                        "raw": (getattr(m, "last_status", "") + " " + getattr(m, "last_offsets", "")).strip()}
            x, y = m.position()
            return {"message": msg, "x": round(x, 2), "y": round(y, 2)}

        if kind == "position":
            return here("いまの位置です")
        if kind == "jog":
            dx = max(-100.0, min(100.0, float(args.get("dx", 0))))
            dy = max(-100.0, min(100.0, float(args.get("dy", 0))))
            x, y = m.jog(dx, dy, s)
            return {"message": "動かしました", "x": round(x, 2), "y": round(y, 2)}
        if kind == "pen":
            # 「上げる」は退避高さ（いちばん上）まで。書字中の上げ位置 pen_up_z は紙から数mmしか離れない
            to = args.get("to", "up")
            z = {"down": s.pen_down_z, "up": s.travel_z, "lift": s.travel_z, "hover": s.pen_up_z}[to]
            run_safely(m, ["G90", f"G1 Z{z:.2f} F{s.pen_feed}", f"G4 P{s.dwell_down:.3f}"], s, log=self.log)
            return here({"down": "ペンを下げました（動かすと自動で上がります）", "up": "ペンを上げました",
                         "lift": "ペンを上げました", "hover": "ペンを紙の少し上にしました"}[to])
        if kind == "set_origin":
            # いまのペン位置＝便箋の書ける枠の左下。ここを原点(0,0)にし、枠の左下も (0,0) にする（幅・高さはそのまま）
            m.zero_xy(s)
            hx, hy = getattr(m, "hidden", (0.0, 0.0))
            self._save_calibration(frame_x0=0.0, frame_y0=0.0, hidden_x=hx, hidden_y=hy)
            extra = (f"。ロボットのくせ（座標で動かすと X{hx:+.1f} Y{hy:+.1f}mm ずれる）を測って打ち消しました"
                     if hx or hy else "")
            return here("ここを左下（0, 0）にしました" + extra)
        if kind == "set_top_right":
            x, y = m.position()
            w, h = round(x - s.frame_x0, 2), round(y - s.frame_y0, 2)
            if w < 50 or h < 50:
                raise RuntimeError(f"枠が小さすぎます（幅{w}mm・高さ{h}mm）。先に紙の左下で「左下」を押し、"
                                   "そのあと右上の角へ動かしてください")
            self._save_calibration(frame_w=w, frame_h=h)
            return {"message": f"枠を登録しました（幅{w}mm・高さ{h}mm）", "x": round(x, 2), "y": round(y, 2)}
        if kind == "goto":
            target = args.get("to", "bottom_left")
            if target == "xy":                      # 画面で打ち込んだ座標へ
                try:
                    tx, ty = float(args["x"]), float(args["y"])
                except (KeyError, TypeError, ValueError):
                    raise RuntimeError("X と Y を数字で入れてください")
                if not (s.safe_x_min <= tx <= s.safe_x_max and s.safe_y_min <= ty <= s.safe_y_max):
                    raise RuntimeError(f"X{tx:g} Y{ty:g} は動ける範囲の外です"
                                       f"（X は {s.safe_x_min:g}〜{s.safe_x_max:g}、Y は {s.safe_y_min:g}〜{s.safe_y_max:g}）")
            else:
                tx, ty = {"bottom_left": (s.frame_x0, s.frame_y0), "top_right": (s.frame_right, s.frame_top),
                          "park": (s.park_x, s.park_y)}[target]
            run_safely(m, ["G21", "G90", f"G1 Z{s.travel_z:.2f} F{s.pen_feed}", f"G4 P{s.dwell_up:.3f}",
                           f"G0 X{tx:.2f} Y{ty:.2f}"], s, log=self.log)
            msg = {"bottom_left": "枠の左下へ動かしました", "top_right": "枠の右上へ動かしました",
                   "park": "書き終わりの位置へ戻しました", "xy": f"X{tx:g} Y{ty:g} へ動かしました"}[target]
            # 行き先に着いたか確かめる。ずれて止まったら（このロボットは Y が約39mm 手前で止まることがある）、
            # 矢印と同じ相対移動で残りを動かす。相対移動は座標のずれの影響を受けない。
            if hasattr(m, "jog"):
                x, y = m.position()
                if abs(x - tx) > 0.3 or abs(y - ty) > 0.3:
                    self.log(f"  行き先 X{tx:.2f} Y{ty:.2f} に対して X{x:.2f} Y{y:.2f} で止まった。差を相対移動で足す")
                    m.jog(round(tx - x, 3), round(ty - y, 3), s)
                    msg += f"（いったん X{x:.1f} Y{y:.1f} で止まったので、残り X{tx - x:+.1f} Y{ty - y:+.1f}mm を足しました）"
            return here(msg)
        if kind == "frame":
            run_safely(m, frame_program(s), s, log=self.log)
            return here("枠をなぞりました")
        if kind == "set_frame":
            return self._set_frame(args)
        if kind == "pen_jog":
            # ペンを少しずつ上下させる（ポニーの「ペン接地」）。Z が大きいほど紙に着く
            dz = max(-5.0, min(5.0, float(args.get("dz", 0))))
            _, _, z = m.position3()
            run_safely(m, ["G90", f"G1 Z{z + dz:.2f} F{s.pen_feed}", f"G4 P{s.dwell_down:.3f}"], s, log=self.log)
            return here("ペンを下げました" if dz > 0 else "ペンを上げました")
        if kind == "set_pen_down":
            # いまの高さ＝ペン先がちょうど紙に着く高さ。書字中の上げ位置は、いままでと同じだけ上にする
            _, _, z = m.position3()
            gap = round(s.pen_down_z - s.pen_up_z, 2) or 3.2
            self._save_calibration(pen_down_z=round(z, 2), pen_up_z=round(z - gap, 2))
            run_safely(m, ["G90", f"G1 Z{self.s.travel_z:.2f} F{s.pen_feed}", f"G4 P{s.dwell_up:.3f}"], s, log=self.log)
            return here(f"紙に着く高さを Z{z:.2f} にしました（上げるときは Z{self.s.travel_z:.2f}）。ペンを上げました")
        raise RuntimeError(f"知らない操作: {kind}")

    FRAME_KEYS = {"frame_x0": "枠の左下X", "frame_y0": "枠の左下Y", "frame_w": "幅", "frame_h": "高さ",
                  "text_dx": "文字のずれ（左右）", "text_dy": "文字のずれ（上下）",
                  "travel_feed": "移動の速さ", "skew_comp": "傾きの直し"}

    def _set_frame(self, args: dict) -> dict:
        """画面で打ち込んだ枠の数字を保存する（ロボットは動かさない）。おかしな値は保存しない。"""
        from dataclasses import replace as _replace
        changes = {}
        for k, label in self.FRAME_KEYS.items():
            if k in args and str(args[k]).strip() != "":
                try:
                    v = float(args[k])
                    changes[k] = int(round(v)) if k == "travel_feed" else round(v, 3 if k == "skew_comp" else 2)
                except (TypeError, ValueError):
                    raise RuntimeError(f"{label} は数字で入れてください")
        if not changes:
            raise RuntimeError("変える数字がありません")
        new = _replace(self.s, **changes)
        if not (30 <= new.frame_w <= 220 and 30 <= new.frame_h <= 300):
            raise RuntimeError(f"右上の X は30〜220mm、Y は30〜300mmで入れてください（いま X{new.frame_w:g}・Y{new.frame_h:g}）")
        if abs(new.text_dx) > 20 or abs(new.text_dy) > 20:
            raise RuntimeError("文字のずれは ±20mm までにしてください")
        if new.travel_feed and not (300 <= new.travel_feed <= 20000):
            raise RuntimeError("移動の速さは 300〜20000（0＝いちばん速い）で入れてください")
        if not (-0.5 <= new.skew_comp <= 0.6):
            raise RuntimeError("傾きの直しは -0.5〜0.6 で入れてください")
        lifted = new.frame_top + new.skew_comp * new.frame_w     # 傾き補正でいちばん持ち上がる左上
        if not (new.safe_x_min <= new.frame_x0 and new.frame_right <= new.safe_x_max
                and new.safe_y_min <= new.frame_y0 and lifted <= new.safe_y_max):
            raise RuntimeError(f"この枠だとロボットの動ける範囲を出ます（X {new.safe_x_min:g}〜{new.safe_x_max:g}、"
                               f"Y {new.safe_y_min:g}〜{new.safe_y_max:g}）。数字を見直してください")
        self._save_calibration(**changes)
        return {"message": "保存しました（" + "、".join(f"{self.FRAME_KEYS[k]} {v:g}" for k, v in changes.items()) + "）"}

    # ── 1周 ──
    def step(self) -> bool:
        """1周ぶん動く。Job か手動操作を処理したら True。"""
        self.poll()
        if self.restart_requested:
            return False
        if self.do_commands():
            return True
        if self.control.paused:
            self.set_state("一時停止中")
            return False
        job = self.q.claim_next()
        if not job:
            self.set_state("待機中")
            return False
        self.process(job)
        return True

    def process(self, job: Job):
        self.control.reset()
        self.log(f"Job {job.id}: {job.company} / {job.recipient or '（宛名なし）'} を処理します")
        try:
            res = layout_job(job, self.s)
            problems = list(res.problems)
            if res.missing:
                problems.append("フォントに無い字があります: " + " ".join(res.missing))
            if problems:
                job.status, job.note = ERROR, " / ".join(problems)[:300]
                self.q.update(job)
                self.log(f"Job {job.id}: 書きません（{job.note}）")
                return

            for _ in range(job.done_copies, job.copies):
                if self.need_paper and self.s.confirm_each_sheet:
                    self._wait_for_paper(job)
                self.set_state("書き込み中", job.id)
                self.log(f"  {job.done_copies + 1}/{job.copies} 枚目  文字{res.h}mm・{len(res.columns)}列・線{len(res.machine)}本")
                draw(self.machine, res.machine, self.s, self.control, poll=self.poll, log=self.log,
                     on_progress=lambda d, n: self.log(f"    {d}/{n} 本"))
                self.need_paper = True
                job.done_copies += 1
                self.q.update(job)

            job.status, job.note = DONE, ""
            self.q.update(job)
            self.log(f"Job {job.id}: 完了")
        except Cancelled:
            job.status, job.note = CANCELLED, "中止の合図で打ち切り"
            self.q.update(job)
            self.need_paper = True
            self.log(f"Job {job.id}: 中止しました")
        except Exception as e:      # 通信・GRBL・安全網など。止めて人に見てもらう
            job.status, job.note = ERROR, f"{type(e).__name__}: {e}"[:300]
            self.q.update(job)
            self.need_paper = True
            self.control.pause()
            self.set_state("エラーで停止中", job.id)
            self.log(f"Job {job.id}: エラーで止めました（{e}）。確認して resume で再開してください")
        finally:
            self.control.reset()

    def publish_calibration(self):
        """このPCの校正値をキューへ（クラウドの画面のプレビューを実機と同じ配置にする）。"""
        pub = getattr(self.q, "publish_calibration", None)
        if pub:
            from .settings import calibration_of
            try:
                pub(calibration_of(self.s))
            except Exception as e:
                self.log(f"校正値を送れませんでした（続行）: {e}")

    def run_forever(self, poll_seconds: float = 1.0, start_paused: bool = False) -> int:
        """終わるまで回す。返り値は終了コード（0=普通に終了、RESTART_EXIT_CODE=更新・再起動の合図）。"""
        if start_paused:
            self.control.pause()
            self.log("worker を一時停止の状態で開始しました。画面の「再開」で書き始めます（Ctrl+C で停止）")
        else:
            self.log("worker を開始しました（Ctrl+C で停止）")
        self.publish_calibration()
        try:
            while not self.restart_requested:
                try:
                    if not self.step():
                        self.sleep(poll_seconds)
                except KeyboardInterrupt:
                    raise
                except Exception as e:          # キューにつながらない等。少し待って続ける
                    self.log(f"一時エラー（続けます）: {e}")
                    self.sleep(poll_seconds * 3)
        except KeyboardInterrupt:
            self.log("停止しました")
        finally:
            try:
                self.q.set_worker_state("再起動中" if self.restart_requested else "停止中")
            except Exception:
                pass
        if self.restart_requested:
            self.log("更新・再起動します")
            return RESTART_EXIT_CODE
        return 0
