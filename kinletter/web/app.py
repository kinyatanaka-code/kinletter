"""操作画面（クラウドで動かす。Railway 想定）

  人用   … 画面（/）と /api/*。合言葉でログイン
  ロボット用 … /api/robot/*。ロボットPCの worker がトークンで使う（ロボットPCは取りに来るだけ）

環境変数（Railway の Variables に入れる）:
  KINLETTER_PASSWORD     画面の合言葉（必須）
  KINLETTER_ROBOT_TOKEN  ロボットPC用の合言葉（必須。長いランダム文字列）
  KINLETTER_SECRET       ログインを保つための秘密の文字列（任意。無ければ起動ごとに作る＝再起動でログアウト）
  KINLETTER_DB_PATH      キューの保存先（Railway は Volume を /data に付けて /data/kinletter.db）
  ANTHROPIC_API_KEY      AI で主文を作るとき（任意）
  GOOGLE_CHAT_SA_KEY ＋ KINLETTER_CHAT_SPACE  書き終わりなどを Google Chat に kinbot の名前で知らせる（任意）
  KINLETTER_CHAT_WEBHOOK                      または Webhook で知らせる（任意）
"""
from __future__ import annotations

import datetime as _dt
import hmac
import json
import os
import secrets
from dataclasses import asdict, replace
from functools import wraps
from pathlib import Path

from flask import Flask, jsonify, redirect, request, send_from_directory, session
from werkzeug.middleware.proxy_fix import ProxyFix

from ..jobs import ACTIONS, CANCELLED, COMMANDS, DONE, DRAFT, ERROR, QUEUED, RESTART, STATUSES, Job
from ..jobs.sqlite import SQLiteQueue
from ..notify import Notifier, job_label
from ..pipeline import layout_job
from ..preview import to_svg
from ..settings import Settings, calibration_values, load_settings

STATIC = Path(__file__).parent / "static"
ONLINE_SECONDS = 90          # この秒数以内に連絡があればロボットPCは「オンライン」（worker は15秒ごと＋区切りごとに連絡）


