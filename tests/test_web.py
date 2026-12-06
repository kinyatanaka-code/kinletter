"""操作画面（クラウド）とロボットPC（HttpQueue）の通し確認"""
import threading
from dataclasses import replace

import pytest

pytest.importorskip("flask")

from werkzeug.serving import make_server

from kinletter.jobs import DONE, QUEUED
from kinletter.jobs.http import HttpQueue, ServerError
from kinletter.machine.fake import FakeMachine
from kinletter.web import create_app
from kinletter.worker import Worker

from .conftest import BODY

TOKEN = "robot-token-for-test"


@pytest.fixture
def app(tmp_path, s):
    s = replace(s, db_path=str(tmp_path / "server.db"))
    env = {"KINLETTER_PASSWORD": "pw", "KINLETTER_ROBOT_TOKEN": TOKEN, "KINLETTER_SECRET": "x",
           "KINLETTER_INSECURE_COOKIE": "1"}
    return create_app(s, env=env)


@pytest.fixture
def client(app):
    c = app.test_client()
    assert c.post("/login", data={"password": "pw"}).status_code == 302
    return c


def test_needs_password_and_token(tmp_path, s):
    with pytest.raises(RuntimeError):
        create_app(replace(s, db_path=str(tmp_path / "x.db")), env={})


def test_login_required(app):
    c = app.test_client()
    assert c.get("/api/jobs").status_code == 401
    assert c.post("/login", data={"password": "違う"}).headers["Location"].endswith("error=1")
    assert c.post("/api/robot/claim").status_code == 401
    assert c.post("/api/robot/claim", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_preview_and_submit(client):
    d = {"company": "株式会社テスト", "recipient": "山田太郎", "body": BODY, "copies": 2}
    pv = client.post("/api/preview", json=d).get_json()
    assert pv["ok"] and pv["svg"].startswith("<svg")
    assert "拝啓" not in pv["layout_text"] and pv["layout_text"].startswith(BODY[:10])   # 書いたとおり（型を付けない）
    job = client.post("/api/jobs", json=d).get_json()["job"]
    assert job["status"] == QUEUED and job["copies"] == 2


def test_overflow_is_rejected_on_submit(client):
    r = client.post("/api/jobs", json={"company": "A", "body": BODY * 6})
    assert r.status_code == 400 and r.get_json()["problems"]


def test_manual_layout_preview(client):
    pv = client.post("/api/preview", json={"mode": "manual", "layout": "拝啓\n　さて、テストです。\n＞敬具"}).get_json()
    assert pv["ok"], pv["problems"]


def test_cancel_and_retry(client):
    job = client.post("/api/jobs", json={"company": "A", "body": BODY}).get_json()["job"]
    assert client.post(f"/api/jobs/{job['id']}/cancel").get_json()["job"]["status"] == "cancelled"
    assert client.post(f"/api/jobs/{job['id']}/cancel").status_code == 400
    assert client.post(f"/api/jobs/{job['id']}/retry").get_json()["job"]["status"] == QUEUED


def test_robot_pc_end_to_end(app, client, s, monkeypatch):
    """画面で依頼 → ロボットPC（HttpQueue＋偽の機械）が取って書く → 画面で完了が見える。"""
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        with pytest.raises(ServerError):
            HttpQueue(url, "wrong").claim_next()
        q = HttpQueue(url, TOKEN)
        job = client.post("/api/jobs", json={"company": "株式会社テスト", "body": BODY}).get_json()["job"]
        m = FakeMachine()
        w = Worker(q, m, s, log=lambda _: None, sleep=lambda _: None)
        w.publish_calibration()
        assert w.step()
        jobs = {j["id"]: j for j in client.get("/api/jobs").get_json()["jobs"]}
        assert jobs[job["id"]]["status"] == DONE and m.programs
        st = client.get("/api/robot-status").get_json()["robot"]
        assert st["online"] and st["calibration"]["rule_pitch"] == s.rule_pitch

        client.post("/api/robot-action", json={"action": "pause"})
        assert not w.step() and w.control.paused       # 画面の一時停止がロボットPCに届く
    finally:
        server.shutdown()


def test_token_with_spaces_from_paste(tmp_path, s):
    """Railway に貼り付けたとき前後に空白・改行が入っても合言葉が一致する。"""
    app = create_app(replace(s, db_path=str(tmp_path / "y.db")),
                     env={"KINLETTER_PASSWORD": " pw\n", "KINLETTER_ROBOT_TOKEN": f" {TOKEN}\r\n"})
    c = app.test_client()
    assert c.post("/api/robot/claim", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200
    assert c.post("/login", data={"password": "pw"}).headers["Location"] == "/"


def test_manual_from_screen_end_to_end(app, client, s, tmp_path):
    """画面の手動操作 → クラウド → ロボットPC（HttpQueue）→ 結果が画面に返る。"""
    assert client.post("/api/manual", json={"kind": "position"}).status_code == 409   # オフライン中は送らない
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        q = HttpQueue(f"http://127.0.0.1:{server.server_port}", TOKEN)
        w = Worker(q, FakeMachine(mpos=(300.0, 80.0)), s, log=lambda _: None, sleep=lambda _: None,
                   calibration_path=tmp_path / "calibration.json")
        w.step()                                   # オンラインにする
        cid = client.post("/api/manual", json={"kind": "set_origin"}).get_json()["id"]
        assert w.step()
        r = client.get(f"/api/manual/{cid}").get_json()
        assert r["status"] == "done" and (r["result"]["x"], r["result"]["y"]) == (0.0, 0.0)
        assert client.get("/api/robot-status").get_json()["robot"]["calibration"]["frame_x0"] == 0.0
    finally:
        server.shutdown()


def test_robot_version_is_shown(client):
    """ロボットPCが送ってきた版が画面に届く（画面の版と見比べて、古いままか分かる）。"""
    client.post("/api/robot/state", headers={"Authorization": f"Bearer {TOKEN}"},
                json={"state": "待機中", "job": "", "version": "abc1234"})
    d = client.get("/api/robot-status").get_json()
    assert d["robot"]["version"] == "abc1234" and "server_version" in d
