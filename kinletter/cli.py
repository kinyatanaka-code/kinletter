"""kinletter のコマンド

  python -m kinletter check                     環境の自己診断
  python -m kinletter preview --body "…" --company "株式会社テスト" --recipient "山田太郎"
  python -m kinletter add     --body "…" --company … [--copies 2] [--ai "商談状況"]
  python -m kinletter list
  python -m kinletter worker  [--fake]          キューを見て書き続ける（--fake はロボットなし）
  python -m kinletter pause | resume | cancel | next
  python -m kinletter frame                     便箋の枠をペンを上げてなぞる

ロボットが動くコマンド（worker・frame）は、実行前に必ず人に確認する。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .jobs import ACTIONS, DRAFT, QUEUED, Job
from .settings import Settings, load_settings


def _out(msg: str = ""):
    print(msg, flush=True)


def open_queue(s: Settings):
    if s.queue == "http":
        from .jobs.http import HttpQueue, robot_token
        from .settings import ROOT
        return HttpQueue(s.server_url, robot_token(ROOT))
    if s.queue == "sheets":
        from .jobs.sheets import SheetsQueue
        if not s.sheets_id:
            sys.exit("settings.toml の sheets_id が空です")
        return SheetsQueue(s.sheets_id, s.path(s.sheets_key))
    from .jobs.sqlite import SQLiteQueue
    return SQLiteQueue(s.path(s.db_path))


def open_machine(s: Settings, fake: bool):
    if fake:
        from .machine.fake import FakeMachine
        return FakeMachine()
    from .machine.grbl import GrblMachine
    return GrblMachine(s.port, s.baud, s.rx_buffer)


def _confirm(what: str, yes: bool) -> bool:
    if yes:
        return True
    _out(f"これから {what} ロボットが動きます。")
    _out("  ・紙とペンはセットしましたか？")
    _out("  ・原点合わせ（電源OFF → ヘッドを紙の左下へ → 電源ON）は済みましたか？")
    return input("よければ y を入力: ").strip().lower() == "y"


def _read(path: str | None, text: str | None) -> str:
    if path:
        return Path(path).read_text(encoding="utf-8")
    return (text or "").replace("\\n", "\n")


def _job_from_args(a, s: Settings) -> Job:
    body = _read(a.body_file, a.body)
    if getattr(a, "ai", None):
        from .ai import generate_body
        _out("主文を AI で作っています…")
        body = generate_body(a.company, a.ai, s, a.recipient)
        _out(body)
    return Job(staff=getattr(a, "staff", "") or "", company=a.company or "", recipient=a.recipient or "",
               body=body, layout=_read(a.layout_file, None), h=a.h or 0.0,
               copies=getattr(a, "copies", 1) or 1)


# ─────────────── コマンド ───────────────
def cmd_check(a, s: Settings):
    ok = True

    def line(good, label, detail=""):
        nonlocal ok
        ok = ok and good is not False
        mark = "OK" if good else ("--" if good is None else "NG")
        _out(f"[{mark}] {label}  {detail}")

    for mod in ("numpy", "freetype", "skimage", "sknw", "serial"):
        try:
            __import__(mod)
            line(True, f"ライブラリ {mod}")
        except ImportError:
            line(False, f"ライブラリ {mod}", "pip install -e . で入れてください")
    font = s.path(s.font)
    line(font.exists(), "フォント", str(font))
    from .machine.grbl import detect_port
    port = detect_port(default="") if s.port == "auto" else s.port
    line(bool(port) or None, "ロボットのポート", port or "見つかりません（書字以外は使えます）")
    line(True, "枠", f"左下({s.frame_x0}, {s.frame_y0}) {s.frame_w}×{s.frame_h}mm  罫線{s.rule_pitch}mm")
    lifted = s.frame_top + s.skew_comp * s.frame_w      # 傾き補正で左上がいちばん持ち上がる
    line(lifted <= s.safe_y_max or None, "傾き補正後の左上",
         f"Y{lifted:.1f}mm（安全範囲 {s.safe_y_max}mm まで）"
         + ("" if lifted <= s.safe_y_max else " → 左端まで使う文面は書けません。枠か skew_comp を見直してください"))
    line(True, "ペン", f"接地Z{s.pen_down_z} / 上げZ{s.pen_up_z} / 退避Z{s.travel_z}")
    line(True, "キュー", s.queue + {"sqlite": f"（{s.path(s.db_path)}）", "http": f"（{s.server_url}）"}.get(s.queue, ""))
    if s.queue == "http":
        try:
            st = open_queue(s).worker_state()
            line(True, "操作画面との接続", f"つながりました（いまの状態: {st.get('state', '')}）")
        except Exception as e:
            line(False, "操作画面との接続", str(e))
    if s.queue == "sheets":
        line(s.path(s.sheets_key).exists(), "サービスアカウント鍵", str(s.sheets_key))
    import os
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY")) or s.path("secrets/anthropic_key.txt").exists()
    line(has_key or None, "AI 文面（任意）", "キーあり" if has_key else "キーなし（AI 以外は使えます）")
    return 0 if ok else 1


def cmd_preview(a, s: Settings):
    from .pipeline import layout_job
    from .preview import to_svg

    if a.job:
        job = open_queue(s).get(a.job)
        if not job:
            sys.exit(f"Job {a.job} がありません")
    else:
        job = _job_from_args(a, s)
    res = layout_job(job, s)
    out = Path(a.out)
    out.write_text(to_svg(res, s, title=f"{job.company} {job.recipient}"), encoding="utf-8")
    _out(f"文字 {res.h}mm・{len(res.columns)}列・線 {len(res.machine)}本  → {out}")
    if res.missing:
        _out("フォントに無い字: " + " ".join(res.missing))
    for p in res.problems:
        _out("NG: " + p)
    if a.print_layout:
        _out("----- レイアウト（直して --layout-file に渡せます）-----")
        _out(res.as_text())
    return 0 if res.ok and not res.missing else 1


def cmd_add(a, s: Settings):
    job = _job_from_args(a, s)
    job.status = DRAFT if a.draft else QUEUED
    job = open_queue(s).add(job)
    _out(f"Job {job.id} を追加しました（{job.status}）")
    return 0


def cmd_list(a, s: Settings):
    q = open_queue(s)
    st = q.worker_state()
    _out(f"worker: {st.get('state')}  {('Job ' + st['job']) if st.get('job') else ''}  {st.get('at', '')}")
    for j in q.list(limit=a.limit):
        _out(f"{j.id:>5}  {j.status:<9} {j.done_copies}/{j.copies}枚  {j.company} {j.recipient}  {j.note}")
    return 0


def cmd_approve(a, s: Settings):
    q = open_queue(s)
    job = q.get(a.id)
    if not job:
        sys.exit(f"Job {a.id} がありません")
    job.status, job.note = QUEUED, ""
    q.update(job)
    _out(f"Job {job.id} を書き出し待ちにしました")
    return 0


def cmd_action(a, s: Settings):
    open_queue(s).send_action(a.command)
    _out(f"{a.command} を送りました")
    return 0


def cmd_worker(a, s: Settings):
    from .worker import Worker
    autostart = getattr(a, "autostart", False)
    if getattr(a, "child", False) or a.fake:
        # 書く係（子）。--paused なら一時停止で始め、画面の「再開」で書き始める
        return Worker(open_queue(s), open_machine(s, a.fake), s).run_forever(
            start_paused=getattr(a, "paused", False) or autostart)
    if not autostart and not _confirm("worker を起動すると、キューの手紙を順に書きます。", a.yes):
        return 1
    # 見張り役（親）：画面の「更新・再起動」で最新版を取り込み、子を起動し直す。落ちても起動し直す
    from .supervisor import supervise
    child = ["--settings", a.settings] if a.settings else []
    return supervise(child, start_paused=autostart)


def cmd_frame(a, s: Settings):
    from .gcode import frame_program
    from .machine import run_safely
    if not a.fake and not _confirm("枠をなぞります（書きません）。", a.yes):
        return 1
    run_safely(open_machine(s, a.fake), frame_program(s), s)
    _out("枠をなぞりました。便箋の枠とずれていれば calibration.json の frame_* を直してください")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="kinletter", description="手書き手紙マシン")
    p.add_argument("--settings", help="settings.toml の場所")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("check", help="環境の自己診断")

    def letter_args(sp):
        sp.add_argument("--body", help="主文（\\n で改行）")
        sp.add_argument("--body-file", help="主文のファイル（UTF-8）")
        sp.add_argument("--company", default="")
        sp.add_argument("--recipient", default="", help="氏名（敬称なしなら「様」を付ける）")
        sp.add_argument("--layout-file", help="改行を自分で決めたレイアウト（1行＝1列）")
        sp.add_argument("--h", type=float, help="手動レイアウトの文字高さ(mm)")
        sp.add_argument("--ai", metavar="商談状況", help="主文を AI で作る")

    sp = sub.add_parser("preview", help="仕上がりを SVG で確認（ロボットは動かない）")
    letter_args(sp)
    sp.add_argument("--job", help="キューの Job を確認")
    sp.add_argument("-o", "--out", default="preview.svg")
    sp.add_argument("--print-layout", action="store_true", help="自動改行の結果をレイアウト文字列で表示")

    sp = sub.add_parser("add", help="キューに手紙を追加")
    letter_args(sp)
    sp.add_argument("--staff", default="")
    sp.add_argument("--copies", type=int, default=1)
    sp.add_argument("--draft", action="store_true", help="承認待ち（draft）で追加")

    sp = sub.add_parser("list", help="キューの一覧")
    sp.add_argument("--limit", type=int, default=30)

    sp = sub.add_parser("approve", help="draft を書き出し待ちにする（error の再実行にも使う）")
    sp.add_argument("id")

    for act in ACTIONS:
        sub.add_parser(act, help={"pause": "一時停止", "resume": "再開", "cancel": "いまの1通を中止",
                                  "next": "紙を交換した合図", "restart": "worker を更新・再起動"}[act])

    for name, h in (("worker", "キューを見て書き続ける"), ("frame", "枠をなぞる")):
        sp = sub.add_parser(name, help=h)
        sp.add_argument("--fake", action="store_true", help="ロボットなしで流れだけ確認")
        sp.add_argument("--yes", action="store_true", help="確認を省く（無人運転用）")
        if name == "worker":
            sp.add_argument("--autostart", action="store_true",
                            help="確認なしで、一時停止の状態から始める（画面の「再開」で書き始める）")
            sp.add_argument("--child", action="store_true", help=argparse.SUPPRESS)    # 見張り役が使う
            sp.add_argument("--paused", action="store_true", help=argparse.SUPPRESS)
    return p


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    a = build_parser().parse_args(argv)
    s = load_settings(a.settings)
    handlers = {"check": cmd_check, "preview": cmd_preview, "add": cmd_add, "list": cmd_list,
                "approve": cmd_approve, "worker": cmd_worker, "frame": cmd_frame}
    return handlers.get(a.command, cmd_action)(a, s)
