"""自動起動（一時停止で始まる）と、画面からの更新・再起動"""
from kinletter.jobs import QUEUED, RESTART_EXIT_CODE, Job
from kinletter.jobs.sqlite import SQLiteQueue
from kinletter.machine.fake import FakeMachine
from kinletter.worker import Worker

from .conftest import BODY


def _worker(tmp_path, s, q):
    return Worker(q, FakeMachine(), s, log=lambda _: None, sleep=lambda _: None,
                  calibration_path=tmp_path / "calibration.json")


def test_autostart_waits_paused_until_resume(tmp_path, s):
    """自動起動では、依頼があっても「再開」が押されるまで書かない。位置合わせはできる。"""
    q = SQLiteQueue(tmp_path / "q.db")
    job = q.add(Job(company="A", body=BODY))
    w = _worker(tmp_path, s, q)
    w.control.pause()                                   # run_forever(start_paused=True) と同じ状態
    assert not w.step() and q.get(job.id).status == QUEUED
    assert q.worker_state()["state"] == "一時停止中"
    cid = q.add_command("position", {})
    assert w.step() and q.get_command(cid)["status"] == "done"
    q.send_action("resume")
    assert w.step() and q.get(job.id).status == "done"


def test_restart_signal_ends_with_restart_code(tmp_path, s):
    q = SQLiteQueue(tmp_path / "q.db")
    w = _worker(tmp_path, s, q)
    q.send_action("restart")
    assert w.run_forever(poll_seconds=0, start_paused=True) == RESTART_EXIT_CODE
    assert q.worker_state()["state"] == "再起動中"


def test_restart_is_refused_while_writing(tmp_path, s):
    import pytest
    pytest.importorskip("flask")
    from dataclasses import replace
    from kinletter.web import create_app
    app = create_app(replace(s, db_path=str(tmp_path / "w.db")),
                     env={"KINLETTER_PASSWORD": "pw", "KINLETTER_ROBOT_TOKEN": "t", "KINLETTER_SECRET": "x",
                          "KINLETTER_INSECURE_COOKIE": "1"})
    c = app.test_client()
    c.post("/login", data={"password": "pw"})
    robot = {"Authorization": "Bearer t"}
    assert c.post("/api/robot-action", json={"action": "restart"}).status_code == 409        # オフライン
    c.post("/api/robot/state", headers=robot, json={"state": "書き込み中", "job": "1"})
    assert c.post("/api/robot-action", json={"action": "restart"}).status_code == 409        # 書いている途中
    c.post("/api/robot/state", headers=robot, json={"state": "待機中", "job": ""})
    assert c.post("/api/robot-action", json={"action": "restart"}).get_json()["ok"]
    assert c.post("/api/robot/take-action", headers=robot).get_json()["action"] == "restart"
