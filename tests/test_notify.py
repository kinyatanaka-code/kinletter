"""Google Chat への知らせ"""
import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

pytest.importorskip("flask")

from kinletter.notify import Notifier, normalize_space, _service_account
from kinletter.web import create_app

from .conftest import BODY

TOKEN = "robot-token"
ROBOT = {"Authorization": f"Bearer {TOKEN}"}


def test_normalize_space():
    assert normalize_space("spaces/AAQA1234") == "spaces/AAQA1234"
    assert normalize_space("https://mail.google.com/chat/u/0/#chat/space/AAQA1234") == "spaces/AAQA1234"
    assert normalize_space("https://chat.google.com/room/AAQA1234?cls=7") == "spaces/AAQA1234"
    assert normalize_space("") == ""


def test_service_account_key_json_or_base64():
    info = {"client_email": "kinbot@x.iam.gserviceaccount.com", "private_key": "-----BEGIN\\nKEY"}
    raw = json.dumps(info)
    assert _service_account(raw)["private_key"] == "-----BEGIN\nKEY"
    assert _service_account(base64.b64encode(raw.encode()).decode())["client_email"].startswith("kinbot@")
    assert _service_account("壊れた値") is None
    n = Notifier({"GOOGLE_CHAT_SA_KEY": raw, "KINLETTER_CHAT_SPACE": "AAQA1234"})
    assert n.method == "app" and "spaces/AAQA1234" in n.describe()["target"]
    assert Notifier({"GOOGLE_CHAT_SA_KEY": raw}).describe()["problem"]          # 送り先がない


def test_webhook_really_posts():
    got = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        n = Notifier({"KINLETTER_CHAT_WEBHOOK": f"http://127.0.0.1:{srv.server_port}/hook"})
        n.send("テスト")
        assert got == [{"text": "テスト"}] and n.last_sent
    finally:
        srv.shutdown()


@pytest.fixture
def sent(tmp_path, s):
    from dataclasses import replace
    msgs = []
    n = Notifier({}, sender=msgs.append)
    app = create_app(replace(s, db_path=str(tmp_path / "n.db")),
                     env={"KINLETTER_PASSWORD": "pw", "KINLETTER_ROBOT_TOKEN": TOKEN, "KINLETTER_SECRET": "x",
                          "KINLETTER_INSECURE_COOKIE": "1"}, notifier=n)
    c = app.test_client()
    c.post("/login", data={"password": "pw"})
    return c, msgs


def test_notifies_done_paper_and_error_once(sent):
    c, msgs = sent
    job = c.post("/api/jobs", json={"company": "株式会社テスト", "recipient": "山田太郎", "body": BODY, "copies": 2}).get_json()["job"]
    jid = job["id"]
    c.post("/api/robot/claim", headers=ROBOT)
    for _ in range(3):                                  # 紙の交換待ちは15秒ごとに届くが、知らせは1回だけ
        c.post("/api/robot/state", headers=ROBOT, json={"state": "紙の交換待ち", "job": jid})
    c.post(f"/api/robot/jobs/{jid}", headers=ROBOT, json={"status": "printing", "done_copies": 1, "note": ""})
    c.post(f"/api/robot/jobs/{jid}", headers=ROBOT, json={"status": "done", "done_copies": 2, "note": ""})
    c.post(f"/api/robot/jobs/{jid}", headers=ROBOT, json={"status": "done", "done_copies": 2, "note": ""})
    assert len(msgs) == 2
    assert "紙を替えた" in msgs[0] and "株式会社テスト 山田太郎 様" in msgs[0]
    assert "書き終わりました（2枚）" in msgs[1]

    job2 = c.post("/api/jobs", json={"company": "B社", "body": BODY}).get_json()["job"]
    c.post(f"/api/robot/jobs/{job2['id']}", headers=ROBOT, json={"status": "error", "done_copies": 0, "note": "通信エラー"})
    assert "止まりました：通信エラー" in msgs[-1]


def test_kinds_can_be_turned_off(tmp_path, s):
    msgs = []
    n = Notifier({"KINLETTER_NOTIFY": "error"}, sender=msgs.append)
    n.notify("done", "x")
    n.notify("error", "y")
    assert msgs == ["y"]


def test_test_button_and_status(sent):
    c, msgs = sent
    assert c.post("/api/notify/test").get_json()["ok"]
    assert "テスト" in msgs[-1]
    st = c.get("/api/robot-status").get_json()["notify"]
    assert st["configured"] and st["last_sent"]
