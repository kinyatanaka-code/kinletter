"""Google スプレッドシートをキューにする（ポニーの Orders / Control シートと同じ形）

ポニーの GAS フォームが積んだ注文を、そのまま kinletter の worker で書ける。
5人がブラウザから依頼する段階で使う。※実シートでの動作確認はまだ（鍵が要るため）

Orders シートの列（1行目は見出し）:
  A:ID  B:受付日時  C:担当  D:会社  E:宛名  F:文面  G:ステータス  H:処理日時  I:備考
Control シート: B1=指示（一時停止/再開/中止/次へ） B2=状態 B3=処理中の注文 B4=更新時刻

鍵（サービスアカウントJSON）は secrets/ に置き、コードや zip に混ぜない。
"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path

from . import CANCEL, CANCELLED, DONE, ERROR, NEXT, PAUSE, PRINTING, QUEUED, RESUME, Job

COL = {"id": 1, "received": 2, "staff": 3, "company": 4, "recipient": 5, "message": 6,
       "status": 7, "processed": 8, "note": 9}
TO_SHEET = {QUEUED: "待ち", PRINTING: "処理中", DONE: "完了", ERROR: "エラー", CANCELLED: "キャンセル"}
FROM_SHEET = {v: k for k, v in TO_SHEET.items()}
ACTION_WORDS = {"一時停止": PAUSE, "再開": RESUME, "中止": CANCEL, "次へ": NEXT}


def _now() -> str:
    return _dt.datetime.now().strftime("%Y/%m/%d %H:%M:%S")


class SheetsQueue:
    def __init__(self, spreadsheet_id: str, key_file: str | Path,
                 orders_sheet: str = "Orders", control_sheet: str = "Control"):
        import gspread
        from google.oauth2.service_account import Credentials

        creds = Credentials.from_service_account_file(
            str(key_file), scopes=["https://www.googleapis.com/auth/spreadsheets"])
        sh = gspread.authorize(creds).open_by_key(spreadsheet_id)
        self.orders = sh.worksheet(orders_sheet)
        try:
            self.control = sh.worksheet(control_sheet)
        except gspread.WorksheetNotFound:
            self.control = sh.add_worksheet(title=control_sheet, rows=10, cols=2)
            self.control.update([["指示", ""], ["状態", "待機中"], ["処理中の注文", ""], ["更新時刻", ""]], "A1:B4")

    def _row_to_job(self, i: int, row: list[str]) -> Job:
        cell = lambda k: row[COL[k] - 1] if len(row) >= COL[k] else ""
        return Job(id=cell("id") or f"row{i}", staff=cell("staff"), company=cell("company"),
                   recipient=cell("recipient"), body=cell("message"),
                   status=FROM_SHEET.get(cell("status").strip(), cell("status").strip()),
                   note=cell("note"), created_at=cell("received"), extra={"row": i})

    def _all(self) -> list[Job]:
        values = self.orders.get_all_values()
        return [self._row_to_job(i, r) for i, r in enumerate(values[1:], start=2)]

    def add(self, job: Job) -> Job:
        n = len(self.orders.get_all_values())
        job.id = job.id or f"KL{n:05d}"
        self.orders.append_row([job.id, _now(), job.staff, job.company, job.recipient, job.body,
                                TO_SHEET[QUEUED], "", ""])
        job.extra["row"] = n + 1
        return job

    def get(self, job_id: str) -> Job | None:
        return next((j for j in self._all() if j.id == job_id), None)

    def list(self, statuses=None, limit: int = 100) -> list[Job]:
        jobs = [j for j in self._all() if not statuses or j.status in statuses]
        return jobs[::-1][:limit]

    def claim_next(self) -> Job | None:
        job = next((j for j in self._all() if j.status == QUEUED), None)
        if job:
            job.status = PRINTING
            self.orders.update_cell(job.extra["row"], COL["status"], TO_SHEET[PRINTING])
        return job

    def update(self, job: Job) -> None:
        row = job.extra["row"]
        self.orders.update_cell(row, COL["status"], TO_SHEET.get(job.status, job.status))
        if job.status in (DONE, ERROR, CANCELLED):
            self.orders.update_cell(row, COL["processed"], _now())
        self.orders.update_cell(row, COL["note"], job.note)

    def send_action(self, action: str) -> None:
        word = {v: k for k, v in ACTION_WORDS.items()}[action]
        self.control.update_acell("B1", word)

    def take_action(self) -> str:
        word = (self.control.acell("B1").value or "").strip()
        if word:
            self.control.update_acell("B1", "")
        return ACTION_WORDS.get(word, "")

    def set_worker_state(self, state: str, job_id: str = "") -> None:
        self.control.update([[state], [job_id], [_now()]], "B2:B4")

    def worker_state(self) -> dict:
        v = self.control.get("B2:B4")
        g = lambda i: v[i][0] if len(v) > i and v[i] else ""
        return {"state": g(0), "job": g(1), "at": g(2)}
