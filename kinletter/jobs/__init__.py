"""書き出し待ちキュー（jobs）

1通の手紙 = 1つの Job。受付側（CLI・Web画面・将来の kinbot 連携）が Job を積み、
ロボットPCの worker が順番に取り出して書く。キューの置き場所は差し替えられる:

  SQLiteQueue … ロボットPCの中のファイル1つ（最初はこれ。導入ゼロ）
  SheetsQueue … Google スプレッドシート（ポニーの Orders/Control シートと同じ形。5人で共有）

worker は JobQueue の形だけを見るので、置き場所を変えても worker 側は直さなくてよい。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

# 状態の流れ: draft →(承認)→ queued →(worker が取る)→ printing → done / error / cancelled
DRAFT, QUEUED, PRINTING, DONE, ERROR, CANCELLED = "draft", "queued", "printing", "done", "error", "cancelled"
STATUSES = (DRAFT, QUEUED, PRINTING, DONE, ERROR, CANCELLED)

# 画面からの合図
PAUSE, RESUME, CANCEL, NEXT, RESTART = "pause", "resume", "cancel", "next", "restart"
ACTIONS = (PAUSE, RESUME, CANCEL, NEXT, RESTART)
RESTART_EXIT_CODE = 10      # worker がこの番号で終わったら、START.bat が git pull して起動し直す

# 画面からの手動操作（ロボットが書いていないときだけ実行。古い指示は捨てる）
COMMANDS = ("position", "jog", "pen", "set_origin", "set_top_right", "goto", "frame", "set_frame",
            "pen_jog", "set_pen_down")
COMMAND_MAX_AGE = 20.0     # 秒。これより前に押されたボタンは実行しない（つながった瞬間に急に動かないように）


@dataclass
class Job:
    id: str = ""
    staff: str = ""            # 依頼した人
    company: str = ""
    recipient: str = ""        # 宛名の氏名（空なら「御中」）
    body: str = ""             # 主文（「さて、」以降）
    layout: str = ""           # 改行を人が決めたレイアウト（空なら自動）
    h: float = 0.0             # 手動レイアウトの文字高さ(mm)。0=自動
    copies: int = 1
    done_copies: int = 0
    status: str = QUEUED
    note: str = ""
    created_at: str = ""
    updated_at: str = ""
    extra: dict = field(default_factory=dict)   # 置き場所ごとの付帯情報（シートの行番号など）

    @property
    def seed(self) -> int:
        """プレビューと実際の書字でゆらぎを一致させる乱数の種。"""
        return sum(ord(c) * (i + 1) for i, c in enumerate(f"{self.id}|{self.body}")) % (2 ** 31)


class JobQueue(Protocol):
    def add(self, job: Job) -> Job: ...
    def get(self, job_id: str) -> Job | None: ...
    def list(self, statuses: tuple[str, ...] | None = None, limit: int = 100) -> list[Job]: ...
    def claim_next(self) -> Job | None: ...
    def update(self, job: Job) -> None: ...

    # 画面との合図
    def send_action(self, action: str) -> None: ...
    def take_action(self) -> str: ...
    def set_worker_state(self, state: str, job_id: str = "") -> None: ...
    def worker_state(self) -> dict: ...
