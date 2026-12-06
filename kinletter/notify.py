"""Google Chat への知らせ（kinbot と同じ2つの送り方）

  1) Chat アプリとして送る … サービスアカウントの鍵で Chat API を使う。送り主が「kinbot」の名前とアイコンになる
     環境変数 GOOGLE_CHAT_SA_KEY（kinbot と同じ鍵。JSON そのままか base64）
              KINLETTER_CHAT_SPACE（送り先のスペース。spaces/AAAA… か、スペースの URL）
     ※ そのスペースに kinbot（Chat アプリ）が追加されている必要がある
  2) Webhook で送る … スペースの「アプリと統合」→「Webhook」で作った URL
     環境変数 KINLETTER_CHAT_WEBHOOK

どちらも設定されていなければ何もしない。送信は投げっぱなし（失敗しても書字は止めない）。
何を知らせるかは KINLETTER_NOTIFY（既定 "done,error,paper"）。
"""
from __future__ import annotations

import base64
import json
import re
import threading
import time
import urllib.request
from typing import Callable

KINDS = {"done": "書き終わり", "error": "エラー", "paper": "紙の交換待ち"}
SCOPE = "https://www.googleapis.com/auth/chat.bot"


def normalize_space(s: str) -> str:
    """spaces/AAAA・chat.google.com/room/AAAA・#chat/space/AAAA のどれでも spaces/AAAA にそろえる。"""
    s = (s or "").strip()
    m = re.search(r"(?:spaces/|room/|space/)([A-Za-z0-9_-]+)", s)
    if m:
        return f"spaces/{m.group(1)}"
    return f"spaces/{s}" if re.fullmatch(r"[A-Za-z0-9_-]+", s) else ""


def _service_account(raw: str) -> dict | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    text = raw
    if not raw.startswith("{"):                       # base64 で入れている場合
        try:
            text = base64.b64decode(raw).decode("utf-8")
        except Exception:
            return None
    try:
        info = json.loads(text)
    except ValueError:
        return None
    if not info.get("client_email") or not info.get("private_key"):
        return None
    info["private_key"] = info["private_key"].replace("\\n", "\n")
    return info


def _post_json(url: str, body: dict, headers: dict | None = None, timeout: float = 15.0) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json; charset=UTF-8", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw else {}


class Notifier:
    def __init__(self, env: dict, sender: Callable[[str], None] | None = None):
        self.sa = _service_account(env.get("GOOGLE_CHAT_SA_KEY", ""))
        self.space = normalize_space(env.get("KINLETTER_CHAT_SPACE", ""))
        self.webhook = (env.get("KINLETTER_CHAT_WEBHOOK") or "").strip()
        kinds = env.get("KINLETTER_NOTIFY", "done,error,paper")
        self.kinds = {k.strip() for k in kinds.split(",") if k.strip() in KINDS}
        self.last_error = ""
        self.last_sent = ""
        self._sender = sender          # テストで差し替える
        self._token = ("", 0.0)
        self._lock = threading.Lock()

    @property
    def method(self) -> str:
        if self._sender:
            return "test"
        if self.sa and self.space:
            return "app"
        if self.webhook:
            return "webhook"
        return ""

    def describe(self) -> dict:
        target = {"app": f"Chatアプリ（{self.sa['client_email'].split('@')[0] if self.sa else ''}）で {self.space} へ",
                  "webhook": "Webhook でスペースへ", "test": "テスト用", "": ""}[self.method]
        problem = ""
        if self.sa and not self.space and not self.webhook:
            problem = "GOOGLE_CHAT_SA_KEY はありますが、送り先 KINLETTER_CHAT_SPACE がありません"
        return {"configured": bool(self.method), "target": target, "problem": problem,
                "kinds": [KINDS[k] for k in KINDS if k in self.kinds],
                "last_error": self.last_error, "last_sent": self.last_sent}

    # ── 送る ──
    def _access_token(self) -> str:
        if self._token[0] and time.time() < self._token[1] - 60:
            return self._token[0]
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account
        creds = service_account.Credentials.from_service_account_info(self.sa, scopes=[SCOPE])
        creds.refresh(Request())
        self._token = (creds.token, time.time() + 3000)
        return creds.token

    def send(self, text: str) -> None:
        """すぐ送る（失敗したら例外）。"""
        text = text[:3800]
        with self._lock:
            if self._sender:
                self._sender(text)
            elif self.method == "app":
                _post_json(f"https://chat.googleapis.com/v1/{self.space}/messages", {"text": text},
                           {"Authorization": f"Bearer {self._access_token()}"})
            elif self.method == "webhook":
                _post_json(self.webhook, {"text": text})
            else:
                raise RuntimeError("チャット通知が設定されていません")
            self.last_sent = time.strftime("%Y-%m-%d %H:%M:%S")
            self.last_error = ""

    def notify(self, kind: str, text: str) -> None:
        """種類がオンなら、裏で送る（書字や画面の応答を待たせない）。"""
        if kind not in self.kinds or not self.method:
            return

        def run():
            try:
                self.send(text)
            except Exception as e:
                hint = ""
                if "403" in str(e) or "404" in str(e):
                    hint = "（送り先のスペースに kinbot が追加されているか確認してください）"
                self.last_error = f"{e}{hint}"[:300]
                print(f"[notify] 送れませんでした: {self.last_error}", flush=True)

        if self._sender:
            run()
        else:
            threading.Thread(target=run, daemon=True).start()


def job_label(job) -> str:
    to = " ".join(x for x in (job.company, job.recipient) if x).strip()
    if to:
        if job.recipient and not job.recipient.endswith(("様", "御中", "殿")):
            to += " 様"
    else:                                     # 宛名を入れない使い方では、本文の書き出しで見分ける
        head = " ".join((job.body or job.layout or "").split())
        to = f"「{head[:16]}{'…' if len(head) > 16 else ''}」"
    return f"No.{job.id} {to}"
