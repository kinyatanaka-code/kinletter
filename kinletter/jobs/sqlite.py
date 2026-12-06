"""ロボットPCの中に置くキュー（SQLite ファイル1つ）"""
from __future__ import annotations

import datetime as _dt
import json
import sqlite3
from pathlib import Path

import time

from . import ACTIONS, COMMAND_MAX_AGE, COMMANDS, DRAFT, PRINTING, QUEUED, Job

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  staff TEXT NOT NULL DEFAULT '',
  company TEXT NOT NULL DEFAULT '',
  recipient TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL DEFAULT '',
  layout TEXT NOT NULL DEFAULT '',
  h REAL NOT NULL DEFAULT 0,
  copies INTEGER NOT NULL DEFAULT 1,
  done_copies INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'queued',
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  extra TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS commands (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  args TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'pending',
  result TEXT NOT NULL DEFAULT '{}',
  created REAL NOT NULL,
  updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS control (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL DEFAULT ''
);
"""

_COLS = ("staff", "company", "recipient", "body", "layout", "h", "copies", "done_copies",
         "status", "note")


def _now() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class SQLiteQueue:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(_SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path, timeout=10, isolation_level=None)   # 自動コミット。必要時だけ BEGIN
        c.row_factory = sqlite3.Row
        return c

    @staticmethod
    def _job(row: sqlite3.Row) -> Job:
        d = dict(row)
        d["id"] = str(d["id"])
        d["extra"] = json.loads(d.get("extra") or "{}")
        return Job(**d)

    # ── Job ──
    def add(self, job: Job) -> Job:
        if job.status not in (DRAFT, QUEUED):
            raise ValueError("追加できるのは draft か queued だけです")
        now = _now()
        with self._conn() as c:
            cur = c.execute(
                f"INSERT INTO jobs ({','.join(_COLS)}, created_at, updated_at, extra) "
                f"VALUES ({','.join('?' * len(_COLS))}, ?, ?, ?)",
                [getattr(job, k) for k in _COLS] + [now, now, json.dumps(job.extra, ensure_ascii=False)])
            return self.get(str(cur.lastrowid))

    def get(self, job_id: str) -> Job | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM jobs WHERE id=?", (int(job_id),)).fetchone()
        return self._job(row) if row else None

    def list(self, statuses=None, limit: int = 100) -> list[Job]:
        q, args = "SELECT * FROM jobs", []
        if statuses:
            q += f" WHERE status IN ({','.join('?' * len(statuses))})"
            args += list(statuses)
        q += " ORDER BY id DESC LIMIT ?"
        with self._conn() as c:
            return [self._job(r) for r in c.execute(q, args + [limit])]

    def claim_next(self) -> Job | None:
        """いちばん古い queued を printing にして返す（2つの worker が同じ Job を取らない）。"""
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT id FROM jobs WHERE status=? ORDER BY id LIMIT 1", (QUEUED,)).fetchone()
            if not row:
                c.execute("COMMIT")
                return None
            c.execute("UPDATE jobs SET status=?, updated_at=? WHERE id=?", (PRINTING, _now(), row["id"]))
            c.execute("COMMIT")
        return self.get(str(row["id"]))

    def update(self, job: Job) -> None:
        job.updated_at = _now()
        with self._conn() as c:
            c.execute(f"UPDATE jobs SET {','.join(k + '=?' for k in _COLS)}, updated_at=?, extra=? WHERE id=?",
                      [getattr(job, k) for k in _COLS] +
                      [job.updated_at, json.dumps(job.extra, ensure_ascii=False), int(job.id)])

    # ── 合図 ──
    def _set(self, key: str, value: str):
        with self._conn() as c:
            c.execute("INSERT INTO control(key, value) VALUES(?, ?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def _get(self, key: str) -> str:
        with self._conn() as c:
            row = c.execute("SELECT value FROM control WHERE key=?", (key,)).fetchone()
        return row["value"] if row else ""

    def send_action(self, action: str) -> None:
        if action not in ACTIONS:
            raise ValueError(f"知らない合図: {action}")
        self._set("action", action)

    def take_action(self) -> str:
        """届いている合図を1つ受け取って消す。"""
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT value FROM control WHERE key='action'").fetchone()
            c.execute("UPDATE control SET value='' WHERE key='action'")
            c.execute("COMMIT")
        return row["value"] if row else ""

    def set_worker_state(self, state: str, job_id: str = "", version: str = "") -> None:
        self._set("worker", json.dumps({"state": state, "job": job_id, "at": _now(), "version": version},
                                       ensure_ascii=False))

    def worker_state(self) -> dict:
        v = self._get("worker")
        return json.loads(v) if v else {"state": "停止中", "job": "", "at": ""}

    def publish_calibration(self, calib: dict) -> None:
        self._set("calibration", json.dumps({"values": calib, "at": _now()}, ensure_ascii=False))

    def calibration(self) -> dict:
        v = self._get("calibration")
        return json.loads(v) if v else {}

    # ── 手動操作 ──
    def add_command(self, kind: str, args: dict | None = None) -> int:
        if kind not in COMMANDS:
            raise ValueError(f"知らない操作: {kind}")
        now = time.time()
        with self._conn() as c:
            cur = c.execute("INSERT INTO commands(kind, args, created, updated) VALUES(?, ?, ?, ?)",
                            (kind, json.dumps(args or {}, ensure_ascii=False), now, now))
            return int(cur.lastrowid)

    def get_command(self, cid: int) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM commands WHERE id=?", (int(cid),)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["args"], d["result"] = json.loads(d["args"]), json.loads(d["result"])
        return d

    def take_command(self, max_age: float = COMMAND_MAX_AGE) -> dict | None:
        """いちばん古い未実行の操作を「実行中」にして返す。古すぎるものは expired にして捨てる。"""
        now = time.time()
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("UPDATE commands SET status='expired', updated=? WHERE status='pending' AND created < ?",
                      (now, now - max_age))
            r = c.execute("SELECT id FROM commands WHERE status='pending' ORDER BY id LIMIT 1").fetchone()
            if r:
                c.execute("UPDATE commands SET status='running', updated=? WHERE id=?", (now, r["id"]))
            c.execute("COMMIT")
        return self.get_command(r["id"]) if r else None

    def finish_command(self, cid: int, ok: bool, result: dict) -> None:
        with self._conn() as c:
            c.execute("UPDATE commands SET status=?, result=?, updated=? WHERE id=?",
                      ("done" if ok else "error", json.dumps(result, ensure_ascii=False), time.time(), int(cid)))