def create_app(settings: Settings | None = None, env: dict | None = None,
               notifier: Notifier | None = None) -> Flask:
    env = os.environ if env is None else env
    base = settings or load_settings()
    password = env.get("KINLETTER_PASSWORD", "").strip()          # 貼り付けで混ざる前後の空白・改行は無視
    robot_token = env.get("KINLETTER_ROBOT_TOKEN", "").strip()
    if not password or not robot_token:
        raise RuntimeError("KINLETTER_PASSWORD と KINLETTER_ROBOT_TOKEN を設定してください")

    app = Flask(__name__, static_folder=None)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)     # Railway の https・ドメインを正しく見る
    notifier = notifier or Notifier(env)
    app.secret_key = env.get("KINLETTER_SECRET") or secrets.token_hex(32)
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      SESSION_COOKIE_SECURE=env.get("KINLETTER_INSECURE_COOKIE") != "1",
                      PERMANENT_SESSION_LIFETIME=_dt.timedelta(days=30))
    q = SQLiteQueue(base.path(base.db_path))

    def current_settings() -> Settings:
        """ロボットPCから届いた校正値で、プレビューを実機と同じ配置にする。"""
        cal = q.calibration().get("values") or {}
        return replace(base, **calibration_values(cal)) if cal else base

    # ─────────────── 認証 ───────────────
    def login_required(f):
        @wraps(f)
        def wrapper(*a, **kw):
            if not session.get("user"):
                if request.path.startswith("/api/"):
                    return jsonify(error="ログインしてください"), 401
                return redirect("/login")
            return f(*a, **kw)
        return wrapper

    def robot_required(f):
        @wraps(f)
        def wrapper(*a, **kw):
            auth = request.headers.get("Authorization", "")
            if not hmac.compare_digest(auth.encode(), f"Bearer {robot_token}".encode()):
                return jsonify(error="unauthorized"), 401
            return f(*a, **kw)
        return wrapper

    @app.get("/login")
    def login_page():
        return send_from_directory(STATIC, "login.html")

    @app.post("/login")
    def login():
        ok = hmac.compare_digest((request.form.get("password") or "").strip().encode(), password.encode())
        if not ok:
            return redirect("/login?error=1")
        session.permanent = True
        session["user"] = True
        return redirect("/")

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect("/login")

    @app.get("/")
    @login_required
    def index():
        return send_from_directory(STATIC, "index.html")

    @app.get("/static/<path:name>")
    def static_files(name):
        return send_from_directory(STATIC, name)

    @app.get("/healthz")
    def healthz():
        return "ok"

    @app.after_request
    def compress(resp):
        """プレビューの線データは大きい（数百KB）ので gzip で送る（スマホの回線でも軽く）。"""
        if (resp.direct_passthrough or resp.status_code != 200 or "gzip" not in request.headers.get("Accept-Encoding", "")
                or resp.headers.get("Content-Encoding") or not resp.mimetype.startswith(("application/json", "text/"))):
            return resp
        data = resp.get_data()
        if len(data) < 2048:
            return resp
        import gzip
        resp.set_data(gzip.compress(data, 6))
        resp.headers["Content-Encoding"] = "gzip"
        resp.headers["Vary"] = "Accept-Encoding"
        return resp

    # ─────────────── 画面用 API ───────────────
    def robot_view() -> dict:
        st = q.worker_state()
        online = False
        if st.get("at"):
            try:
                at = _dt.datetime.strptime(st["at"], "%Y-%m-%d %H:%M:%S")
                online = (_dt.datetime.now() - at).total_seconds() < ONLINE_SECONDS
            except ValueError:
                pass
        cal = q.calibration()
        return {**st, "online": online and st.get("state") != "停止中",
                "calibration": cal.get("values"), "calibration_at": cal.get("at", "")}

    @app.get("/api/me")
    @login_required
    def me():
        s = current_settings()
        return jsonify(require_approval=s.require_approval,
                       ai=bool(env.get("ANTHROPIC_API_KEY")), sender=s.sender,
                       h_min=s.fit_h_min, h_max=s.fit_h_max)

    def job_from_request(d: dict) -> Job:
        layout = (d.get("layout") or "") if d.get("mode") == "manual" else ""
        try:
            h = float(d.get("h") or 0) if layout else 0.0
            copies = max(1, min(20, int(d.get("copies") or 1)))
        except ValueError:
            h, copies = 0.0, 1
        return Job(company=(d.get("company") or "").strip(),
                   recipient=(d.get("recipient") or "").strip(), body=(d.get("body") or "").strip(),
                   layout=layout, h=h, copies=copies)

    def preview_payload(job: Job) -> dict:
        s = current_settings()
        try:
            res = layout_job(job, s)
        except ValueError as e:                    # 主文が空など
            return {"ok": False, "problems": [str(e)], "svg": "", "missing": []}
        problems = list(res.problems)
        if res.missing:
            problems.append("フォントに無い字: " + " ".join(res.missing))
        return {"ok": not problems, "problems": problems, "missing": res.missing, "h": res.h,
                "h_min": s.fit_h_min, "h_max": s.fit_h_max, "columns": len(res.columns), "strokes": len(res.machine),
                "layout_text": res.as_text(), "svg": to_svg(res, s, footer=False)}

    @app.post("/api/preview")
    @login_required
    def preview():
        return jsonify(preview_payload(job_from_request(request.get_json(force=True) or {})))

    @app.get("/api/jobs")
    @login_required
    def list_jobs():
        return jsonify(jobs=[asdict(j) for j in q.list(limit=200)])

    @app.post("/api/jobs")
    @login_required
    def add_job():
        job = job_from_request(request.get_json(force=True) or {})
        pv = preview_payload(job)
        if not pv["ok"]:
            return jsonify(error="このままでは書けません", problems=pv["problems"]), 400
        job.status = DRAFT if current_settings().require_approval else QUEUED
        return jsonify(job=asdict(q.add(job)))

    @app.get("/api/jobs/<job_id>/preview")
    @login_required
    def job_preview(job_id):
        job = q.get(job_id)
        if not job:
            return jsonify(error="ありません"), 404
        return jsonify(preview_payload(job))

    @app.post("/api/jobs/<job_id>/<op>")
    @login_required
    def job_op(job_id, op):
        job = q.get(job_id)
        if not job:
            return jsonify(error="ありません"), 404
        allowed = {"approve": ((DRAFT,), QUEUED), "retry": ((ERROR, CANCELLED), QUEUED),
                   "cancel": ((DRAFT, QUEUED), CANCELLED)}
        if op not in allowed or job.status not in allowed[op][0]:
            return jsonify(error=f"いまの状態（{job.status}）ではできません"), 400
        job.status = allowed[op][1]
        job.note = "画面から取り消し" if op == "cancel" else ""
        if op == "retry" and job.done_copies >= job.copies:
            job.done_copies = 0
        q.update(job)
        return jsonify(job=asdict(job))

    @app.get("/api/robot-status")
    @login_required
    def robot_status():
        counts = {st: 0 for st in STATUSES}
        for j in q.list(limit=500):
            counts[j.status] = counts.get(j.status, 0) + 1
        from .. import code_version
        return jsonify(robot=robot_view(), counts=counts, notify=notifier.describe(), server_version=code_version())

    @app.post("/api/robot-action")
    @login_required
    def robot_action():
        action = (request.get_json(force=True) or {}).get("action", "")
        if action not in ACTIONS:
            return jsonify(error="知らない合図"), 400
        if action == RESTART:
            robot = robot_view()
            if not robot["online"]:
                return jsonify(error="ロボットPCがオフラインなので、再起動の合図を受け取れません"), 409
            if robot.get("state") in ("書き込み中", "紙の交換待ち"):
                return jsonify(error="手紙を書いている途中です。書き終わってから更新・再起動してください"), 409
        q.send_action(action)
        return jsonify(ok=True)

    @app.post("/api/notify/test")
    @login_required
    def notify_test():
        try:
            notifier.send(f"【kinletter】チャット通知のテストです。書き終わり・エラー・紙の交換待ちをここに知らせます。\n{request.host_url}")
        except Exception as e:
            notifier.last_error = str(e)[:300]
            return jsonify(error=f"送れませんでした: {e}"), 502
        return jsonify(ok=True)

    @app.post("/api/manual")
    @login_required
    def manual():
        """画面の手動操作（矢印・ペン・原点・枠）をロボットPCへ。結果は /api/manual/<id> で見る。"""
        d = request.get_json(force=True) or {}
        kind = d.get("kind", "")
        if kind not in COMMANDS:
            return jsonify(error="知らない操作"), 400
        robot = robot_view()
        if not robot["online"]:
            return jsonify(error="ロボットPCがオフラインです（START.bat worker を起動してください）"), 409
        if robot.get("state") == "書き込み中":
            return jsonify(error="書いている最中は手動で動かせません"), 409
        return jsonify(id=q.add_command(kind, d.get("args") or {}))

    @app.get("/api/manual/<int:cid>")
    @login_required
    def manual_result(cid):
        c = q.get_command(cid)
        if not c:
            return jsonify(error="ありません"), 404
        return jsonify(status=c["status"], result=c["result"])

    @app.post("/api/ai/body")
    @login_required
    def ai_body():
        if not env.get("ANTHROPIC_API_KEY"):
            return jsonify(error="AI のキーが設定されていません"), 400
        d = request.get_json(force=True) or {}
        from ..ai import generate_body
        try:
            body = generate_body(d.get("company", ""), d.get("situation", ""), current_settings(),
                                 d.get("recipient", ""))
        except Exception as e:
            return jsonify(error=f"AI で作れませんでした: {e}"), 502
        return jsonify(body=body)

    # ─────────────── ロボットPC用 API ───────────────
    @app.post("/api/robot/claim")
    @robot_required
    def r_claim():
        job = q.claim_next()
        return jsonify(job=asdict(job) if job else None)

    @app.get("/api/robot/jobs")
    @robot_required
    def r_list():
        st = tuple(s for s in (request.args.get("status") or "").split(",") if s) or None
        return jsonify(jobs=[asdict(j) for j in q.list(statuses=st, limit=int(request.args.get("limit", 100)))])

    @app.post("/api/robot/jobs")
    @robot_required
    def r_add():
        d = request.get_json(force=True) or {}
        job = Job(**{k: d[k] for k in ("staff", "company", "recipient", "body", "layout", "h", "copies")
                     if k in d}, status=d.get("status", QUEUED))
        return jsonify(job=asdict(q.add(job)))

    @app.get("/api/robot/jobs/<job_id>")
    @robot_required
    def r_get(job_id):
        job = q.get(job_id)
        return jsonify(job=asdict(job) if job else None)

    @app.post("/api/robot/jobs/<job_id>")
    @robot_required
    def r_update(job_id):
        job = q.get(job_id)
        if not job:
            return jsonify(error="ありません"), 404
        d = request.get_json(force=True) or {}
        before = job.status
        if d.get("status") in STATUSES:
            job.status = d["status"]
        job.done_copies = int(d.get("done_copies", job.done_copies))
        job.note = str(d.get("note", job.note))[:300]
        q.update(job)
        if job.status != before:
            if job.status == DONE:
                notifier.notify("done", f"【kinletter】{job_label(job)} の手紙を書き終わりました"
                                        f"（{job.done_copies}枚）\n{request.host_url}")
            elif job.status == ERROR:
                notifier.notify("error", f"【kinletter】{job_label(job)} で止まりました：{job.note}\n"
                                         f"画面で確認してください {request.host_url}")
        return jsonify(ok=True)

    @app.post("/api/robot/action")
    @robot_required
    def r_send_action():
        action = (request.get_json(force=True) or {}).get("action", "")
        if action not in ACTIONS:
            return jsonify(error="知らない合図"), 400
        q.send_action(action)
        return jsonify(ok=True)

    @app.post("/api/robot/take-action")
    @robot_required
    def r_take_action():
        return jsonify(action=q.take_action())

    @app.route("/api/robot/state", methods=["GET", "POST"])
    @robot_required
    def r_state():
        if request.method == "POST":
            d = request.get_json(force=True) or {}
            state, job_id = str(d.get("state", ""))[:40], str(d.get("job", ""))[:20]
            before = q.worker_state()
            q.set_worker_state(state, job_id, str(d.get("version", ""))[:12])
            if state == "紙の交換待ち" and (before.get("state"), before.get("job")) != (state, job_id):
                job = q.get(job_id) if job_id else None
                label = job_label(job) if job else f"No.{job_id}"
                done = f"{job.done_copies}/{job.copies}枚目まで" if job else "1枚"
                notifier.notify("paper", f"【kinletter】{label} の{done}書き終わりました。"
                                         f"新しい便箋に替えて「紙を替えた」を押してください\n{request.host_url}")
            return jsonify(ok=True)
        return jsonify(q.worker_state())

    @app.post("/api/robot/commands/take")
    @robot_required
    def r_take_command():
        return jsonify(command=q.take_command())

    @app.post("/api/robot/commands/<int:cid>")
    @robot_required
    def r_finish_command(cid):
        d = request.get_json(force=True) or {}
        result = d.get("result") or {}
        q.finish_command(cid, bool(d.get("ok")), result)
        if result.get("calibration"):
            q.publish_calibration(calibration_values(result["calibration"]))
        return jsonify(ok=True)

    @app.post("/api/robot/calibration")
    @robot_required
    def r_calibration():
        cal = (request.get_json(force=True) or {}).get("calibration") or {}
        q.publish_calibration(calibration_values(cal))
        return jsonify(ok=True)

    return app


def main():
    """ローカルで試すとき: python -m kinletter.web（http://localhost:8000）"""
    env = dict(os.environ)
    env.setdefault("KINLETTER_INSECURE_COOKIE", "1")
    app = create_app(env=env)
    app.run(host="0.0.0.0", port=int(env.get("PORT", 8000)), debug=False)
