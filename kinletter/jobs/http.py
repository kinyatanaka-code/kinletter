"""クラウドの操作画面（kinletter.web）をキューにする — ロボットPC側

ロボットPCはクラウドへ「仕事ある？」と取りに行くだけ（外向きの HTTPS のみ）。
ロボットPCにポートを開けたり、公開URLを作ったりする必要はない。

接続先は settings.local.toml の server_url、合言葉（トークン）は secrets/robot_token.txt
（または環境変数 KINLETTER_ROBOT_TOKEN）。標準ライブラリだけで動く。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import asdict, fields

from . import Job

_JOB_FIELDS = {f.name for f in fields(Job)}


class ServerError(RuntimeError):
    pass


def job_from_dict(d: dict) -> Job:
    return Job(**{k: v for k, v in d.items() if k in _JOB_FIELDS})


def robot_token(root) -> str:
    tok = os.environ.get("KINLETTER_ROBOT_TOKEN", "").strip()
    f = root / "secrets" / "robot_token.txt"
    if not tok and f.exists():
        tok = f.read_text(encoding="utf-8").strip()
    if not tok:
        raise ServerError("ロボット用の合言葉がありません（secrets/robot_token.txt）")
    return tok


class HttpQueue:
    def __init__(self, server_url: str, token: str, timeout: float = 15.0):
        if not server_url:
            raise ServerError("settings.local.toml の server_url が空です")
        self.base = server_url.rstrip("/") + "/api/robot"
        self.token = token
        self.timeout = timeout

    def _call(self, method: str, path: str, body: dict | None = None):
        data = json.dumps(body or {}, ensure_ascii=False).encode() if method != "GET" else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise ServerError("合言葉が違います（secrets/robot_token.txt と Railway の KINLETTER_ROBOT_TOKEN）") from e
            raise ServerError(f"操作画面がエラーを返しました（{e.code}）: {e.read()[:200]!r}") from e
        except urllib.error.URLError as e:
            raise ServerError(f"操作画面につながりません（{self.base}）: {e.reason}") from e

    # ── Job ──
    def add(self, job: Job) -> Job:
        return job_from_dict(self._call("POST", "/jobs", asdict(job))["job"])

    def get(self, job_id: str) -> Job | None:
        r = self._call("GET", f"/jobs/{job_id}")
        return job_from_dict(r["job"]) if r and r.get("job") else None

    def list(self, statuses=None, limit: int = 100) -> list[Job]:
        q = f"?limit={limit}" + (f"&status={','.join(statuses)}" if statuses else "")
        return [job_from_dict(d) for d in self._call("GET", "/jobs" + q)["jobs"]]

    def claim_next(self) -> Job | None:
        r = self._call("POST", "/claim")
        return job_from_dict(r["job"]) if r and r.get("job") else None

    def update(self, job: Job) -> None:
        self._call("POST", f"/jobs/{job.id}",
                   {"status": job.status, "done_copies": job.done_copies, "note": job.note})

    # ── 合図・状態 ──
    def send_action(self, action: str) -> None:
        self._call("POST", "/action", {"action": action})

    def take_action(self) -> str:
        return (self._call("POST", "/take-action") or {}).get("action", "")

    def set_worker_state(self, state: str, job_id: str = "") -> None:
        from .. import code_version
        self._call("POST", "/state", {"state": state, "job": job_id, "version": code_version()})

    def worker_state(self) -> dict:
        return self._call("GET", "/state")

    def publish_calibration(self, calib: dict) -> None:
        """ロボットPCで測った校正値をクラウドへ送る（画面のプレビューを実機と同じ配置にするため）。"""
        self._call("POST", "/calibration", {"calibration": calib})

    # ── 手動操作 ──
    def take_command(self) -> dict | None:
        return (self._call("POST", "/commands/take") or {}).get("command")

    def finish_command(self, cid: int, ok: bool, result: dict) -> None:
        self._call("POST", f"/commands/{cid}", {"ok": ok, "result": result})
