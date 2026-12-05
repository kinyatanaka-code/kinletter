"""ロボットPCの常駐係：キューから1通ずつ取り出して書く

  待機中 → Job を取る → 配置を計算 → 問題があれば書かずに error
                       → 書く（区切りで 一時停止/中止 を確認）→ done
  1枚書いたら「紙の交換待ち」になり、next の合図で次の1枚へ（confirm_each_sheet=true のとき）
  書字中に失敗したら、その Job を error にして worker 自体を一時停止する
  （失敗した紙の上に次の注文を重ねて書かないため。確認して resume で再開）
"""
from __future__ import annotations

import time
from typing import Callable

from .jobs import CANCEL, CANCELLED, DONE, ERROR, NEXT, PAUSE, RESUME, Job, JobQueue
from .machine import Cancelled, Control, Machine, draw
from .pipeline import layout_job
from .settings import Settings

HEARTBEAT = 15.0     # 秒。書いている最中も、この間隔で「生きている」を伝える


class Worker:
    def __init__(self, queue: JobQueue, machine: Machine, settings: Settings,
                 log: Callable[[str], None] = print, sleep: Callable[[float], None] = time.sleep):
        self.q = queue
        self.machine = machine
        self.s = settings
        self.log = log
        self.sleep = sleep
        self.control = Control()
        self._next = False
        self.need_paper = False      # 起動時は紙がセット済みとみなす
        self._state = ("", "")
        self._state_sent = 0.0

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

    def _wait_for_paper(self, job: Job):
        self.set_state("紙の交換待ち", job.id)
        self.log("紙を交換して、原点を確認したら next を送ってください")
        self._next = False
        while not self._next:
            self.control.checkpoint(self.poll)
            if not self._next:
                self.sleep(1.5)
        self._next = False
        self.need_paper = False

    # ── 1周 ──
    def step(self) -> bool:
        """1周ぶん動く。Job を処理したら True。"""
        self.poll()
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

    def run_forever(self, poll_seconds: float = 3.0):
        self.log("worker を開始しました（Ctrl+C で停止）")
        self.publish_calibration()
        try:
            while True:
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
                self.q.set_worker_state("停止中")
            except Exception:
                pass
